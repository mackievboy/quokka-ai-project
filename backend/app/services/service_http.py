"""Bounded private service HTTP; no configuration discovery or automatic retry."""
import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from http.cookiejar import CookieJar
import json
import math
import re
import ssl
from urllib.parse import urlsplit

import httpx

from app.services.ad_execution import ExecutionError
from app.services.llm_client import _json, _NoCookies
from app.services.r2_reader import _private_request, _protect_http_logs


IMAGE_PIN_HEADERS = frozenset({
    'x-image-store-id', 'x-image-engine-version',
    'x-image-engine-sha256', 'x-image-execution-mode',
})
IMAGE_RUNTIME_HEADERS = frozenset({'x-image-runtime-revision','x-image-runtime-sha256'})


class ServiceHTTPError(ExecutionError):
    def __init__(self, code, *, request_state='not_sent', status=None):
        self.request_state, self.status = request_state, status
        super().__init__(code)


def budget(value):
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 < value <= 86400:
        raise ServiceHTTPError('INVALID_SERVICE_BUDGET')
    return value


def json_bytes(value, limit, *, sort_keys=False):
    """Bound UTF-8 during encoding; never accept duplicate keys or nonfinite data."""
    try:
        body = bytearray()
        encoder = json.JSONEncoder(ensure_ascii=False, allow_nan=False,
                                   separators=(',', ':'), sort_keys=sort_keys)
        for part in encoder.iterencode(value):
            if len(part) > limit-len(body):
                raise ValueError()
            encoded = part.encode('utf-8')
            if len(encoded) > limit-len(body):
                raise ValueError()
            body.extend(encoded)
        return bytes(body)
    except (TypeError, ValueError, UnicodeError, RecursionError):
        raise ServiceHTTPError('INVALID_SERVICE_INPUT') from None


@dataclass(frozen=True, repr=False)
class ServiceCredential:
    token: str
    expires_at: datetime

    def remaining(self, now):
        if (type(self.token) is not str or not 1 <= len(self.token) <= 8192
                or re.fullmatch(r'[A-Za-z0-9._~+/=-]+', self.token) is None
                or not isinstance(self.expires_at, datetime) or self.expires_at.tzinfo is None
                or now >= self.expires_at):
            raise ServiceHTTPError('INVALID_SERVICE_CREDENTIAL')
        return (self.expires_at-now).total_seconds()


@dataclass(frozen=True, repr=False)
class ServiceHTTPSettings:
    base_url: str
    timeout_seconds: float
    connect_seconds: float
    max_request_bytes: int
    max_response_bytes: int
    max_connections: int
    tls_context: ssl.SSLContext | None = None

    def __post_init__(self):
        try:
            p = urlsplit(self.base_url)
            if (type(self.base_url) is not str or any(ord(c) <= 32 or c == '\\' for c in self.base_url)
                    or p.scheme != 'https' or not p.hostname or p.username is not None
                    or p.password is not None or '?' in self.base_url or '#' in self.base_url
                    or '%' in p.path or any(s in ('.', '..') for s in p.path.split('/'))):
                raise ValueError()
            if p.port is not None and not 1 <= p.port <= 65535:
                raise ValueError()
            httpx.URL(self.base_url)
            budget(self.timeout_seconds)
            budget(self.connect_seconds)
            if self.connect_seconds > self.timeout_seconds:
                raise ValueError()
            for value, maximum in ((self.max_request_bytes, 16*1024*1024),
                                   (self.max_response_bytes, 32*1024*1024), (self.max_connections, 32)):
                if type(value) is not int or not 0 < value <= maximum:
                    raise ValueError()
            if self.tls_context is not None and (not isinstance(self.tls_context, ssl.SSLContext)
                    or not self.tls_context.check_hostname or self.tls_context.verify_mode != ssl.CERT_REQUIRED):
                raise ValueError()
        except (TypeError, ValueError, AttributeError, OverflowError, httpx.InvalidURL):
            raise ServiceHTTPError('INVALID_SERVICE_CONFIGURATION') from None


