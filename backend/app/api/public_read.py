"""Opt-in public HTTP candidates; no default DB, catalog, key, or fake dataset."""

import asyncio
import logging
import re
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.exceptions import ResponseValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import ValidationError

from app.core.cursor import InvalidCursor, MAX_CURSOR_LENGTH
from app.schemas.public_read import (Category, DetailResponse, ErrorResponse, Page, PublicMenu,
    StoreSummary, detail_dto, menu_dto, region_ref, summary_dto)
from app.services.public_read import (InvalidQuery, InvalidReadData, ReadItem, ReadQuery,
    _validate_key, distance_m, list_stores, read_state)
from app.services.public_read_source import (PublicReadRequest, PublicReadRuntime, PublicReadSnapshot,
    PublicReadPageSource, ReadSourceUnavailable, StoreNotFound, menu_cursor, menu_page,
    menu_page_for_store, public_store)

logger = logging.getLogger(__name__)

MESSAGES = {
    "INVALID_QUERY": "Invalid query parameters.",
    "INVALID_CURSOR": "Invalid or expired cursor. Restart from the first page.",
    "STORE_NOT_FOUND": "Store not found.",
    "SERVICE_UNAVAILABLE": "Public information is temporarily unavailable.",
    "INTERNAL_ERROR": "An internal error occurred.",
}

QUERY_SCHEMAS = {
    "q": {"type": "string", "description": "Trimmed before the 100 Unicode code point limit; literal substring search."},
    "category": {"type": "string", "minLength": 1, "maxLength": 64},
    "region": {"type": "string", "minLength": 1, "maxLength": 64,
               "description": "Active sido includes its sigungu children; sigungu matches exactly."},
    "open_now": {"type": "string", "enum": ["true", "false"], "default": "false"},
    "sort": {"type": "string", "enum": ["newest", "distance"], "default": "newest"},
    "latitude": {"type": "number", "minimum": -90, "maximum": 90,
                 "description": "Finite number; latitude and longitude are required together for distance sorting."},
    "longitude": {"type": "number", "minimum": -180, "maximum": 180},
    "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20,
              "description": "Unsigned decimal digits only; no sign or fractional part."},
    "cursor": {"type": "string", "minLength": 1, "maxLength": MAX_CURSOR_LENGTH},
}


def query_documentation(*names: str, store_path: bool = False) -> dict:
    parameters = [{"name": name, "in": "query", "required": False,
                   "schema": QUERY_SCHEMAS[name]} for name in names]
    if store_path:
        parameters.insert(0, {"name": "store_id", "in": "path", "required": True,
                              "schema": {"type": "string", "format": "uuid"},
                              "description": "Hyphenated UUID; malformed input returns 400."})
    return {"parameters": parameters}


class QueryError(ValueError):
    def __init__(self, *fields: str):
        self.fields = fields


def error_response(status: int, code: str, fields=()) -> JSONResponse:
    # Never include input values, raw exceptions, SQL or validation input/context.
    return JSONResponse(status_code=status, headers={"Cache-Control": "no-store"},
                        content={"error": {"code": code, "message": MESSAGES[code],
                                           "fields": list(fields)}})


class PublicReadRoute(APIRoute):
    """Handle errors locally; health/auth/other pipelines retain their own policy."""

    def get_route_handler(self):
        original = super().get_route_handler()

        async def safe_handler(request: Request):
            try:
                response = await original(request)
            except QueryError as error:
                response = error_response(400, "INVALID_QUERY", error.fields)
            except InvalidQuery:
                response = error_response(400, "INVALID_QUERY")
            except InvalidCursor:
                response = error_response(400, "INVALID_CURSOR", ("cursor",))
            except StoreNotFound:
                response = error_response(404, "STORE_NOT_FOUND")
            except (ReadSourceUnavailable, InvalidReadData, ValidationError, ResponseValidationError):
                logger.warning("Public-read request failed: source or response validation.")
                response = error_response(503, "SERVICE_UNAVAILABLE")
            except Exception:
                logger.error("Public-read request failed: unexpected error.")
                response = error_response(500, "INTERNAL_ERROR")
            # CancelledError is a BaseException and must propagate to release resources.
            response.headers["Cache-Control"] = "no-store"
            return response

        return safe_handler


def parameters(request: Request, allowed: set[str]) -> dict[str, str]:
    result = {}
    for key, value in request.query_params.multi_items():
        if key not in allowed:
            raise QueryError()  # Do not echo attacker-controlled parameter names.
        if key in result:
            raise QueryError(key)
        result[key] = value
    return result


