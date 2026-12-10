"""Opt-in consumer of the current LLM /generate wire format, not a job API.

All destination/resource budgets are supplied by the server-side caller. No
environment reads, service-auth policy, business validation or public mapping.
"""

import asyncio
from dataclasses import dataclass
from http.cookiejar import CookieJar, DefaultCookiePolicy
import json
import math
import re
import ssl
from urllib.parse import urlsplit

import httpx


class LLMClientConfigurationError(ValueError):
    def __init__(self):
        super().__init__("Explicit HTTPS LLM endpoint and positive resource budgets are required.")

    def __reduce__(self):
        return type(self), ()


class LLMClientError(RuntimeError):
    """Local failure category only; no upstream body/message or automatic retry."""

    def __init__(self, kind: str, *, http_status: int | None = None, fields=(),
                 request_state: str = "not_sent"):
        self.kind, self.http_status, self.fields = kind, http_status, tuple(fields)
        self.request_state = request_state
        super().__init__("LLM request could not be completed.")


@dataclass(frozen=True, repr=False)
class LLMClientSettings:
    endpoint: str
    timeout_seconds: float
    connect_timeout_seconds: float
    max_request_bytes: int
    max_response_bytes: int
    max_connections: int
    tls_context: ssl.SSLContext | None = None

    def __post_init__(self):
        try:
            if (not isinstance(self.endpoint, str) or not self.endpoint
                    or any(ord(c) <= 32 or ord(c) == 127 for c in self.endpoint)):
                raise ValueError()
            url = urlsplit(self.endpoint)
            if (url.scheme != "https" or not url.hostname or url.username is not None
                    or url.password is not None or not url.path.endswith("/generate")
                    or "?" in self.endpoint or "#" in self.endpoint):
                raise ValueError()
            if url.port is not None and not 1 <= url.port <= 65535:
                raise ValueError()
            httpx.URL(self.endpoint)
            if self.tls_context is not None and (
                    not isinstance(self.tls_context, ssl.SSLContext)
                    or not self.tls_context.check_hostname
                    or self.tls_context.verify_mode != ssl.CERT_REQUIRED):
                raise ValueError()
            for value in (self.timeout_seconds, self.connect_timeout_seconds):
                if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
                    raise ValueError()
            if self.connect_timeout_seconds > self.timeout_seconds:
                raise ValueError()
            for value in (self.max_request_bytes, self.max_response_bytes, self.max_connections):
                if type(value) is not int or value <= 0:
                    raise ValueError()
        except (TypeError, ValueError, OverflowError, httpx.InvalidURL):
            raise LLMClientConfigurationError() from None


@dataclass(repr=False)
class LLMGenerationResult:
    """Owned, mutable, unhashable private data; not approval or a completed job."""

    content: dict
    issues: tuple[dict, ...]
    meta: dict


class _NoCookies(DefaultCookiePolicy):
    def set_ok(self, cookie, request):
        return False

    def return_ok(self, cookie, request):
        return False


def _object(value, required, optional=()):
    return (type(value) is dict and set(required) <= value.keys()
            and value.keys() <= set(required) | set(optional))


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON property.")
        result[key] = value
    return result


def _constant(value):
    raise ValueError("Nonfinite JSON constant.")


def _json(body):
    return json.loads(body.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_constant)


def _request_body(payload, limit):
    # Serialize an owned snapshot before any await. Check incrementally rather
    # than allocating an unlimited encoded request and then measuring it.
    try:
        body = bytearray()
        for part in json.JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(",", ":")).iterencode(payload):
            if len(part) > limit - len(body):
                raise ValueError()
            encoded = part.encode("utf-8")
            if len(body) + len(encoded) > limit:
                raise ValueError()
            body.extend(encoded)
        value = _json(body)
        if not _object(value, ("store", "today")):
            raise ValueError()
        store, today = value["store"], value["today"]
        if not _object(store, ("name", "category", "menus")):
            raise ValueError()
        if not _object(today, ("featured", "place", "start_at", "end_at"), ("mood", "promotion")):
            raise ValueError()
        if type(store["menus"]) is not list or not _object(today["featured"], ("name",), ("price", "description")):
            raise ValueError()
        if (any(not isinstance(store[k], str) for k in ("name", "category"))
                or any(not isinstance(today[k], str) for k in ("place", "start_at", "end_at"))
                or any(today.get(k) is not None and not isinstance(today[k], str) for k in ("mood", "promotion"))):
            raise ValueError()
        for menu in [*store["menus"], today["featured"]]:
            allowed = ("price", "description") if menu is today["featured"] else ("price",)
            if (not _object(menu, ("name",), allowed) or not isinstance(menu["name"], str)
                    or (menu.get("price") is not None and type(menu["price"]) is not int)
                    or (menu.get("description") is not None and not isinstance(menu["description"], str))):
                raise ValueError()
        # Field-name allowlists prevent forwarding credentials/private DB columns.
        # Existing LLM owns length, price bounds, calendar and content validation.
        return bytes(body), len(store["menus"])
    except (TypeError, ValueError, UnicodeError, RecursionError):
        raise LLMClientError("invalid_input") from None


