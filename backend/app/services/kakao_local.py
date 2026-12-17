"""Internal client for Kakao Local address and keyword searches (PR #81)."""

import asyncio
from dataclasses import dataclass
from http.cookiejar import CookieJar
import math
import re
from typing import Literal

import httpx

from app.services.llm_client import _NoCookies, _json
from app.services.r2_reader import _private_request, _protect_http_logs


SearchKind = Literal["address", "keyword"]
_ORIGIN = "https://dapi.kakao.com"
_PATHS = {
    "address": "/v2/local/search/address.json",
    "keyword": "/v2/local/search/keyword.json",
}
_PAGE_MAX = 45
_PAGE_SIZE_MAX = {"address": 30, "keyword": 15}
# Resource guards for this outbound client. The public API may set lower limits.
_MAX_QUERY_BYTES = 512
_MAX_RESPONSE_BYTES = 256 * 1024
_MAX_DISPLAY_CHARS = 200
# Keep display values on one line and reject bidi overrides/isolates and
# unpaired surrogates. Ordinary Unicode text and emoji joiners remain valid.
_INVALID_DISPLAY_CHAR = re.compile(r"[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u2028-\u202e\u2066-\u2069\ud800-\udfff]")


class KakaoLocalInputError(ValueError):
    def __init__(self, field: str):
        self.field = field
        super().__init__("Invalid Kakao Local search input.")


class KakaoLocalError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__("Kakao Local search could not be completed.")


@dataclass(frozen=True, repr=False)
class KakaoLocalSettings:
    rest_api_key: str
    timeout_seconds: float
    connect_timeout_seconds: float

    def __post_init__(self):
        if (type(self.rest_api_key) is not str
                or re.fullmatch(r"[!-~]{1,256}", self.rest_api_key) is None):
            raise ValueError("A valid server-side Kakao REST API key is required.")
        for timeout in (self.timeout_seconds, self.connect_timeout_seconds):
            if type(timeout) not in (int, float) or not 0 < timeout <= 60:
                raise ValueError("Kakao Local timeouts must be positive and at most 60 seconds.")
        if self.connect_timeout_seconds > self.timeout_seconds:
            raise ValueError("The connect timeout must not exceed the total timeout.")


@dataclass(frozen=True, repr=False)
class LocationMatch:
    name: str
    address: str
    latitude: float
    longitude: float


@dataclass(frozen=True, repr=False)
class LocationSearchPage:
    items: tuple[LocationMatch, ...]
    next_page: int | None


def _query(value: str) -> str:
    if type(value) is not str or len(value) > _MAX_QUERY_BYTES:
        raise KakaoLocalInputError("query")
    if any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in value):
        raise KakaoLocalInputError("query")
    value = value.strip()
    try:
        size = len(value.encode("utf-8"))
    except UnicodeError:
        raise KakaoLocalInputError("query") from None
    if not 1 <= size <= _MAX_QUERY_BYTES:
        raise KakaoLocalInputError("query")
    return value


def _display_text(value: object) -> str:
    if value is None:
        return ""
    if (type(value) is not str or len(value) > _MAX_DISPLAY_CHARS
            or _INVALID_DISPLAY_CHAR.search(value)):
        raise ValueError()
    return value.strip()


def _coordinate(value: object, maximum: int) -> float:
    if type(value) is not str:
        raise ValueError()
    coordinate = float(value)
    if not math.isfinite(coordinate) or not -maximum <= coordinate <= maximum:
        raise ValueError()
    return coordinate


def _location(kind: SearchKind, row: object) -> LocationMatch:
    if type(row) is not dict:
        raise ValueError()
    fallback_address = _display_text(row.get("address_name"))
    if kind == "address":
        road = row.get("road_address")
        if road is not None and type(road) is not dict:
            raise ValueError()
        road_name = _display_text(road.get("address_name")) if road is not None else ""
    else:
        road_name = _display_text(row.get("road_address_name"))
    address = road_name or fallback_address
    name = address if kind == "address" else _display_text(row.get("place_name"))
    if not name or not address:
        raise ValueError()
    return LocationMatch(name, address, latitude=_coordinate(row.get("y"), 90),
                         longitude=_coordinate(row.get("x"), 180))


def _result(body: bytes, kind: SearchKind, page: int, size: int) -> LocationSearchPage:
    try:
        payload = _json(body)
        meta, documents = payload["meta"], payload["documents"]
        if (type(meta) is not dict or type(meta.get("is_end")) is not bool
                or type(documents) is not list or len(documents) > size
                or (not documents and not meta["is_end"])):
            raise ValueError()
        items = tuple(_location(kind, row) for row in documents)
        return LocationSearchPage(items, None if meta["is_end"] or page == _PAGE_MAX else page + 1)
    except (ValueError, TypeError, KeyError, RecursionError):
        raise KakaoLocalError("KAKAO_LOCAL_INVALID_RESPONSE") from None


