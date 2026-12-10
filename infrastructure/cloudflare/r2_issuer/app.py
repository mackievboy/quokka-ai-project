"""Internal issuer for development R2 store thumbnail reads."""

import base64
import hashlib
import hmac
import json
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import UUID

import jwt
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.requests import ClientDisconnect

ISSUE_PATH = "/internal/r2/temporary-credentials"
DEVELOPMENT_BUCKET = "quokka-dev-store-thumbnails"
RELAY_TTL_SECONDS = 120
MAX_REQUEST_BYTES = 4096
REQUEST_FIELDS = ("store_id", "asset_id", "content_type", "purpose")
ERRORS = {
    400: ("INVALID_CREDENTIAL_REQUEST", "The credential request is invalid."),
    401: ("SERVICE_AUTHENTICATION_FAILED", "Service authentication failed."),
    403: ("CREDENTIAL_SCOPE_FORBIDDEN", "The requested credential scope is unavailable."),
    503: ("CREDENTIAL_ISSUANCE_UNAVAILABLE", "Credential issuance is temporarily unavailable."),
}


@dataclass(frozen=True)
class IssuerSettings:
    account_id: str
    parent_access_key_id: str = field(repr=False)
    parent_secret_access_key: str = field(repr=False)
    service_bearer: str = field(repr=False)

    @classmethod
    def from_environment(cls) -> "IssuerSettings":
        names = (
            "R2_ISSUER_ACCOUNT_ID",
            "R2_ISSUER_PARENT_ACCESS_KEY_ID",
            "R2_ISSUER_PARENT_SECRET_ACCESS_KEY",
            "R2_ISSUER_SERVICE_BEARER",
        )
        values = []
        for name in names:
            value = os.environ.get(name, "")
            if not re.fullmatch(r"[!-~]+", value):
                raise RuntimeError(f"Missing or invalid issuer setting: {name}.")
            values.append(value)
        account_id, access_key_id, signing_secret, service_bearer = values
        if not re.fullmatch(r"[0-9a-f]{32}", account_id):
            raise RuntimeError("Invalid issuer setting: R2_ISSUER_ACCOUNT_ID.")
        if hmac.compare_digest(signing_secret, service_bearer):
            raise RuntimeError("Issuer signing secret and service Bearer must be separate.")
        return cls(account_id, access_key_id, signing_secret, service_bearer)

    @property
    def r2_host(self) -> str:
        return f"{self.account_id}.r2.cloudflarestorage.com"


class InvalidCredentialRequest(ValueError):
    def __init__(self, fields: tuple[str, ...] = ()) -> None:
        super().__init__("Invalid credential request.")
        self.fields = fields


def _error(status: int, fields: tuple[str, ...] = ()) -> JSONResponse:
    code, message = ERRORS[status]
    headers = {"WWW-Authenticate": "Bearer"} if status == 401 else None
    return JSONResponse(
        {"error": {"code": code, "message": message, "fields": list(fields)}},
        status_code=status,
        headers=headers,
    )


def _authenticated(request: Request, expected: str) -> bool:
    headers = request.headers.getlist("authorization")
    if len(headers) != 1:
        return False
    scheme, _, token = headers[0].partition(" ")
    return scheme.lower() == "bearer" and hmac.compare_digest(
        token.encode("utf-8"), expected.encode("utf-8")
    )


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise InvalidCredentialRequest()
    return fields


async def _read_payload(request: Request) -> dict[str, object]:
    media_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if media_type != "application/json" or request.scope["query_string"]:
        raise InvalidCredentialRequest()
    raw = bytearray()
    try:
        async for chunk in request.stream():
            if len(raw) + len(chunk) > MAX_REQUEST_BYTES:
                raise InvalidCredentialRequest()
            raw.extend(chunk)
        payload = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError, ClientDisconnect):
        raise InvalidCredentialRequest() from None
    if not isinstance(payload, dict):
        raise InvalidCredentialRequest()
    return payload


def _canonical_uuid(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        return str(UUID(value)) == value
    except ValueError:
        return False


def _validate_payload(payload: dict[str, object]) -> None:
    checks = {
        "store_id": _canonical_uuid(payload.get("store_id")),
        "asset_id": _canonical_uuid(payload.get("asset_id")),
        "content_type": payload.get("content_type") == "image/jpeg",
        "purpose": payload.get("purpose") in ("relay_read", "upload"),
    }
    invalid_fields = tuple(name for name in REQUEST_FIELDS if not checks[name])
    if invalid_fields or set(payload) - set(REQUEST_FIELDS):
        raise InvalidCredentialRequest(invalid_fields)


def _issue_read_credentials(settings: IssuerSettings, object_key: str) -> dict[str, str]:
    issued_at = int(time.time())
    expires_at = issued_at + RELAY_TTL_SECONDS
    # Cloudflare R2 local signing uses the parent key to sign an action- and path-scoped JWT.
    claims = {
        "bucket": DEVELOPMENT_BUCKET,
        "actions": ["GetObject"],
        "paths": {"prefixPaths": [], "objectPaths": [object_key]},
        "sub": settings.account_id,
        "iss": settings.parent_access_key_id,
        "aud": settings.r2_host,
        "iat": issued_at,
        "exp": expires_at,
    }
    signed_token = jwt.encode(claims, settings.parent_secret_access_key, algorithm="HS256")
    token_bytes = signed_token.encode("ascii")
    return {
        "object_key": object_key,
        "access_key_id": settings.parent_access_key_id,
        "secret_access_key": hashlib.sha256(token_bytes).hexdigest(),
        "session_token": base64.b64encode(b"jwt/" + token_bytes).decode("ascii"),
        "expires_at": datetime.fromtimestamp(expires_at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def create_app(settings: IssuerSettings | None = None) -> FastAPI:
    """Mount the issuer without exposing schema or interactive documentation routes."""
    config = settings if settings is not None else IssuerSettings.from_environment()
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False)

    @app.middleware("http")
    async def prevent_cache(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post(ISSUE_PATH)
    async def issue(request: Request) -> JSONResponse:
        if not _authenticated(request, config.service_bearer):
            return _error(401)
        try:
            payload = await _read_payload(request)
            _validate_payload(payload)
        except InvalidCredentialRequest as error:
            return _error(400, error.fields)
        if payload["purpose"] == "upload":
            return _error(403, ("purpose",))

        object_key = f"stores/{payload['store_id']}/thumbnails/{payload['asset_id']}.jpg"
        try:
            credentials = _issue_read_credentials(config, object_key)
        except Exception:
            # Signing exceptions stay internal because they can contain credential material.
            return _error(503)
        return JSONResponse(credentials)

    return app
