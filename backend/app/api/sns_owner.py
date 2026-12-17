"""Explicitly mounted candidate. Never takes an account, image URL or caption from a client."""
import json
import re

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from app.api.owner_common import OwnerRoute, authorized, path_id, query, unique_object
from app.services.sns_publication import PublicationError
from app.services.sns_owner import OwnerInstagram, owner_source
from app.services.sns_publication_sql import PublicationRepository

PATH = "/owner/stores/{store_id}/ad-jobs/{job_id}/instagram"
MAX_APPROVAL_BODY_BYTES = 16384


def _publication_error_response(exc: PublicationError) -> JSONResponse:
    if exc.code == "VALIDATION_ERROR":
        code, status = "VALIDATION_ERROR", 400
    elif exc.code in ("NOT_AUTHORIZED", "PUBLICATION_NOT_FOUND"):
        code, status = "PUBLICATION_NOT_FOUND", 404
    elif exc.code in ("PUBLICATION_RESULT_UNKNOWN", "PREPARATION_RESULT_UNCONFIRMED",
                      "PUBLICATION_CONFIRMATION_PENDING"):
        code, status = "PUBLICATION_CONFIRMATION_PENDING", 409
    elif exc.code in ("INPUT_CHANGED", "EXPIRED", "PREPARATION_RESTART_FORBIDDEN",
                      "PUBLICATION_LIMIT", "APPROVAL_REVOKED", "STALE_APPROVAL",
                      "PUBLICATION_ALREADY_IN_PROGRESS"):
        code, status = exc.code, 409
    elif exc.code == "PUBLISH_IMAGE_UNSUPPORTED":
        code, status = "PUBLISH_IMAGE_UNSUPPORTED", 422
    elif exc.code == "PUBLISH_CONVERSION_BUSY":
        code, status = "PUBLISH_CONVERSION_BUSY", 429
    else:
        code, status = "PUBLICATION_UNAVAILABLE", 503
    return JSONResponse({"error": {"code": code}}, status_code=status)


async def _read_empty_body(request: Request) -> None:
    async for chunk in request.stream():
        if chunk:
            raise PublicationError("VALIDATION_ERROR")


async def _read_json_body(request: Request):
    if (len(request.headers.getlist("content-type")) != 1
            or request.headers["content-type"].split(";", 1)[0].strip().lower() != "application/json"
            or request.headers.get("content-encoding", "identity").lower() != "identity"):
        raise PublicationError("VALIDATION_ERROR")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_APPROVAL_BODY_BYTES:
            raise PublicationError("VALIDATION_ERROR")
        body.extend(chunk)
    def bad_constant(_value):
        raise ValueError()
    try:
        return json.loads(
            body.decode("utf-8"),
            object_pairs_hook=unique_object,
            parse_constant=bad_constant,
        )
    except (ValueError, UnicodeError, RecursionError):
        raise PublicationError("VALIDATION_ERROR") from None


def attach_instagram(app, *, publisher_pool, account, connection, sign_jpeg, clock_policy,
                     approval_service=None):
    """Compose before startup. The owner result service owns auth and its read-only pool."""
    publications = PublicationRepository(publisher_pool)

    async def read(actor, store, job):
        load = owner_source(app.state.runtime.repository, publications, account)
        return await load(actor, store, job)

    service = OwnerInstagram(publications, read, account, connection, sign_jpeg, clock_policy)
    app.include_router(instagram_router(service, approval_service=approval_service))
    return service


def instagram_router(service, *, approval_service=None):
    router = APIRouter(route_class=OwnerRoute)

    async def handle(request, action):
        async with authorized(request, request.app.state.runtime) as (_, actor):
            query(request, set())
            store, job = path_id(request, "store_id"), path_id(request, "job_id")
        # Authentication uses the bounded owner deadline. Preparation has a separate leased deadline.
        try:
            if action == "approve":
                tags = request.headers.getlist("if-match")
                if len(tags) != 1 or not re.fullmatch(r'"[a-f0-9]{64}"', tags[0]):
                    raise PublicationError("INPUT_CHANGED")
                return await service.approve(actor, store, job, tags[0][1:-1])
            if action == "prepare":
                return await service.prepare(actor, store, job)
            return await service.status(actor, store, job)
        except PublicationError as exc:
            return _publication_error_response(exc)

    @router.post(PATH + "/prepare")
    async def prepare(request: Request):
        return await handle(request, "prepare")

    @router.get(PATH)
    async def status(request: Request):
        return await handle(request, "status")

    @router.post(PATH + "/approve")
    async def approve(request: Request):
        return await handle(request, "approve")

    if approval_service is not None:
        @router.post(PATH + "/publish-asset")
        async def create_publish_asset(request: Request):
            async with authorized(request, request.app.state.runtime) as (_, actor):
                query(request, set())
                store, job = path_id(request, "store_id"), path_id(request, "job_id")
            try:
                await _read_empty_body(request)
                item, replayed = await approval_service.create_publish_asset(actor, store, job)
                return JSONResponse(
                    {"item": item, "replayed": replayed},
                    status_code=200 if replayed else 201,
                )
            except PublicationError as exc:
                return _publication_error_response(exc)

        @router.get(PATH + "/publish-asset/content")
        async def get_publish_asset_content(request: Request):
            async with authorized(request, request.app.state.runtime) as (_, actor):
                query(request, set())
                store, job = path_id(request, "store_id"), path_id(request, "job_id")
            try:
                body = await approval_service.get_publish_asset_content(actor, store, job)
                return Response(
                    content=body,
                    status_code=200,
                    media_type="image/jpeg",
                    headers={
                        "X-Content-Type-Options": "nosniff",
                        "Content-Disposition": 'inline; filename="instagram-publish.jpg"',
                    },
                )
            except PublicationError as exc:
                return _publication_error_response(exc)

        @router.post(PATH + "/approval")
        async def issue_approval(request: Request):
            async with authorized(request, request.app.state.runtime) as (_, actor):
                query(request, set())
                store, job = path_id(request, "store_id"), path_id(request, "job_id")
            try:
                keys = request.headers.getlist("idempotency-key")
                if len(keys) > 1:
                    raise PublicationError("VALIDATION_ERROR")
                idempotency_key = keys[0] if keys else None
                payload = await _read_json_body(request)
                item, replayed = await approval_service.issue_approval(
                    actor, store, job, payload, idempotency_key=idempotency_key,
                )
                return JSONResponse(
                    {"item": item, "replayed": replayed},
                    status_code=200 if replayed else 201,
                )
            except PublicationError as exc:
                return _publication_error_response(exc)

        @router.delete(PATH + "/approval")
        async def revoke_approval(request: Request):
            async with authorized(request, request.app.state.runtime) as (_, actor):
                query(request, set())
                store, job = path_id(request, "store_id"), path_id(request, "job_id")
            try:
                await _read_empty_body(request)
                await approval_service.revoke_approval(actor, store, job)
                return Response(status_code=204)
            except PublicationError as exc:
                return _publication_error_response(exc)

    return router
