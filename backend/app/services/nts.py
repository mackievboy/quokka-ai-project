"""Bounded NTS outbound adapter, not owner verification, persistence or an HTTP API."""

import asyncio
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum
import json
import re
import unicodedata

import httpx

from app.core.config import NtsSettings

BASE_URL = "https://api.odcloud.kr/api/nts-businessman/v1"
MAX_RESPONSE_BYTES = 65536


class NtsInputError(ValueError):
    def __init__(self, field_name: str):
        self.field_name = field_name
        super().__init__("Invalid NTS verification input.")


class NtsServiceError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        self.retryable = code in {"NTS_TIMEOUT", "NTS_UNAVAILABLE", "NTS_RATE_LIMITED"}
        super().__init__("NTS service request could not be completed.")


class BusinessState(str, Enum):
    ACTIVE = "active"
    SUSPENDED = "suspended"
    CLOSED = "closed"
    UNREGISTERED = "unregistered"


@dataclass(frozen=True)
class BusinessStatus:
    business_number: str = field(repr=False)
    state: BusinessState
    tax_type_code: str | None
    closed_on: date | None


@dataclass(frozen=True)
class BusinessValidation:
    business_number: str = field(repr=False)
    matched: bool
    status: BusinessStatus | None


def normalize_business_number(value: str) -> str:
    if not isinstance(value, str) or len(value) > 32:
        raise NtsInputError("business_number")
    value = value.strip()
    if re.fullmatch(r"[0-9]{10}|[0-9]{3}-[0-9]{2}-[0-9]{5}", value) is None:
        raise NtsInputError("business_number")
    return value.replace("-", "")


def normalize_opening_date(value: str) -> str:
    if not isinstance(value, str) or len(value) > 16:
        raise NtsInputError("opening_date")
    value = value.strip()
    if re.fullmatch(r"[0-9]{8}|[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None:
        raise NtsInputError("opening_date")
    value = value.replace("-", "")
    try:
        datetime.strptime(value, "%Y%m%d")
    except ValueError:
        raise NtsInputError("opening_date") from None
    return value


def normalize_representative(value: str) -> str:
    if not isinstance(value, str) or len(value) > 100:
        raise NtsInputError("representative_name")
    value = unicodedata.normalize("NFC", value).strip()
    if (not value or any(ord(character) < 32 or ord(character) == 127 for character in value)
            or any(0xD800 <= ord(character) <= 0xDFFF for character in value)):
        raise NtsInputError("representative_name")
    return value


def _invalid_response():
    return NtsServiceError("NTS_INVALID_RESPONSE")


def _unique_object(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("Duplicate JSON property.")
        result[name] = value
    return result


def _integer(payload, name, allowed):
    value = payload.get(name)
    if type(value) is not int or value not in allowed:
        raise _invalid_response()
    return value


def _item(payload, number):
    if not isinstance(payload, dict) or payload.get("status_code") != "OK":
        raise _invalid_response()
    _integer(payload, "request_cnt", {1})
    data = payload.get("data")
    if (not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], dict)
            or data[0].get("b_no") != number):
        raise _invalid_response()
    return data[0]


def _status(item, number, *, registered):
    if not isinstance(item, dict) or item.get("b_no") != number:
        raise _invalid_response()
    code, tax, closed = item.get("b_stt_cd"), item.get("tax_type_cd"), item.get("end_dt")
    if not registered:
        if (code, tax, closed) != ("", "", ""):
            raise _invalid_response()
        return BusinessStatus(number, BusinessState.UNREGISTERED, None, None)
    states = {"01": BusinessState.ACTIVE, "02": BusinessState.SUSPENDED, "03": BusinessState.CLOSED}
    if (not isinstance(code, str) or not isinstance(tax, str) or code not in states
            or tax not in {"01", "02", "03", "04", "05", "06", "07"} or not isinstance(closed, str)):
        raise _invalid_response()
    closed_on = None
    if closed:
        try:
            if re.fullmatch(r"[0-9]{8}", closed) is None:
                raise ValueError()
            closed_on = datetime.strptime(closed, "%Y%m%d").date()
        except ValueError:
            raise _invalid_response() from None
    return BusinessStatus(number, states[code], tax, closed_on)


