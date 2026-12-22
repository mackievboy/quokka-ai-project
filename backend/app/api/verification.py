"""Opt-in PR #44 HTTP boundary, with local errors and bounded body reception."""

import asyncio
import json
import logging

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from fastapi.security import HTTPBearer
from pydantic import ValidationError

from app.schemas.ad_jobs import idempotency_key as validate_idempotency_key
from app.schemas.verification import (INPUT_FIELDS, VerificationErrorResponse,
    VerificationInput, VerificationResponse)
from app.security.dependencies import authentication_dependency
from app.security.errors import AuthenticationUnavailable, InvalidAccessToken, MissingAccessToken
from app.security.verification_limits import VerificationRateLimited
from app.services.nts import NtsInputError, NtsServiceError
from app.services.verification import VerificationForbidden, VerificationRuntime

logger = logging.getLogger(__name__)
PATH = "/verification/business/validate"
MAX_BODY_BYTES = 4096
ERRORS = {
    "REQUEST_TOO_LARGE": (413, "Request body is too large."),
    "VALIDATION_ERROR": (422, "Invalid verification input."),
    "AUTHENTICATION_REQUIRED": (401, "An authenticated session is required."),
    "VERIFICATION_FORBIDDEN": (403, "Verification is not permitted."),
    "VERIFICATION_RATE_LIMITED": (429, "Verification limit exceeded."),
    "VERIFICATION_INVALID_RESPONSE": (502, "Verification response is invalid."),
    "VERIFICATION_UNAVAILABLE": (503, "Verification is temporarily unavailable."),
    "VERIFICATION_TIMEOUT": (504, "Verification timed out."),
    "INTERNAL_ERROR": (500, "Verification could not be completed."),
}


class VerificationHTTPError(Exception):
    def __init__(self, code, fields=()):
        self.code, self.fields = code, fields
        super().__init__("Verification request rejected.")


def error_response(code, fields=(), retry_after=None):
    status, message = ERRORS[code]
    headers = {"Cache-Control": "no-store"}
    if retry_after is not None:
        headers["Retry-After"] = str(retry_after)
    if status == 401:
        headers["WWW-Authenticate"] = "Bearer"
    return JSONResponse(status_code=status, headers=headers,
        content={"error": {"code": code, "message": message, "fields": list(fields)}})


class VerificationRoute(APIRoute):
    def get_route_handler(self):
        original = super().get_route_handler()

        async def safe_handler(request):
            try:
                response = await original(request)
            except VerificationHTTPError as error:
                response = error_response(error.code, error.fields)
            except (MissingAccessToken, InvalidAccessToken):
                response = error_response("AUTHENTICATION_REQUIRED")
            except AuthenticationUnavailable:
                response = error_response("VERIFICATION_UNAVAILABLE")
            except VerificationForbidden:
                response = error_response("VERIFICATION_FORBIDDEN")
            except VerificationRateLimited as error:
                response = error_response("VERIFICATION_RATE_LIMITED", retry_after=error.retry_after)
            except NtsInputError as error:
                fields = (error.field_name,) if error.field_name in INPUT_FIELDS else ()
                response = error_response("VALIDATION_ERROR", fields)
            except NtsServiceError as error:
                code = {"NTS_TIMEOUT": "VERIFICATION_TIMEOUT",
                        "NTS_INVALID_RESPONSE": "VERIFICATION_INVALID_RESPONSE"}.get(
                            error.code, "VERIFICATION_UNAVAILABLE")
                response = error_response(code)
            except TimeoutError:
                response = error_response("VERIFICATION_TIMEOUT")
            except Exception:
                # Never format raw exceptions or validation input/context.
                logger.error("Verification request failed: unexpected error.")
                response = error_response("INTERNAL_ERROR")
            # CancelledError propagates; no success/error response for cancellation.
            response.headers["Cache-Control"] = "no-store"
            return response
        return safe_handler


class VerificationNoStoreMiddleware:
    """Include method errors on this exact path, without changing other APIs."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("path") != PATH:
            return await self.app(scope, receive, send)

        async def no_store(message):
            if message["type"] == "http.response.start":
                message = dict(message, headers=[(k, v) for k, v in message.get("headers", [])
                    if k.lower() != b"cache-control"] + [(b"cache-control", b"no-store")])
            await send(message)
        await self.app(scope, receive, no_store)


async def bounded_body(request):
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_BODY_BYTES:
            raise VerificationHTTPError("REQUEST_TOO_LARGE")
        body.extend(chunk)
    return body


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON field.")
        result[key] = value
    return result


def invalid_constant(value):
    raise ValueError("Invalid JSON constant.")


def validated_input(body):
    try:
        value = json.loads(body.decode("utf-8"), object_pairs_hook=unique_object,
                           parse_constant=invalid_constant)
    except (ValueError, UnicodeError, RecursionError):
        raise VerificationHTTPError("VALIDATION_ERROR") from None
    try:
        return VerificationInput.model_validate(value)
    except ValidationError as error:
        problems = error.errors(include_input=False, include_context=False)
        fields = []
        if all(p["loc"] and p["loc"][0] in INPUT_FIELDS for p in problems):
            fields = [name for name in INPUT_FIELDS if any(p["loc"][0] == name for p in problems)]
        raise VerificationHTTPError("VALIDATION_ERROR", fields) from None


def create_verification_router(runtime):
    """One app-owned runtime/limiter; no per-request client or quota reset."""
    router = APIRouter(route_class=VerificationRoute, tags=["business-verification"])

    @router.post(PATH, response_model=VerificationResponse,
        responses={status: {"model": VerificationErrorResponse} for status, _ in ERRORS.values()},
        openapi_extra={"requestBody": {"required": True, "content": {"application/json": {
            "schema": VerificationInput.model_json_schema()}}}})
    async def verify(request: Request, _bearer=Depends(HTTPBearer(auto_error=False))):
        # HTTPBearer documents the scheme. The existing dependency below enforces
        # duplicate/length checks and real signature/claim verification.
        body = await bounded_body(request)
        current = runtime() if callable(runtime) else runtime
        if not isinstance(current, VerificationRuntime):
            raise NtsServiceError("NTS_UNAVAILABLE")
        # Upload reception is outside this agreed business deadline. Auth,
        # validation, admission, provider work and response construction share it.
        async with asyncio.timeout(current.deadline_seconds):
            user = await authentication_dependency(current.verifier)(request)
            media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if request.query_params or media_type != "application/json":
                raise VerificationHTTPError("VALIDATION_ERROR")
            values = validated_input(body)
            raw_idem_headers = request.headers.getlist("idempotency-key")
            idem_key: str | None = None
            if len(raw_idem_headers) > 1:
                raise VerificationHTTPError("VALIDATION_ERROR")
            if len(raw_idem_headers) == 1:
                try:
                    idem_key = validate_idempotency_key(raw_idem_headers[0])
                except ValueError:
                    raise VerificationHTTPError("VALIDATION_ERROR") from None
            result = await current.validate(user, values, idempotency_key=idem_key)
            return JSONResponse(result.model_dump(mode="json"), headers={"Cache-Control": "no-store"})
    return router