def _validate_response(response: httpx.Response) -> int | None:
    status = response.status_code
    if status in (401, 403):
        raise KakaoLocalError("KAKAO_LOCAL_AUTHENTICATION_FAILED")
    if status == 429:
        raise KakaoLocalError("KAKAO_LOCAL_RATE_LIMITED")
    if 500 <= status < 600:
        raise KakaoLocalError("KAKAO_LOCAL_UNAVAILABLE")
    if status != 200:
        raise KakaoLocalError("KAKAO_LOCAL_REQUEST_REJECTED")

    content_types = response.headers.get_list("content-type")
    encodings = response.headers.get_list("content-encoding")
    lengths = response.headers.get_list("content-length")
    if (len(content_types) != 1
            or content_types[0].split(";", 1)[0].strip().lower() != "application/json"
            or (encodings and [value.strip().lower() for value in encodings] != ["identity"])
            or len(lengths) > 1):
        raise KakaoLocalError("KAKAO_LOCAL_INVALID_RESPONSE")
    if not lengths:
        return None
    if ("transfer-encoding" in response.headers or re.fullmatch(r"[0-9]{1,10}", lengths[0]) is None
            or int(lengths[0]) > _MAX_RESPONSE_BYTES):
        raise KakaoLocalError("KAKAO_LOCAL_INVALID_RESPONSE")
    return int(lengths[0])


class KakaoLocalClient:
    """Open once per caller lifecycle. Each search makes at most one upstream GET."""

    def __init__(self, settings: KakaoLocalSettings, *, transport: httpx.AsyncBaseTransport | None = None):
        self._settings = settings
        self._transport = transport
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self):
        if self._client is not None:
            raise KakaoLocalError("KAKAO_LOCAL_CLIENT_ERROR")
        self._client = httpx.AsyncClient(
            transport=self._transport, trust_env=False, follow_redirects=False,
            timeout=httpx.Timeout(self._settings.timeout_seconds, connect=self._settings.connect_timeout_seconds),
            limits=httpx.Limits(max_connections=5, max_keepalive_connections=5),
            cookies=CookieJar(policy=_NoCookies()),
        )
        _protect_http_logs()
        return self

    async def __aexit__(self, exc_type, exc, tb):
        client, self._client = self._client, None
        if client is not None:
            try:
                await client.aclose()
            except Exception:
                if exc_type is None:
                    raise KakaoLocalError("KAKAO_LOCAL_CLIENT_ERROR") from None

    async def search(self, kind: SearchKind, query: str, *, page: int = 1, size: int) -> LocationSearchPage:
        if type(kind) is not str or kind not in _PATHS:
            raise KakaoLocalInputError("kind")
        if type(page) is not int or not 1 <= page <= _PAGE_MAX:
            raise KakaoLocalInputError("page")
        if type(size) is not int or not 1 <= size <= _PAGE_SIZE_MAX[kind]:
            raise KakaoLocalInputError("size")
        query = _query(query)
        if self._client is None:
            raise KakaoLocalError("KAKAO_LOCAL_CLIENT_ERROR")

        # httpx's standard logging includes the query URL. Use the existing
        # task-scoped private HTTP guard through response reading and close.
        token = _private_request.set(True)
        try:
            async with asyncio.timeout(self._settings.timeout_seconds):
                async with self._client.stream(
                    "GET", _ORIGIN + _PATHS[kind], params={"query": query, "page": page, "size": size},
                    headers={"Authorization": "KakaoAK " + self._settings.rest_api_key,
                             "Accept": "application/json", "Accept-Encoding": "identity"},
                ) as response:
                    declared_length = _validate_response(response)
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(body) + len(chunk) > _MAX_RESPONSE_BYTES:
                            raise KakaoLocalError("KAKAO_LOCAL_INVALID_RESPONSE")
                        body.extend(chunk)
                    if declared_length is not None and declared_length != len(body):
                        raise KakaoLocalError("KAKAO_LOCAL_INVALID_RESPONSE")
                return _result(body, kind, page, size)
        except (httpx.TimeoutException, TimeoutError):
            raise KakaoLocalError("KAKAO_LOCAL_TIMEOUT") from None
        except (httpx.HTTPError, OSError):
            raise KakaoLocalError("KAKAO_LOCAL_UNAVAILABLE") from None
        finally:
            _private_request.reset(token)
