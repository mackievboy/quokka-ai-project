"""Safe HTTP access events and Uvicorn event formatting, without raw request data."""

import json
import logging
import re
import time
from datetime import datetime, timezone
from uuid import uuid4

from starlette.types import ASGIApp, Receive, Scope, Send

access_logger = logging.getLogger("quokka.access")
STORE_PATH = re.compile(r"/stores/[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}(/menus)?")


def path_label(path: str) -> str:
    # Logging arbitrary paths can expose values even when a query is removed.
    if path in {"/health", "/stores"}:
        return path
    if STORE_PATH.fullmatch(path):
        return "/stores/{store_id}/menus" if path.endswith("/menus") else "/stores/{store_id}"
    return "/unmatched"


class HTTPAccessFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps({"request_id": record.request_id, "path": record.path,
                           "status": record.status, "request_time": record.request_time},
                          ensure_ascii=True, allow_nan=False, separators=(",", ":"))


class ServerEventFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        # Server exception messages/tracebacks can contain the raw URL or payload.
        # Keep a stable category, never format record.msg/args/exc_info/stack_info.
        event = "server_exception" if record.exc_info else "server_event"
        return json.dumps({"event": event, "level": logging.getLevelName(record.levelno),
                           "time": datetime.fromtimestamp(record.created, timezone.utc).isoformat()},
                          ensure_ascii=True, separators=(",", ":"))


class HTTPAccessMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request_id = uuid4().hex
        path = path_label(scope.get("path", ""))
        started = time.perf_counter()
        status = None

        async def send_response(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_response)
        finally:
            access_logger.info("http_access", extra={"request_id": request_id, "path": path,
                "status": status, "request_time": round(max(0.0, time.perf_counter() - started), 6)})