_CONTENT_TEXT = ("analysis", "concept", "ad_title", "promo_copy", "instagram_caption", "landing_intro")
_REQUEST_FIELDS = frozenset(("store", "store.name", "store.category", "store.menus", "today",
    "today.featured", "today.featured.name", "today.featured.price", "today.featured.description",
    "today.place", "today.start_at", "today.end_at", "today.mood", "today.promotion"))
_MENU_FIELD = re.compile(r"store\.menus\[(0|[1-9][0-9]*)\]\.(name|price)\Z")


def _known_field(field, menu_count):
    if field in _REQUEST_FIELDS:
        return True
    match = _MENU_FIELD.fullmatch(field)
    return bool(match and len(match[1]) <= len(str(menu_count)) and int(match[1]) < menu_count)


def _required(value, keys):
    return type(value) is dict and set(keys) <= value.keys()


def _result(value):
    # Be tolerant of additive provider fields, but never retain unknown data.
    if not _required(value, ("content", "issues", "meta")):
        raise ValueError()
    content, issues, meta = value["content"], value["issues"], value["meta"]
    if not _required(content, (*_CONTENT_TEXT, "hashtags", "image_prompt")):
        raise ValueError()
    if (any(not isinstance(content[name], str) for name in _CONTENT_TEXT)
            or type(content["hashtags"]) is not list
            or any(not isinstance(tag, str) for tag in content["hashtags"])
            or not _required(content["image_prompt"], ("positive", "negative"))
            or any(not isinstance(content["image_prompt"][k], str) for k in ("positive", "negative"))):
        raise ValueError()
    issue_keys = ("field", "code", "message")
    if (type(issues) is not list or any(not _required(issue, issue_keys)
            or any(not isinstance(issue[k], str) for k in issue_keys) for issue in issues)):
        raise ValueError()
    meta_keys = ("model", "elapsed_seconds", "input_tokens", "output_tokens")
    if (not _required(meta, meta_keys) or not isinstance(meta["model"], str)
            or type(meta["elapsed_seconds"]) not in (int, float)
            or not math.isfinite(meta["elapsed_seconds"]) or meta["elapsed_seconds"] < 0
            or any(type(meta[k]) is not int or meta[k] < 0 for k in ("input_tokens", "output_tokens"))):
        raise ValueError()
    selected_content = {k: content[k] for k in _CONTENT_TEXT}
    selected_content["hashtags"] = list(content["hashtags"])
    selected_content["image_prompt"] = {k: content["image_prompt"][k] for k in ("positive", "negative")}
    return LLMGenerationResult(selected_content,
        tuple({k: issue[k] for k in issue_keys} for issue in issues),
        {k: meta[k] for k in meta_keys})


def _remote_error(value, status, menu_count):
    if not _required(value, ("error",)) or not _required(value["error"], ("code", "message", "fields")):
        raise ValueError()
    error = value["error"]
    if (not isinstance(error["code"], str) or not isinstance(error["message"], str)
            or type(error["fields"]) is not list or any(not isinstance(f, str) for f in error["fields"])):
        raise ValueError()
    kind = {(400, "INVALID_REQUEST"): "input_rejected", (500, "GENERATION_REFUSED"): "refused",
            (500, "INTERNAL_ERROR"): "remote_error", (503, "SERVICE_UNAVAILABLE"): "unavailable"}.get(
                (status, error["code"]))
    if kind is None:
        raise ValueError()
    fields = tuple(dict.fromkeys(f for f in error["fields"] if _known_field(f, menu_count))) if status == 400 else ()
    return LLMClientError(kind, http_status=status, fields=fields, request_state="response_received")


