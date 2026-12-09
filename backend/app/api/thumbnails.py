"""Explicit public JPEG relay. No range/conditional shortcut bypasses authorization."""
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from uuid import UUID
from app.services.thumbnails import ImageNotFound, ThumbnailRuntime

def error(status, code):
    return JSONResponse(status_code=status, headers={"Cache-Control": "no-store"},
        content={"error": {"code": code, "message": "Image not found." if status == 404
                          else "Image is temporarily unavailable." if status == 503 else "Invalid image request.",
                          "fields": []}})

class NoStoreImages:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def no_store(message):
            if message["type"] == "http.response.start" and "/thumbnails/" in scope.get("path", ""):
                message["headers"] = [(k,v) for k,v in message.get("headers", [])
                                      if k.lower() != b"cache-control"] + [(b"cache-control", b"no-store")]
            await send(message)
        await self.app(scope, receive, no_store)

def create_thumbnail_router(runtime):
    router = APIRouter()
    @router.get("/stores/{store_id}/thumbnails/{asset_id}", response_class=Response,
                responses={200: {"content": {"image/jpeg": {}}}, 400: {}, 404: {}, 503: {}})
    async def thumbnail(request: Request):
        try:
            if request.query_params:
                return error(400, "INVALID_QUERY")
            store_id, asset_id = (UUID(request.path_params[k]) for k in ("store_id", "asset_id"))
        except (ValueError, TypeError):
            return error(400, "INVALID_QUERY")
        try:
            current = runtime() if callable(runtime) else runtime
            if not isinstance(current, ThumbnailRuntime):
                raise RuntimeError()
            body = await current.get(store_id, asset_id)
            return Response(body, media_type="image/jpeg",
                            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
        except ImageNotFound:
            return error(404, "IMAGE_NOT_FOUND")
        except Exception:
            return error(503, "SERVICE_UNAVAILABLE")
    return router
