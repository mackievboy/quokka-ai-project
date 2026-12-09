"""Opt-in Pipeline C 1.0.1 trial client. No owner API, DB, queue or R2 writes."""

import asyncio
from contextvars import ContextVar
from dataclasses import dataclass, field
import hashlib
from http.cookiejar import CookieJar, DefaultCookiePolicy
import json
import logging
import math
from pathlib import Path
import re
import ssl
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

import httpx

KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")
SCOPE = re.compile(r"[a-z0-9][a-z0-9-]{0,31}\Z")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}\Z")
SHA = re.compile(r"[a-f0-9]{64}\Z")
_private = ContextVar("image_trial_private_http", default=False)


class ImageClientError(RuntimeError):
    def __init__(self, kind, *, outcome_unknown=False, http_status=None):
        self.kind, self.outcome_unknown, self.http_status = kind, outcome_unknown, http_status
        super().__init__("Image trial operation could not be completed.")


class _PrivateLogs(logging.Filter):
    def filter(self, record):
        return not _private.get()


_filter = _PrivateLogs()


class _NoCookies(DefaultCookiePolicy):
    def set_ok(self, cookie, request):
        return False

    def return_ok(self, cookie, request):
        return False


@dataclass(frozen=True, repr=False)
class ImageClientSettings:
    origin: str
    store_scope: str
    bearer: str = field(repr=False)
    timeout_seconds: float
    connect_timeout_seconds: float
    max_request_bytes: int
    max_json_bytes: int
    max_artifact_bytes: int
    allow_loopback_http: bool = False
    tls_context: ssl.SSLContext | None = None

    def __post_init__(self):
        try:
            if (type(self.allow_loopback_http) is not bool or not isinstance(self.origin, str)
                    or any(ord(c) <= 32 or ord(c) == 127 for c in self.origin)):
                raise ValueError()
            url = urlsplit(self.origin)
            local = self.allow_loopback_http and url.hostname in {"127.0.0.1", "localhost", "::1"}
            if (not url.hostname or url.path not in ("", "/") or url.username is not None
                    or url.password is not None or "?" in self.origin or "#" in self.origin
                    or (url.scheme != "https" and not (local and url.scheme == "http"))):
                raise ValueError()
            if url.port is not None and not 1 <= url.port <= 65535:
                raise ValueError()
            httpx.URL(self.origin)
            if (not isinstance(self.store_scope, str) or not SCOPE.fullmatch(self.store_scope)
                    or not isinstance(self.bearer, str) or not self.bearer or not self.bearer.isascii()
                    or any(ord(c) <= 32 or ord(c) >= 127 for c in self.bearer)):
                raise ValueError()
            for number in (self.timeout_seconds, self.connect_timeout_seconds):
                if type(number) not in (int, float) or not math.isfinite(number) or number <= 0:
                    raise ValueError()
            if self.connect_timeout_seconds > self.timeout_seconds:
                raise ValueError()
            for number in (self.max_request_bytes, self.max_json_bytes, self.max_artifact_bytes):
                if type(number) is not int or number <= 0:
                    raise ValueError()
            if self.tls_context is not None and (not isinstance(self.tls_context, ssl.SSLContext)
                    or not self.tls_context.check_hostname or self.tls_context.verify_mode != ssl.CERT_REQUIRED):
                raise ValueError()
        except (ValueError, TypeError, OverflowError, httpx.InvalidURL):
            raise ImageClientError("configuration") from None


def _unique(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError()
        value[key] = item
    return value


def _constant(value):
    raise ValueError()


def _json(body):
    return json.loads(body.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_constant)


def _encoded(payload, maximum):
    try:
        result = bytearray()
        for part in json.JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(",", ":")).iterencode(payload):
            if len(part) > maximum - len(result):
                raise ValueError()
            data = part.encode("utf-8")
            if len(data) > maximum - len(result):
                raise ValueError()
            result.extend(data)
        return bytes(result)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise ImageClientError("invalid_input") from None