class ServiceHTTP:
    def __init__(self, settings, *, transport=None, clock=None):
        if type(settings) is not ServiceHTTPSettings:
            raise ServiceHTTPError('INVALID_SERVICE_CONFIGURATION')
        self.settings, self.transport = settings, transport
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.client = None

    async def __aenter__(self):
        if self.client is not None:
            raise ServiceHTTPError('SERVICE_CLIENT_UNAVAILABLE')
        self.settings.__post_init__()
        verify = self.settings.tls_context if self.settings.tls_context is not None else True
        limits = httpx.Limits(max_connections=self.settings.max_connections,
                             max_keepalive_connections=self.settings.max_connections)
        transport = self.transport
        try:
            if transport is None:
                transport = httpx.AsyncHTTPTransport(verify=verify, trust_env=False, retries=0, limits=limits)
            self.client = httpx.AsyncClient(verify=verify, trust_env=False, follow_redirects=False,
                transport=transport, limits=limits, timeout=None, cookies=CookieJar(policy=_NoCookies()),
                headers={'Accept-Encoding': 'identity'})
            _protect_http_logs()
        except Exception:
            if transport is not None:
                try:
                    await transport.aclose()
                except Exception:
                    pass
            raise ServiceHTTPError('SERVICE_CLIENT_UNAVAILABLE') from None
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
                    raise ServiceHTTPError('SERVICE_CLIENT_UNAVAILABLE', request_state='unknown') from None

    async def request(self, method, path, *, remaining, credential=None, payload=None,
                      statuses=(200,), content_type='application/json', limit=None, decode_json=True,
                      return_status=False, pin_headers=None, expected_length=None, runtime_headers=None,
                      send_runtime_headers=False, expected_etag=None, require_no_store=False):
        """Only adapter-built relative paths; credentials are never owner JWT input."""
        state = 'not_sent'
        token = None
        try:
            seconds = min(budget(remaining), self.settings.timeout_seconds)
            end = asyncio.get_running_loop().time()+seconds
            if (self.client is None or method not in ('GET', 'POST') or type(path) is not str
                    or not path.startswith('/') or re.fullmatch(r'/[A-Za-z0-9_./-]*', path) is None
                    or any(s in ('.', '..') for s in path.split('/')) or '//' in path):
                raise ServiceHTTPError('INVALID_SERVICE_INPUT')
            headers = {'Accept': content_type}
            pins = {}
            if pin_headers is not None:
                # Only the established Image binding headers may be supplied;
                # never let callers replace transport/authentication headers.
                if (type(pin_headers) is not dict or len(pin_headers) != len(IMAGE_PIN_HEADERS)
                        or any(type(k) is not str or type(v) is not str
                               or re.fullmatch(r'[\x21-\x7e]{1,256}', v) is None
                               for k, v in pin_headers.items())):
                    raise ServiceHTTPError('INVALID_SERVICE_INPUT')
                pins = {k.lower(): v for k, v in pin_headers.items()}
                if set(pins) != IMAGE_PIN_HEADERS:
                    raise ServiceHTTPError('INVALID_SERVICE_INPUT')
                headers.update(pins)
            runtime = {}
            if type(require_no_store) is not bool:
                raise ServiceHTTPError('INVALID_SERVICE_INPUT')
            if type(send_runtime_headers) is not bool or (send_runtime_headers and runtime_headers is None):
                raise ServiceHTTPError('INVALID_SERVICE_INPUT')
            if expected_etag is not None and (type(expected_etag) is not str
                    or re.fullmatch(r'"[0-9a-f]{64}"', expected_etag) is None):
                raise ServiceHTTPError('INVALID_SERVICE_INPUT')
            if runtime_headers is not None:
                if (not pins or type(runtime_headers) is not dict
                        or set(runtime_headers) != IMAGE_RUNTIME_HEADERS
                        or type(runtime_headers.get('x-image-runtime-revision')) is not str
                        or re.fullmatch(r'[A-Za-z0-9._-]{1,80}',runtime_headers['x-image-runtime-revision']) is None
                        or type(runtime_headers.get('x-image-runtime-sha256')) is not str
                        or re.fullmatch(r'[0-9a-f]{64}',runtime_headers['x-image-runtime-sha256']) is None):
                    raise ServiceHTTPError('INVALID_SERVICE_INPUT')
                # Legacy RC2 uses response pins only. The separately supplied
                # v6z6 HTTP candidate explicitly requires these two on requests.
                runtime = dict(runtime_headers)
                if send_runtime_headers:
                    headers.update(runtime)
            if credential is not None:
                if type(credential) is not ServiceCredential:
                    raise ServiceHTTPError('INVALID_SERVICE_CREDENTIAL')
                seconds = min(seconds, credential.remaining(self.clock()))
                headers['Authorization'] = 'Bearer '+credential.token
            body = None
            if payload is not None:
                if method != 'POST':
                    raise ServiceHTTPError('INVALID_SERVICE_INPUT')
                body = json_bytes(payload, self.settings.max_request_bytes)
                headers['Content-Type'] = 'application/json'
            maximum = self.settings.max_response_bytes if limit is None else limit
            if type(maximum) is not int or not 0 < maximum <= self.settings.max_response_bytes:
                raise ServiceHTTPError('INVALID_SERVICE_INPUT')
            if expected_length is not None and (type(expected_length) is not int
                    or not 0 < expected_length <= maximum):
                raise ServiceHTTPError('INVALID_SERVICE_INPUT')
            seconds = min(seconds, end-asyncio.get_running_loop().time())
            if credential is not None:
                seconds = min(seconds, credential.remaining(self.clock()))
            budget(seconds)
            async with asyncio.timeout(seconds):
                state = 'unknown'
                token = _private_request.set(True)
                async with self.client.stream(method, self.settings.base_url.rstrip('/')+path,
                        headers=headers, content=body,
                        timeout=httpx.Timeout(seconds, connect=min(seconds, self.settings.connect_seconds))) as response:
                    if response.status_code not in statuses:
                        raise ServiceHTTPError('SERVICE_HTTP_REJECTED', request_state='response_received',
                                               status=response.status_code)
                    if any(response.headers.get_list(key) != [value] for key, value in pins.items()):
                        raise ServiceHTTPError('SERVICE_RESPONSE_INVALID', request_state='response_received')
                    if any(response.headers.get_list(key) != [value] for key,value in runtime.items()):
                        raise ServiceHTTPError('SERVICE_RESPONSE_INVALID', request_state='response_received')
                    if expected_etag is not None and response.headers.get_list('etag') != [expected_etag]:
                        raise ServiceHTTPError('SERVICE_RESPONSE_INVALID', request_state='response_received')
                    if require_no_store and response.headers.get_list('cache-control') != ['no-store']:
                        raise ServiceHTTPError('SERVICE_RESPONSE_INVALID', request_state='response_received')
                    if (len(response.headers.get_list('content-type')) != 1
                            or len(response.headers.get_list('content-encoding')) > 1
                            or response.headers.get('content-type', '').split(';')[0].strip().lower() != content_type
                            or response.headers.get('content-encoding', 'identity').strip().lower() != 'identity'):
                        raise ServiceHTTPError('SERVICE_RESPONSE_INVALID', request_state='response_received')
                    lengths = response.headers.get_list('content-length')
                    declared_length = None
                    if lengths or pins or expected_length is not None:
                        if (len(lengths) != 1 or re.fullmatch(r'[0-9]{1,10}', lengths[0]) is None
                                or (pins and int(lengths[0]) == 0)
                                or 'transfer-encoding' in response.headers):
                            raise ServiceHTTPError('SERVICE_RESPONSE_INVALID', request_state='response_received')
                        declared_length = int(lengths[0])
                        if expected_length is not None and declared_length != expected_length:
                            raise ServiceHTTPError('SERVICE_RESPONSE_INVALID', request_state='response_received')
                        if declared_length > maximum:
                            raise ServiceHTTPError('SERVICE_RESPONSE_TOO_LARGE', request_state='response_received')
                    raw = bytearray()
                    async for chunk in response.aiter_bytes(chunk_size=65536):
                        if len(chunk) > maximum-len(raw):
                            raise ServiceHTTPError('SERVICE_RESPONSE_TOO_LARGE', request_state='response_received')
                        raw.extend(chunk)
                        if declared_length is not None and len(raw) > declared_length:
                            raise ServiceHTTPError('SERVICE_RESPONSE_INVALID', request_state='response_received')
                    if declared_length is not None and len(raw) != declared_length:
                        raise ServiceHTTPError('SERVICE_RESPONSE_INVALID', request_state='response_received')
                if decode_json:
                    try:
                        value = _json(raw)
                        if type(value) is not dict:
                            raise ValueError()
                        return (response.status_code, value) if return_status else value
                    except (TypeError, ValueError, UnicodeError, RecursionError):
                        raise ServiceHTTPError('SERVICE_RESPONSE_INVALID', request_state='response_received') from None
                return bytes(raw)
        except ServiceHTTPError:
            raise
        except asyncio.CancelledError:
            raise
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            raise ServiceHTTPError('SERVICE_CONNECTION_FAILED', request_state='not_sent') from None
        except (httpx.RequestError, TimeoutError, OSError):
            raise ServiceHTTPError('SERVICE_RESULT_UNKNOWN', request_state=state) from None
        except Exception:
            raise ServiceHTTPError('SERVICE_UNAVAILABLE', request_state=state) from None
        finally:
            if token is not None:
                _private_request.reset(token)