class NtsClient:
    """One explicitly owned AsyncClient; single-business calls and no automatic retry.

    Authorization: Infuser is the Swagger-supported ODcloud header alternative.
    Credentials never enter the URL that httpx's normal request logger records.
    Input/echoed request_param and provider messages are neither retained nor logged.
    """
    def __init__(self, settings: NtsSettings, *, transport: httpx.AsyncBaseTransport | None = None):
        self.settings = settings
        self._transport = transport
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self):
        if self._client is not None:
            raise NtsServiceError("NTS_UNAVAILABLE")
        self._client = httpx.AsyncClient(
            timeout=self.settings.request_timeout, trust_env=False, follow_redirects=False,
            limits=httpx.Limits(max_connections=5, max_keepalive_connections=5), transport=self._transport,
        )
        return self

    async def __aexit__(self, exc_type=None, exc=None, tb=None):
        client, self._client = self._client, None
        if client is not None:
            try:
                await client.aclose()
            except (Exception, asyncio.CancelledError) as close_error:
                if exc_type is not None:
                    return False  # Preserve the original service error/timeout/cancel.
                if isinstance(close_error, asyncio.CancelledError):
                    raise
                raise NtsServiceError("NTS_UNAVAILABLE") from None

    async def _post(self, operation, body):
        if self._client is None:
            raise NtsServiceError("NTS_UNAVAILABLE")
        try:
            async with asyncio.timeout(self.settings.request_timeout):
                async with self._client.stream("POST", BASE_URL + operation,
                    params={"returnType": "JSON"},
                    headers={"Authorization": "Infuser " + self.settings.api_key,
                             "Accept": "application/json", "Accept-Encoding": "identity"}, json=body) as response:
                    status = response.status_code
                    if status in {401, 403}:
                        raise NtsServiceError("NTS_AUTHENTICATION_FAILED")
                    if status == 429:
                        raise NtsServiceError("NTS_RATE_LIMITED")
                    if status >= 500 or 300 <= status < 400:
                        raise NtsServiceError("NTS_UNAVAILABLE")
                    if status != 200:
                        raise NtsServiceError("NTS_REQUEST_REJECTED")
                    if (response.headers.get("content-type", "").split(";", 1)[0].lower().strip() != "application/json"
                            or response.headers.get("content-encoding", "identity").lower() != "identity"):
                        raise _invalid_response()
                    content = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(content) + len(chunk) > MAX_RESPONSE_BYTES:
                            raise _invalid_response()
                        content.extend(chunk)
            try:
                return json.loads(content.decode("utf-8-sig"), object_pairs_hook=_unique_object)
            except (ValueError, UnicodeError, RecursionError):
                raise _invalid_response() from None
        except NtsServiceError:
            raise
        except asyncio.CancelledError:
            raise
        except (httpx.TimeoutException, TimeoutError):
            raise NtsServiceError("NTS_TIMEOUT") from None
        except Exception:
            raise NtsServiceError("NTS_UNAVAILABLE") from None

    async def status(self, business_number: str) -> BusinessStatus:
        number = normalize_business_number(business_number)
        payload = await self._post("/status", {"b_no": [number]})
        item = _item(payload, number)
        registered = item.get("b_stt_cd") != ""
        # The provider omits optional match_cnt for zero-match responses.
        # Classify the validated per-item fields, and reject a contradictory count.
        result = _status(item, number, registered=registered)
        if "match_cnt" in payload:
            _integer(payload, "match_cnt", {1 if registered else 0})
        return result

    async def validate(self, business_number: str, opening_date: str, representative_name: str) -> BusinessValidation:
        number = normalize_business_number(business_number)
        opening = normalize_opening_date(opening_date)
        representative = normalize_representative(representative_name)
        payload = await self._post("/validate", {"businesses": [
            {"b_no": number, "start_dt": opening, "p_nm": representative},
        ]})
        item = _item(payload, number)
        valid = item.get("valid")
        if not isinstance(valid, str) or valid not in {"01", "02"}:
            raise _invalid_response()
        # valid_cnt is optional in Swagger and absent for the observed mismatch.
        if "valid_cnt" in payload:
            _integer(payload, "valid_cnt", {1 if valid == "01" else 0})
        if valid == "02":
            if item.get("status") not in (None, {}):
                raise _invalid_response()
            return BusinessValidation(number, False, None)
        return BusinessValidation(number, True, _status(item.get("status"), number, registered=True))
