"""Private immutable R2 writes and authenticated byte verification; opt-in only."""
import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from http.cookiejar import CookieJar
import hashlib
import hmac
import re
from urllib.parse import urlsplit

import httpx

from app.services.ad_execution import ExecutionError
from app.services.r2_issuer import _NoCookies
from app.services.r2_reader import _private_request, _protect_http_logs


@dataclass(frozen=True, repr=False)
class WriteCredentials:
    """Supplied by a trusted scoped issuer; never derived from owner input."""
    object_key: str
    access_key_id: str
    secret_access_key: str
    session_token: str
    expires_at: datetime


def write_headers(method, host, path, credentials, now, body=b'', extra=None):
    stamp, day = now.strftime('%Y%m%dT%H%M%SZ'), now.strftime('%Y%m%d')
    payload = hashlib.sha256(body).hexdigest()
    headers = {'host':host,'x-amz-content-sha256':payload,'x-amz-date':stamp,
               'x-amz-security-token':credentials.session_token, **(extra or {})}
    names = ';'.join(sorted(headers))
    canonical = '\n'.join((method,path,'',''.join(k+':'+headers[k]+'\n' for k in sorted(headers)),names,payload))
    scope = day+'/auto/s3/aws4_request'
    to_sign = '\n'.join(('AWS4-HMAC-SHA256',stamp,scope,hashlib.sha256(canonical.encode()).hexdigest()))
    key = ('AWS4'+credentials.secret_access_key).encode()
    for part in (day,'auto','s3','aws4_request'):
        key = hmac.new(key,part.encode(),hashlib.sha256).digest()
    signature = hmac.new(key,to_sign.encode(),hashlib.sha256).hexdigest()
    headers['authorization'] = ('AWS4-HMAC-SHA256 Credential='+credentials.access_key_id+'/'+scope+
        ', SignedHeaders='+names+', Signature='+signature)
    return headers


