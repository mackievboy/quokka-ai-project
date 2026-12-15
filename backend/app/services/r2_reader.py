"""GET-only R2 Signature V4 reader; no SDK/dependency."""
import asyncio
from contextvars import ContextVar
import logging
from datetime import datetime, timezone
import hashlib
import hmac
import re
from urllib.parse import urlsplit
import httpx
from app.services.r2_issuer import _NoCookies
from http.cookiejar import CookieJar
from app.services.thumbnails import CredentialsExpired, ImageUnavailable

_private_request = ContextVar("r2_private_request", default=False)

class _PrivateHTTPLogs(logging.Filter):
    def filter(self, record):
        return not _private_request.get()

_log_filter = _PrivateHTTPLogs()

def _protect_http_logs():
    # Filter only this task's private R2 exchange, not unrelated HTTP calls.
    # Install after AsyncClient has loaded the pinned httpcore transports.
    for name in list(logging.Logger.manager.loggerDict):
        if name == "httpx" or name.startswith("httpcore"):
            logger = logging.getLogger(name)
            if _log_filter not in logger.filters:
                logger.addFilter(_log_filter)

def signed_headers(host, path, credentials, now):
    stamp, day = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
    digest = hashlib.sha256(b"").hexdigest()
    headers = {"host": host, "x-amz-content-sha256": digest, "x-amz-date": stamp}
    if credentials.session_token is not None:
        headers["x-amz-security-token"] = credentials.session_token
    names = ";".join(sorted(headers))
    canonical = "\n".join(("GET", path, "", "".join(k+":"+headers[k]+"\n" for k in sorted(headers)), names, digest))
    scope = day + "/auto/s3/aws4_request"
    to_sign = "\n".join(("AWS4-HMAC-SHA256", stamp, scope, hashlib.sha256(canonical.encode()).hexdigest()))
    key = ("AWS4" + credentials.secret_access_key).encode()
    for part in (day, "auto", "s3", "aws4_request"):
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    signature = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()
    headers["authorization"] = ("AWS4-HMAC-SHA256 Credential=" + credentials.access_key_id + "/" + scope
                                + ", SignedHeaders=" + names + ", Signature=" + signature)
    return headers

class R2ObjectReader:
    def __init__(self, endpoint, bucket, *, transport=None, clock=None):
        try:
            parsed = urlsplit(endpoint)
            if (parsed.scheme != "https" or not re.fullmatch(r"[0-9a-f]{32}\.r2\.cloudflarestorage\.com", parsed.netloc)
                or parsed.path not in ("", "/") or "?" in endpoint or "#" in endpoint
                or not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", bucket)):
                raise ValueError()
        except (TypeError, ValueError):
            raise ValueError("An approved R2 HTTPS account endpoint and bucket are required.") from None
        self.endpoint, self.bucket, self.host = endpoint.rstrip("/"), bucket, parsed.netloc
        self.transport, self.client = transport, None
        self.clock = clock if clock is not None else lambda: datetime.now(timezone.utc)

    async def __aenter__(self):
        if self.client is not None:
            raise ImageUnavailable()
        self.client = httpx.AsyncClient(verify=True, trust_env=False, follow_redirects=False,
            transport=self.transport, timeout=httpx.Timeout(5, connect=2),
            limits=httpx.Limits(max_connections=5), cookies=CookieJar(policy=_NoCookies()))
        _protect_http_logs()
        return self

    async def __aexit__(self, exc_type=None, exc=None, tb=None):
        client, self.client = self.client, None
        if client is not None:
            try:
                await client.aclose()
            except asyncio.CancelledError:
                raise
            except Exception:
                if exc_type is None:
                    raise ImageUnavailable() from None

    async def read(self, asset, credentials, remaining_seconds):
        if self.client is None or credentials.object_key != asset.object_key:
            raise ImageUnavailable()
        now = self.clock()
        if credentials.expires_at is not None and now >= credentials.expires_at:
            raise CredentialsExpired()
        path = "/" + self.bucket + "/" + asset.object_key  # generated UUID-only key, no user URL
        token = _private_request.set(True)
        try:
            async with asyncio.timeout(remaining_seconds):
                headers = signed_headers(self.host, path, credentials, now)
                headers.update({"accept": asset.content_type, "accept-encoding": "identity"})
                async with self.client.stream("GET", self.endpoint + path, headers=headers,
                    timeout=httpx.Timeout(remaining_seconds, connect=min(2, remaining_seconds))) as response:
                    if (response.status_code == 403 and credentials.expires_at is not None
                            and self.clock() >= credentials.expires_at):
                        raise CredentialsExpired()
                    if (response.status_code != 200
                        or response.headers.get("content-type", "").split(";")[0].strip().lower() != asset.content_type
                        or response.headers.get("content-encoding", "identity").lower() != "identity"):
                        raise ImageUnavailable()
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(body) + len(chunk) > asset.byte_length:
                            raise ImageUnavailable()
                        body.extend(chunk)
                    return bytes(body)
        except (ImageUnavailable, CredentialsExpired):
            raise
        except asyncio.CancelledError:
            raise
        except Exception:
            raise ImageUnavailable() from None
        finally:
            _private_request.reset(token)