def _identity(record, job_id, source_sha256, revision):
    if (type(record) is not dict or record.get("job_id") != job_id
            or record.get("source_sha256") != source_sha256
            or type(record.get("revision")) is not int or record["revision"] != revision
            or record.get("published") is not False or type(record.get("channels")) is not dict
            or type(record.get("artifacts")) is not dict):
        raise ImageClientError("invalid_response")
    for channel in ("sns", "landing", "thumbnail"):
        item = record["channels"].get(channel)
        if (type(item) is not dict or not isinstance(item.get("status"), str)
                or (channel != "thumbnail" and (type(item.get("attempt")) is not int or item["attempt"] < 1))
                or ("files" in item and (type(item["files"]) is not list
                                        or any(not isinstance(name, str) for name in item["files"])))):
            raise ImageClientError("invalid_response")
    return record


class ImageClient:
    def __init__(self, settings: ImageClientSettings, *, transport=None):
        self.settings, self.transport, self.client = settings, transport, None

    async def __aenter__(self):
        if self.client is not None:
            raise ImageClientError("client_state")
        self.settings.__post_init__()  # SSLContext may have changed after settings construction.
        self.client = httpx.AsyncClient(
            verify=self.settings.tls_context or True, transport=self.transport,
            trust_env=False, follow_redirects=False,
            timeout=httpx.Timeout(self.settings.timeout_seconds, connect=self.settings.connect_timeout_seconds),
            limits=httpx.Limits(max_connections=2, max_keepalive_connections=2),
            cookies=CookieJar(policy=_NoCookies()),
            headers={"Authorization": "Bearer " + self.settings.bearer, "Accept-Encoding": "identity"})
        for name in list(logging.Logger.manager.loggerDict):
            if name == "httpx" or name.startswith("httpcore"):
                logger = logging.getLogger(name)
                if _filter not in logger.filters:
                    logger.addFilter(_filter)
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
                    raise ImageClientError("client_close") from None

    def _url(self, job_id, suffix=""):
        if not isinstance(job_id, str) or not KEY.fullmatch(job_id):
            raise ImageClientError("invalid_input")
        return (self.settings.origin.rstrip("/") + "/stores/" + self.settings.store_scope
                + "/internal/research/image-operations/v1/jobs/" + job_id + suffix)

    async def _request(self, method, job_id, *, source_sha256, revision, body=None):
        if self.client is None:
            raise ImageClientError("client_state")
        url = self._url(job_id)
        if not isinstance(source_sha256, str) or not SHA.fullmatch(source_sha256) or type(revision) is not int or revision < 1:
            raise ImageClientError("invalid_input")
        sent = False
        token = _private.set(True)
        try:
            async with asyncio.timeout(self.settings.timeout_seconds):
                sent = True
                async with self.client.stream(method, url, content=body,
                        headers={"Accept": "application/json", "Content-Type": "application/json"}) as response:
                    if response.status_code != (202 if method == "POST" else 200):
                        unknown = method == "POST" and (response.status_code >= 500 or response.status_code in (408, 425))
                        raise ImageClientError("http_error", outcome_unknown=unknown, http_status=response.status_code)
                    if (response.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json"
                            or response.headers.get("Content-Encoding", "identity").lower() != "identity"):
                        raise ImageClientError("invalid_response")
                    data = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(data) + len(chunk) > self.settings.max_json_bytes:
                            raise ImageClientError("response_limit")
                        data.extend(chunk)
                return _identity(_json(data), job_id, source_sha256, revision)
        except ImageClientError as error:
            if method == "POST" and sent and error.http_status is None:
                raise ImageClientError(error.kind, outcome_unknown=True) from None
            raise
        except (httpx.RequestError, OSError, TimeoutError):
            raise ImageClientError("transport", outcome_unknown=method == "POST" and sent) from None
        except (ValueError, TypeError, KeyError, UnicodeError, RecursionError):
            raise ImageClientError("invalid_response", outcome_unknown=method == "POST" and sent) from None
        finally:
            _private.reset(token)

    async def submit(self, job_id, payload):
        if (type(payload) is not dict or set(payload) != {"job", "photo_base64", "photo_sha256"}
                or type(payload["job"]) is not dict or type(payload["photo_base64"]) is not str):
            raise ImageClientError("invalid_input")
        body = _encoded(payload, self.settings.max_request_bytes)
        source = _json(body)["photo_sha256"]
        return await self._request("POST", job_id, source_sha256=source, revision=1, body=body)

    async def status(self, job_id, *, source_sha256, revision=1):
        return await self._request("GET", job_id, source_sha256=source_sha256, revision=revision)

    async def artifact(self, job_id, channel, name, destination, *, source_sha256, revision, attempt):
        if (channel not in {"sns", "landing", "thumbnail"} or not isinstance(name, str) or not NAME.fullmatch(name)
                or type(attempt) is not int or attempt < 1):
            raise ImageClientError("invalid_input")
        record = await self.status(job_id, source_sha256=source_sha256, revision=revision)
        try:
            item = record["channels"][channel]
            run = record["channels"]["sns"] if channel == "thumbnail" else item
            meta = record["artifacts"][name]
            size, digest, media = meta["size"], meta["sha256"], meta["media_type"]
            if (item["status"] != "rendered" or type(run["attempt"]) is not int or run["attempt"] != attempt
                    or type(item["files"]) is not list or name not in item["files"]
                    or type(size) is not int or not 0 < size <= self.settings.max_artifact_bytes
                    or meta.get("byte_length", size) != size or not isinstance(digest, str) or not SHA.fullmatch(digest)
                    or media not in {"image/png", "image/jpeg", "image/svg+xml", "application/json"}
                    or (channel == "thumbnail" and (media != "image/jpeg" or meta.get("width") != 512 or meta.get("height") != 512))):
                raise ValueError()
        except (KeyError, TypeError, ValueError):
            raise ImageClientError("artifact_scope") from None
        destination = Path(destination)
        if destination.exists():
            raise ImageClientError("destination_exists")
        pending = None
        token = _private.set(True)
        try:
            async with asyncio.timeout(self.settings.timeout_seconds):
                async with self.client.stream("GET", self._url(job_id, "/assets/" + name)) as response:
                    if (response.status_code != 200 or response.headers.get("ETag") != '"' + digest + '"'
                            or response.headers.get("Content-Type", "").split(";")[0].strip().lower() != media
                            or response.headers.get("Content-Length", str(size)) != str(size)
                            or response.headers.get("Content-Encoding", "identity").lower() != "identity"):
                        raise ImageClientError("artifact_headers")
                    count, hashed = 0, hashlib.sha256()
                    with NamedTemporaryFile(dir=destination.parent, prefix=".image-trial-", delete=False) as target:
                        pending = Path(target.name)
                        async for chunk in response.aiter_bytes(chunk_size=256 * 1024):
                            count += len(chunk)
                            if count > size:
                                raise ImageClientError("artifact_length")
                            hashed.update(chunk)
                            target.write(chunk)
                    if count != size or hashed.hexdigest() != digest:
                        raise ImageClientError("artifact_integrity")
                    # Detect replacement/retry during transfer before publishing local bytes.
                    latest = await self.status(job_id, source_sha256=source_sha256, revision=revision)
                    latest_run = latest["channels"]["sns" if channel == "thumbnail" else channel]
                    if (latest_run.get("attempt") != attempt or latest["channels"][channel].get("status") != "rendered"
                            or name not in latest["channels"][channel].get("files", [])
                            or latest["artifacts"].get(name) != meta):
                        raise ImageClientError("artifact_scope")
                    destination.hardlink_to(pending)  # Atomic no-overwrite publication.
            return {"job_id": job_id, "channel": channel, "revision": revision, "attempt": attempt,
                    "content_type": media, "byte_length": size, "sha256": digest}
        except ImageClientError:
            raise
        except (httpx.RequestError, OSError, TimeoutError, KeyError, TypeError):
            raise ImageClientError("artifact_transfer") from None
        finally:
            _private.reset(token)
            if pending is not None:
                try:
                    pending.unlink(missing_ok=True)
                except OSError:
                    raise ImageClientError("local_cleanup") from None