def page_limit(values: dict[str, str]) -> int:
    raw = values.get("limit", "20")
    if re.fullmatch(r"[0-9]+", raw) is None:
        raise QueryError("limit")
    significant = raw.lstrip("0")
    if not significant or len(significant) > 3 or int(significant) > 100:
        raise QueryError("limit")
    return int(significant)


def coordinates(values: dict[str, str]) -> tuple[float | None, float | None]:
    if "latitude" not in values and "longitude" not in values:
        return None, None
    if "latitude" not in values or "longitude" not in values:
        raise QueryError("latitude", "longitude")
    pair = []
    for key, bound in (("latitude", 90), ("longitude", 180)):
        raw = values[key]
        if re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", raw) is None:
            raise QueryError(key)
        value = float(raw)
        if not -bound <= value <= bound:
            raise QueryError(key)
        pair.append(value)
    return pair[0], pair[1]


def list_query(values: dict[str, str]) -> ReadQuery:
    q = values.get("q", "").strip()
    if len(q) > 100:
        raise QueryError("q")
    for key in ("category", "region"):
        if key in values and (not values[key] or len(values[key]) > 64):
            raise QueryError(key)
    if values.get("open_now", "false") not in {"true", "false"}:
        raise QueryError("open_now")
    sort = values.get("sort", "newest")
    if sort not in {"newest", "distance"}:
        raise QueryError("sort")
    latitude, longitude = coordinates(values)
    if sort == "distance" and latitude is None:
        raise QueryError("latitude", "longitude")
    return ReadQuery(q=q, category=values.get("category"), region=values.get("region"),
                     open_now=values.get("open_now") == "true", sort=sort,
                     latitude=latitude, longitude=longitude, limit=page_limit(values))


def cursor_value(values: dict[str, str]) -> str | None:
    cursor = values.get("cursor")
    if cursor is not None and not 1 <= len(cursor) <= MAX_CURSOR_LENGTH:
        raise InvalidCursor()
    return cursor


def store_uuid(value: str) -> UUID:
    try:
        parsed = UUID(value)
        # Accept UUID hex case but not alternative compact/braced/URN spellings.
        if str(parsed) != value.lower():
            raise ValueError()
        return parsed
    except ValueError:
        raise QueryError("store_id") from None


async def snapshot_at_request(runtime: PublicReadRuntime, operation: str, *,
                              query: ReadQuery | None = None, store_id: UUID | None = None,
                              limit: int | None = None) -> tuple[PublicReadSnapshot, datetime]:
    now = runtime.cursor_codec.clock()
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise InvalidReadData("Invalid request clock.")
    intent = PublicReadRequest(operation, now, store_id, query, limit)
    try:
        snapshot = await asyncio.wait_for(runtime.source.snapshot(intent), timeout=runtime.source_timeout)
    except TimeoutError:
        raise ReadSourceUnavailable() from None
    validate_snapshot(snapshot, store_id)
    return snapshot, now


def validate_snapshot(snapshot: PublicReadSnapshot, store_id: UUID | None = None) -> None:
    if not isinstance(snapshot, PublicReadSnapshot):
        raise InvalidReadData("Invalid source response.")
    snapshot.validate()
    if store_id is not None and any(store.id != store_id for store in snapshot.stores):
        raise InvalidReadData("Source returned stores outside the requested scope.")
    if not isinstance(snapshot.catalog.version, str) or not 1 <= len(snapshot.catalog.version) <= 64:
        raise InvalidReadData("Invalid catalog version.")
    for code, name in snapshot.category_names.items():
        Category(code=code, name=name)
    for region in snapshot.catalog.regions:
        if snapshot.catalog.enabled(region.code):
            region_ref(region.code, snapshot)


async def database_page(runtime, operation, *, query=None, store_id=None, limit=None, values=None):
    """HTTP owns validation/cursor secrets; SQL sees only validated key positions."""
    now = runtime.cursor_codec.clock()
    intent = PublicReadRequest(operation, now, store_id, query, limit)
    codec = replace(runtime.cursor_codec, clock=lambda: now)
    try:
        async with asyncio.timeout(runtime.source_timeout):
            async with runtime.source.open(intent) as reader:
                validate_snapshot(reader.metadata)
                version = reader.metadata.catalog.version
                if operation == "menus":
                    if not reader.parent_exists:
                        raise StoreNotFound()
                    cursor = cursor_value(values)
                    _, continuation = menu_cursor(store_id, version, limit, codec, cursor)
                    supplied = await reader.menus(continuation.position if continuation else None)
                    return menu_page_for_store(store_id, supplied, version, limit, codec, cursor)
                position = None
                if operation == "list":
                    if query.category is not None and query.category not in reader.metadata.category_names:
                        raise QueryError("category")
                    try:
                        reader.metadata.catalog.matches(None, query.region)
                    except InvalidQuery:
                        raise QueryError("region") from None
                    cursor = cursor_value(values)
                    continuation = codec.decode(cursor, query.scope(version)) if cursor is not None else None
                    if continuation:
                        _validate_key(continuation.position, query.sort)
                        position = continuation.position
                snapshot = await reader.snapshot(position)
                validate_snapshot(snapshot, store_id)
                if snapshot.catalog.version != version:
                    raise InvalidReadData("Inconsistent source catalog.")
                return snapshot, now
    except TimeoutError:
        raise ReadSourceUnavailable() from None