class R2PrivateStore:
    """Backend performs PUT, then GET. No automatic retry, overwrite or delete."""
    def __init__(self, endpoint, bucket, credentials, *, max_bytes, transport=None, clock=None):
        try:
            parsed = urlsplit(endpoint)
            if (parsed.scheme!='https' or re.fullmatch('[0-9a-f]{32}\\.r2\\.cloudflarestorage\\.com',parsed.netloc) is None
                    or parsed.path not in ('','/') or '?' in endpoint or '#' in endpoint
                    or re.fullmatch('[a-z0-9][a-z0-9-]{1,61}[a-z0-9]',bucket) is None
                    or type(max_bytes) is not int or not 0<max_bytes<=32*1024*1024):
                raise ValueError()
        except (ValueError,TypeError,AttributeError):
            raise ExecutionError('INVALID_STORAGE_CONFIGURATION') from None
        self.endpoint,self.bucket,self.host = endpoint.rstrip('/'),bucket,parsed.netloc
        self.credentials,self.max_bytes,self.transport = credentials,max_bytes,transport
        self.clock = clock or (lambda:datetime.now(timezone.utc))
        self.client = None

    async def __aenter__(self):
        if self.client is not None:
            raise ExecutionError('STORAGE_UNAVAILABLE')
        self.client = httpx.AsyncClient(verify=True,trust_env=False,follow_redirects=False,transport=self.transport,
            cookies=CookieJar(policy=_NoCookies()),limits=httpx.Limits(max_connections=4),timeout=None)
        _protect_http_logs()
        return self

    async def __aexit__(self, exc_type=None, exc=None, tb=None):
        client,self.client = self.client,None
        if client is not None:
            try:
                await client.aclose()
            except asyncio.CancelledError:
                raise
            except Exception:
                if exc_type is None:
                    raise ExecutionError('STORAGE_UNAVAILABLE') from None

    async def _request(self, method, key, artifact, body, remaining):
        if self.client is None or artifact.byte_length>self.max_bytes or remaining<=0:
            raise ExecutionError('STORAGE_UNAVAILABLE')
        credentials = await self.credentials(key,remaining)
        if (type(credentials) is not WriteCredentials or credentials.object_key!=key
                or credentials.expires_at.tzinfo is None or self.clock()>=credentials.expires_at
                or any(type(v) is not str or not v or any(ord(c)<33 or ord(c)>126 for c in v)
                       for v in (credentials.access_key_id,credentials.secret_access_key,credentials.session_token))):
            raise ExecutionError('INVALID_STORAGE_CREDENTIALS')
        path = '/'+self.bucket+'/'+key  # only Artifact.object_key constructs this value
        extra = {'content-type':artifact.content_type,'if-none-match':'*'} if method=='PUT' else {}
        headers = write_headers(method,self.host,path,credentials,self.clock(),body,extra)
        headers.update({'accept-encoding':'identity'})
        token = _private_request.set(True)
        try:
            async with self.client.stream(method,self.endpoint+path,headers=headers,content=body,
                    timeout=httpx.Timeout(remaining,connect=min(remaining,2))) as response:
                status = response.status_code
                if method=='PUT':
                    # 412 means an object exists, not that its bytes match.
                    if status not in (200,201,204,412):
                        raise ExecutionError('STORAGE_WRITE_UNCERTAIN')
                    return None
                if status==404:
                    return None
                if status!=200:
                    raise ExecutionError('STORAGE_READ_UNCERTAIN')
                if (response.headers.get('content-type','').split(';')[0].strip().lower()!=artifact.content_type
                        or response.headers.get('content-encoding','identity').lower()!='identity'):
                    raise ExecutionError('ARTIFACT_INTEGRITY_MISMATCH')
                content = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(content)+len(chunk)>min(artifact.byte_length,self.max_bytes):
                        raise ExecutionError('ARTIFACT_INTEGRITY_MISMATCH')
                    content.extend(chunk)
                artifact.verify(bytes(content),artifact.content_type)
                return bytes(content)
        finally:
            _private_request.reset(token)

    async def fetch(self,binding,artifact,remaining):
        """Authenticated immutable GET only; never repair a missing object by PUT."""
        try:
            async with asyncio.timeout(remaining):
                result=await self._request('GET',artifact.object_key(binding),artifact,b'',remaining)
                if result is None:
                    raise ExecutionError('STORAGE_NOT_OBSERVED')
                return result
        except asyncio.CancelledError:
            raise
        except ExecutionError:
            raise
        except Exception:
            raise ExecutionError('STORAGE_READ_UNCERTAIN') from None

    async def ensure(self, binding, artifact, body, remaining, *, write_deadline):
        """A lost PUT response is resolved by GET of the SAME immutable key."""
        artifact.verify(body,artifact.content_type)
        key = artifact.object_key(binding)
        try:
            async with asyncio.timeout(remaining):
                end = asyncio.get_running_loop().time()+remaining
                def left():
                    return max(0,end-asyncio.get_running_loop().time())
                stored = await self._request('GET',key,artifact,b'',left())
                if stored is None:
                    write_left = (write_deadline-self.clock()).total_seconds()
                    if write_left<=0:
                        raise ExecutionError('STORAGE_NOT_OBSERVED')
                    try:
                        async with asyncio.timeout(min(left(),write_left)):
                            await self._request('PUT',key,artifact,body,min(left(),write_left))
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        # Do not repeat PUT. Only authenticated GET can confirm success.
                        pass
                    stored = await self._request('GET',key,artifact,b'',left())
                if stored is None:
                    raise ExecutionError('STORAGE_NOT_OBSERVED')
                return self._verified_receipt(key, artifact)
        except asyncio.CancelledError:
            raise
        except ExecutionError:
            raise
        except Exception:
            raise ExecutionError('STORAGE_UNAVAILABLE') from None

    async def verify_existing(self, binding, artifact, remaining):
        """Build a receipt with authenticated GET and the persisted artifact metadata."""
        key = artifact.object_key(binding)
        try:
            async with asyncio.timeout(remaining):
                stored = await self._request('GET', key, artifact, b'', remaining)
                if stored is None:
                    raise ExecutionError('STORAGE_NOT_OBSERVED')
                return self._verified_receipt(key, artifact)
        except asyncio.CancelledError:
            raise
        except ExecutionError:
            raise
        except Exception:
            raise ExecutionError('STORAGE_READ_UNCERTAIN') from None

    def _verified_receipt(self, key, artifact):
        return dict(object_key=key,content_type=artifact.content_type,byte_length=artifact.byte_length,
            sha256=artifact.sha256,verified_at=self.clock().isoformat())
