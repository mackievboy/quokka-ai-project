"""Opt-in HTTP router for owner registration applications (not activated by default).

- POST /owner/applications (202 Accepted new, 200 OK idempotent replay)
- GET /owner/applications (applicant's own applications only)
- GET /owner/applications/{application_id} (applicant's own detail + safe events only)
- Admin approval/rejection HTTP routes are intentionally NOT exposed until admin policy is finalized.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import json
import logging
import re
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from fastapi.security import HTTPBearer
from pydantic import ValidationError

from app.schemas.ad_jobs import canonical_id, idempotency_key as validate_idempotency_key
from app.schemas.owner_registration import (
    APPLICATION_INPUT_FIELDS,
    OwnerApplicationCreate,
    OwnerApplicationCreateResponse,
    OwnerApplicationDetailResponse,
    OwnerApplicationListResponse,
)
from app.security.dependencies import authentication_dependency
from app.security.errors import AuthenticationUnavailable, InvalidAccessToken, MissingAccessToken
from app.security.jwt import AuthenticatedUser
from app.services.owner_registration import OwnerRegistrationError, OwnerRegistrationRuntime

logger = logging.getLogger(__name__)
BASE_PATH = "/owner/applications"
MAX_BODY_BYTES = 8192

ERRORS = {
    "AUTHENTICATION_REQUIRED": (401, "An authenticated session is required."),
    "INVALID_QUERY": (400, "Invalid query parameters."),
    "REQUEST_TOO_LARGE": (413, "Request body is too large."),
    "VALIDATION_ERROR": (422, "Invalid owner registration request."),
    "VERIFICATION_REF_INVALID": (422, "Verification reference is invalid."),
    "VERIFICATION_REF_EXPIRED": (422, "Verification reference has expired."),
    "VERIFICATION_REF_USED": (422, "Verification reference has already been used."),
    "APPLICATION_NOT_FOUND": (404, "Owner application not found."),
    "IDEMPOTENCY_CONFLICT": (409, "This idempotency key was used for different input."),
    "SERVICE_UNAVAILABLE": (503, "Owner registration service is temporarily unavailable."),
    "INTERNAL_ERROR": (500, "Owner registration operation could not be completed."),
}


def error_response(code: str, fields: tuple[str, ...] = ()) -> JSONResponse:
    if code not in ERRORS:
        code = "INTERNAL_ERROR"
    status, message = ERRORS[code]
    headers = {"Cache-Control": "no-store"}
    if status == 401:
        headers["WWW-Authenticate"] = "Bearer"
    safe_fields = [name for name in APPLICATION_INPUT_FIELDS if name in fields]
    return JSONResponse(
        status_code=status,
        headers=headers,
        content={"error": {"code": code, "message": message, "fields": safe_fields}},
    )


class OwnerRegistrationRoute(APIRoute):
    def get_route_handler(self):
        original = super().get_route_handler()

        async def safe_handler(request: Request):
            try:
                response = await original(request)
            except (MissingAccessToken, InvalidAccessToken):
                response = error_response("AUTHENTICATION_REQUIRED")
            except AuthenticationUnavailable:
                response = error_response("SERVICE_UNAVAILABLE")
            except OwnerRegistrationError as error:
                response = error_response(error.code, error.fields)
            except TimeoutError:
                response = error_response("SERVICE_UNAVAILABLE")
            except Exception:
                # Never log raw request bodies, tokens, business numbers, or verification refs.
                logger.error("Owner registration request failed: unexpected error.")
                response = error_response("INTERNAL_ERROR")
            response.headers["Cache-Control"] = "no-store"
            return response

        return safe_handler


class OwnerRegistrationNoStoreMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope.get("path", "").startswith(BASE_PATH):
            return await self.app(scope, receive, send)

        async def no_store(message):
            if message["type"] == "http.response.start":
                message = dict(
                    message,
                    headers=[
                        (k, v) for k, v in message.get("headers", []) if k.lower() != b"cache-control"
                    ]
                    + [(b"cache-control", b"no-store")],
                )
            await send(message)

        await self.app(scope, receive, no_store)


@asynccontextmanager
async def _authorized(request: Request, runtime):
    current = runtime() if callable(runtime) else runtime
    if not isinstance(current, OwnerRegistrationRuntime):
        raise OwnerRegistrationError("SERVICE_UNAVAILABLE")
    async with asyncio.timeout(current.deadline_seconds):
        user = await authentication_dependency(current.verifier)(request)
        if not isinstance(user, AuthenticatedUser) or not isinstance(user.user_id, UUID):
            raise InvalidAccessToken()
        yield current, user.user_id


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON field.")
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError("Invalid JSON constant.")


async def _parse_create_input(request: Request) -> tuple[str, OwnerApplicationCreate]:
    if request.query_params:
        raise OwnerRegistrationError("INVALID_QUERY")
    content_types = request.headers.getlist("content-type")
    if (
        len(content_types) != 1
        or content_types[0].split(";", 1)[0].strip().lower() != "application/json"
        or request.headers.get("content-encoding", "identity").lower() != "identity"
    ):
        raise OwnerRegistrationError("VALIDATION_ERROR")

    idem_headers = request.headers.getlist("idempotency-key")
    if len(idem_headers) != 1:
        raise OwnerRegistrationError("VALIDATION_ERROR", ("idempotency_key",))
    try:
        idem_key = validate_idempotency_key(idem_headers[0])
    except ValueError:
        raise OwnerRegistrationError("VALIDATION_ERROR", ("idempotency_key",)) from None

    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_BODY_BYTES:
            raise OwnerRegistrationError("REQUEST_TOO_LARGE")
        body.extend(chunk)
    try:
        raw = json.loads(
            body.decode("utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_invalid_constant,
        )
        parsed = OwnerApplicationCreate.model_validate(raw)
        return idem_key, parsed
    except ValidationError as error:
        fields = tuple(
            p["loc"][0]
            for p in error.errors(include_input=False, include_context=False)
            if p["loc"] and p["loc"][0] in APPLICATION_INPUT_FIELDS
        )
        raise OwnerRegistrationError("VALIDATION_ERROR", fields) from None
    except (ValueError, UnicodeError, RecursionError):
        raise OwnerRegistrationError("VALIDATION_ERROR") from None


def _parse_query(request: Request, allowed: set[str]) -> dict[str, str]:
    values: dict[str, str] = {}
    for key, value in request.query_params.multi_items():
        if key not in allowed or key in values:
            raise OwnerRegistrationError("INVALID_QUERY")
        values[key] = value
    return values


def _parse_limit(raw: str | None) -> int:
    if raw is None:
        return 20
    if re.fullmatch(r"[1-9][0-9]{0,2}", raw) is None:
        raise OwnerRegistrationError("INVALID_QUERY")
    num = int(raw)
    if not 1 <= num <= 100:
        raise OwnerRegistrationError("INVALID_QUERY")
    return num


def _parse_uuid(raw: str, code: str = "INVALID_QUERY") -> UUID:
    try:
        return UUID(canonical_id(raw))
    except ValueError:
        raise OwnerRegistrationError(code) from None


def create_owner_registration_router(runtime) -> APIRouter:
    router = APIRouter(route_class=OwnerRegistrationRoute, tags=["owner-registration"])

    @router.post(
        BASE_PATH,
        response_model=OwnerApplicationCreateResponse,
        openapi_extra={
            "parameters": [
                {
                    "name": "Idempotency-Key",
                    "in": "header",
                    "required": True,
                    "schema": {"type": "string", "minLength": 16, "maxLength": 128},
                }
            ],
            "requestBody": {
                "required": True,
                "content": {"application/json": {"schema": OwnerApplicationCreate.model_json_schema()}},
            },
        },
    )
    async def submit_application(request: Request, _bearer=Depends(HTTPBearer(auto_error=False))):
        async with _authorized(request, runtime) as (current, actor):
            idem_key, payload = await _parse_create_input(request)
            request_id = request.headers.get("x-request-id")
            if request_id and re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", request_id) is None:
                request_id = None
            item, replayed = await current.repository.submit_application(
                actor, idem_key, payload, request_id=request_id
            )
            body = OwnerApplicationCreateResponse(item=item, replayed=replayed).model_dump(mode="json")
            return JSONResponse(status_code=200 if replayed else 202, content=body, headers={"Cache-Control": "no-store"})

    @router.get(BASE_PATH, response_model=OwnerApplicationListResponse)
    async def list_applications(request: Request, _bearer=Depends(HTTPBearer(auto_error=False))):
        async with _authorized(request, runtime) as (current, actor):
            params = _parse_query(request, {"limit", "after"})
            limit = _parse_limit(params.get("limit"))
            after = _parse_uuid(params["after"]) if "after" in params else None
            items, next_after = await current.repository.list_applications(actor, limit=limit, after=after)
            body = OwnerApplicationListResponse(items=items, next_after=next_after).model_dump(mode="json")
            return JSONResponse(status_code=200, content=body, headers={"Cache-Control": "no-store"})

    @router.get(BASE_PATH + "/{application_id}", response_model=OwnerApplicationDetailResponse)
    async def get_application_detail(
        application_id: str,
        request: Request,
        _bearer=Depends(HTTPBearer(auto_error=False)),
    ):
        async with _authorized(request, runtime) as (current, actor):
            if request.query_params:
                raise OwnerRegistrationError("INVALID_QUERY")
            app_uuid = _parse_uuid(application_id, code="INVALID_QUERY")
            item, events = await current.repository.get_application_detail(actor, app_uuid)
            body = OwnerApplicationDetailResponse(item=item, events=events).model_dump(mode="json")
            return JSONResponse(status_code=200, content=body, headers={"Cache-Control": "no-store"})

    return router