def create_public_read_router(
    runtime: PublicReadRuntime | Callable[[], PublicReadRuntime],
) -> APIRouter:
    """Register only after explicit injection; this does not finalize PR #20."""
    router = APIRouter(route_class=PublicReadRoute, tags=["public-read-candidate"])
    errors = {code: {"model": ErrorResponse} for code in (400, 404, 500, 503)}

    def current_runtime() -> PublicReadRuntime:
        current = runtime() if callable(runtime) else runtime
        if not isinstance(current, PublicReadRuntime):
            raise ReadSourceUnavailable()
        return current

    @router.get("/stores", response_model=Page[StoreSummary], responses=errors,
                openapi_extra=query_documentation(*QUERY_SCHEMAS))
    async def stores(request: Request):
        runtime = current_runtime()
        values = parameters(request, {"q", "category", "region", "open_now", "sort",
                                      "latitude", "longitude", "limit", "cursor"})
        query = list_query(values)
        cursor = cursor_value(values)
        if isinstance(runtime.source, PublicReadPageSource):
            snapshot, now = await database_page(runtime, "list", query=query, values=values)
        else:
            snapshot, now = await snapshot_at_request(runtime, "list", query=query)
        if query.category is not None and query.category not in snapshot.category_names:
            raise QueryError("category")
        try:
            snapshot.catalog.matches(None, query.region)
        except InvalidQuery:
            raise QueryError("region") from None
        codec = replace(runtime.cursor_codec, clock=lambda: now)
        page = list_stores(snapshot.stores, query, snapshot.catalog,
                           frozenset(snapshot.category_names), now, codec, cursor)
        return Page[StoreSummary](items=tuple(summary_dto(item, snapshot, runtime.thumbnail_origin) for item in page.items),
                                  next_cursor=page.next_cursor)

    @router.get("/stores/{store_id}", response_model=DetailResponse, responses=errors,
                openapi_extra=query_documentation("latitude", "longitude", store_path=True))
    async def store_detail(request: Request):
        runtime = current_runtime()
        values = parameters(request, {"latitude", "longitude"})
        origin = coordinates(values)
        identity = store_uuid(request.path_params["store_id"])
        if isinstance(runtime.source, PublicReadPageSource):
            snapshot, now = await database_page(runtime, "detail", store_id=identity)
        else:
            snapshot, now = await snapshot_at_request(runtime, "detail", store_id=identity)
        store = public_store(snapshot, identity)
        state = read_state(store, now)
        item = ReadItem(store, state, distance_m(origin if origin[0] is not None else None, state.location))
        return DetailResponse(item=detail_dto(item, snapshot, runtime.thumbnail_origin))

    @router.get("/stores/{store_id}/menus", response_model=Page[PublicMenu], responses=errors,
                openapi_extra=query_documentation("limit", "cursor", store_path=True))
    async def menus(request: Request):
        runtime = current_runtime()
        values = parameters(request, {"limit", "cursor"})
        limit = page_limit(values)
        identity = store_uuid(request.path_params["store_id"])
        if isinstance(runtime.source, PublicReadPageSource):
            selected, next_cursor = await database_page(runtime, "menus", store_id=identity, limit=limit, values=values)
            return Page[PublicMenu](items=tuple(menu_dto(menu, identity) for menu in selected), next_cursor=next_cursor)
        snapshot, now = await snapshot_at_request(runtime, "menus", store_id=identity, limit=limit)
        store = public_store(snapshot, identity)  # Before even validating a malformed cursor.
        selected, next_cursor = menu_page(store, snapshot.catalog.version, limit,
            replace(runtime.cursor_codec, clock=lambda: now), cursor_value(values))
        return Page[PublicMenu](items=tuple(menu_dto(menu, store.id) for menu in selected),
                                next_cursor=next_cursor)

    from app.api.catalog import create_catalog_router
    router.include_router(create_catalog_router(runtime))
    return router
