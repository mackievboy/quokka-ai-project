"""Explicitly mounted candidate. Never takes an account, image URL or caption from a client."""
import re

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.api.owner_common import OwnerRoute, authorized, path_id, query
from app.services.sns_publication import PublicationError
from app.services.sns_owner import OwnerInstagram, owner_source
from app.services.sns_publication_sql import PublicationRepository

PATH = "/owner/stores/{store_id}/ad-jobs/{job_id}/instagram"


def _require_publish_asset_store(publish_asset_store):
    repository = getattr(publish_asset_store, "repository", None)
    if (
        publish_asset_store is None
        or repository is None
        or not callable(getattr(repository, "verify_completed", None))
    ):
        raise PublicationError("INVALID_PUBLICATION_CONFIGURATION")
    return publish_asset_store


def attach_instagram(app, *, publisher_pool, account, connection, sign_jpeg, clock_policy,
                     publish_asset_store):
    """Compose before startup. Requires a valid publish_asset_store (Fail-Closed)."""
    store = _require_publish_asset_store(publish_asset_store)
    publications = PublicationRepository(publisher_pool,caption_consents=True)

    async def read(actor, store_id, job):
        load = owner_source(app.state.runtime.repository, publications, account)
        return await load(actor, store_id, job)

    service = OwnerInstagram(
        publications,
        read,
        account,
        connection,
        sign_jpeg,
        clock_policy,
        publish_asset_store=store,
        require_publish_asset_store=True,
        require_caption_consent=True,
    )
    app.include_router(instagram_router(service))
    return service


def instagram_router(service):
    router = APIRouter(route_class=OwnerRoute)

    async def handle(request, action):
        async with authorized(request, request.app.state.runtime) as (_, actor):
            query(request, set())
            store, job = path_id(request, "store_id"), path_id(request, "job_id")
        # Authentication uses the bounded owner deadline. Preparation has a separate leased deadline.
        try:
            if action in ('prepare','approve') and getattr(request.app.state,'sns_auto_publishing',False):
                raise PublicationError('PUBLICATION_AUTOMATED')
            if action == "approve":
                tags = request.headers.getlist("if-match")
                if len(tags) != 1 or not re.fullmatch(r'"[a-f0-9]{64}"', tags[0]):
                    raise PublicationError("INPUT_CHANGED")
                return await service.approve(actor, store, job, tags[0][1:-1])
            if action == "prepare":
                return await service.prepare(actor, store, job)
            return await service.status(actor, store, job)
        except PublicationError as exc:
            if exc.code in ("NOT_AUTHORIZED", "PUBLICATION_NOT_FOUND"):
                code, status = "PUBLICATION_NOT_FOUND", 404
            elif exc.code in ("PUBLICATION_RESULT_UNKNOWN", "PREPARATION_RESULT_UNCONFIRMED"):
                code, status = "PUBLICATION_CONFIRMATION_PENDING", 409
            elif exc.code in ("INPUT_CHANGED", "EXPIRED", "PREPARATION_RESTART_FORBIDDEN",
                              "PUBLICATION_AUTOMATED",
                              "PUBLICATION_LIMIT", "APPROVAL_REVOKED", "STALE_APPROVAL"):
                code, status = exc.code, 409
            else:
                code, status = "PUBLICATION_UNAVAILABLE", 503
            return JSONResponse({"error": {"code": code}}, status_code=status)

    @router.post(PATH + "/prepare")
    async def prepare(request: Request):
        return await handle(request, "prepare")

    @router.get(PATH)
    async def status(request: Request):
        return await handle(request, "status")

    @router.post(PATH + "/approve")
    async def approve(request: Request):
        return await handle(request, "approve")

    return router