class LLMClient:
    def __init__(self, settings: LLMClientSettings, *, transport: httpx.AsyncBaseTransport | None = None):
        self.settings = settings
        self._transport = transport
        self._client = None

    async def __aenter__(self):
        if self._client is not None:
            raise LLMClientError("client_error")
        # SSLContext is mutable even though settings are frozen. Recheck before use.
        self.settings.__post_init__()
        verify = self.settings.tls_context if self.settings.tls_context is not None else True
        limits = httpx.Limits(max_connections=self.settings.max_connections,
                             max_keepalive_connections=self.settings.max_connections)
        transport = self._transport
        try:
            if transport is None:
                transport = httpx.AsyncHTTPTransport(verify=verify, trust_env=False, retries=0, limits=limits)
            self._client = httpx.AsyncClient(verify=verify, trust_env=False, follow_redirects=False,
                timeout=httpx.Timeout(self.settings.timeout_seconds, connect=self.settings.connect_timeout_seconds),
                limits=limits, transport=transport, cookies=CookieJar(policy=_NoCookies()),
                headers={"Accept": "application/json", "Accept-Encoding": "identity"})
        except Exception:
            if transport is not None:
                try:
                    await transport.aclose()
                except Exception:
                    pass  # Preserve a fixed startup category, never the raw close exception.
            raise LLMClientError("client_error") from None
        return self

    async def __aexit__(self, exc_type=None, exc=None, tb=None):
        client, self._client = self._client, None
        if client is not None:
            try:
                await client.aclose()
            except asyncio.CancelledError:
                raise  # A new cancellation must not disappear behind an active error.
            except Exception:
                if exc_type is not None:
                    return False  # Preserve an active error over ordinary close failure.
                raise LLMClientError("client_error", request_state="unknown") from None

    async def generate(self, payload: dict) -> LLMGenerationResult:
        if self._client is None:
            raise LLMClientError("client_error")
        request_state = "not_sent"
        try:
            async with asyncio.timeout(self.settings.timeout_seconds):
                body, menu_count = _request_body(payload, self.settings.max_request_bytes)
                # Once transport starts, delivery/model execution may be unknown.
                request_state = "unknown"
                async with self._client.stream("POST", self.settings.endpoint,
                    content=body, headers={"Content-Type": "application/json"}) as response:
                    status = response.status_code
                    server_error = 500 <= status < 600
                    invalid_kind = "unavailable" if server_error else "invalid_response"
                    if status not in (200, 400, 500, 503):
                        kind = "unavailable" if server_error else "http_error"
                        raise LLMClientError(kind, http_status=status, request_state="response_received")
                    if (response.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json"
                            or response.headers.get("content-encoding", "identity").strip().lower() != "identity"):
                        raise LLMClientError(invalid_kind, http_status=status, request_state="response_received")
                    data = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(data) + len(chunk) > self.settings.max_response_bytes:
                            raise LLMClientError(invalid_kind, http_status=status, request_state="response_received")
                        data.extend(chunk)
                try:
                    value = _json(data)
                    if status == 200:
                        return _result(value)
                    error = _remote_error(value, status, menu_count)
                except (TypeError, ValueError, KeyError, OverflowError, UnicodeError, RecursionError):
                    raise LLMClientError(invalid_kind, http_status=status, request_state="response_received") from None
                raise error
        except LLMClientError:
            raise
        except asyncio.CancelledError:
            raise
        except (httpx.ConnectTimeout, httpx.PoolTimeout):
            raise LLMClientError("timeout", request_state="not_sent") from None
        except httpx.ConnectError:
            raise LLMClientError("connection_error", request_state="not_sent") from None
        except (httpx.TimeoutException, TimeoutError):
            raise LLMClientError("timeout", request_state=request_state) from None
        except (httpx.RequestError, OSError):
            raise LLMClientError("connection_error", request_state=request_state) from None
        except Exception:
            raise LLMClientError("internal_error", request_state=request_state) from None
