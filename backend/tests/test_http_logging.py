"""Real Uvicorn h11 protocol with memory transport, no listening socket or DB."""

import asyncio
import io
import json
import logging
import logging.config
import unittest
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from uvicorn.protocols.http.h11_impl import H11Protocol
from uvicorn.server import ServerState

from app.core.http_logging import HTTPAccessMiddleware, ServerEventFormatter, path_label

LOG_CONFIG = Path(__file__).resolve().parents[1] / "uvicorn-log-config.json"
MARKERS = ("synthetic-search-private", "12.345678", "synthetic-cursor-private", "synthetic-referer-private")


class LoggingSetup:
    def configure(self):
        self.saved = {}
        for name in ("uvicorn", "uvicorn.error", "uvicorn.access", "quokka.access"):
            logger = logging.getLogger(name)
            self.saved[name] = (logger.handlers[:], logger.level, logger.propagate, logger.disabled)
        self.errors, self.access = io.StringIO(), io.StringIO()
        config = json.loads(LOG_CONFIG.read_text(encoding="utf-8"))
        config["handlers"]["server"]["stream"] = self.errors
        config["handlers"]["access"]["stream"] = self.access
        logging.config.dictConfig(config)

    def restore(self):
        for name, (handlers, level, propagate, disabled) in self.saved.items():
            logger = logging.getLogger(name)
            for handler in logger.handlers:
                if handler not in handlers:
                    handler.close()
            logger.handlers, logger.propagate, logger.disabled = handlers, propagate, disabled
            logger.setLevel(level)

    def assert_private_values_absent(self):
        output = self.errors.getvalue() + self.access.getvalue()
        for marker in MARKERS:
            self.assertNotIn(marker, output)
        self.assertNotIn("Traceback", output)


class HTTPLoggingTests(LoggingSetup, unittest.TestCase):
    def setUp(self):
        self.configure()
        self.addCleanup(self.restore)

    def test_application_access_logs_are_json_allowlist_for_success_and_errors(self):
        app = FastAPI()
        app.add_middleware(HTTPAccessMiddleware)

        @app.get("/stores")
        async def stores(request: Request):
            from fastapi.responses import JSONResponse
            return JSONResponse({}, status_code=400 if request.query_params.get("fail") else 200)

        with TestClient(app) as client:
            for path, extra in (("/stores", {}), ("/stores", {"fail": "1"}), ("/synthetic-search-private", {})):
                client.get(path, params={"q": MARKERS[0], "latitude": MARKERS[1], "cursor": MARKERS[2], **extra},
                           headers={"Referer": "https://example.invalid/" + MARKERS[3]})
            client.post("/stores", params={"cursor": MARKERS[2]})
        rows = [json.loads(line) for line in self.access.getvalue().splitlines()]
        self.assertEqual([row["status"] for row in rows], [200, 400, 404, 405])
        for row in rows:
            self.assertEqual(set(row), {"request_id", "path", "status", "request_time"})
            self.assertRegex(row["request_id"], r"^[0-9a-f]{32}$")
            self.assertGreaterEqual(row["request_time"], 0)
        self.assertEqual(len({row["request_id"] for row in rows}), 4)
        self.assertEqual(rows[2]["path"], "/unmatched")
        self.assert_private_values_absent()

    def test_paths_use_fixed_labels_and_never_log_encoded_or_unknown_values(self):
        self.assertEqual(path_label("/health"), "/health")
        self.assertEqual(path_label("/stores/00000000-0000-0000-0000-000000000001/menus"),
                         "/stores/{store_id}/menus")
        for value in ("/" + MARKERS[0], "/stores/%3Fcursor%3D" + MARKERS[2], "/stores?cursor=" + MARKERS[2]):
            self.assertEqual(path_label(value), "/unmatched")

    def test_uvicorn_exception_formatter_never_formats_message_args_or_traceback(self):
        try:
            raise RuntimeError("query=" + "&".join(MARKERS))
        except RuntimeError:
            logging.getLogger("uvicorn.error").exception("raw %s", MARKERS, stack_info=True)
        event = json.loads(self.errors.getvalue())
        self.assertEqual(event["event"], "server_exception")
        self.assertEqual(event["level"], "ERROR")
        self.assert_private_values_absent()

    def test_builtin_uvicorn_access_logger_is_silent_even_if_called(self):
        logging.getLogger("uvicorn.access").info('%s - "%s"', "synthetic-client", "&".join(MARKERS))
        self.assertEqual(self.access.getvalue(), "")
        self.assertEqual(self.errors.getvalue(), "")

    def test_docker_launcher_selects_safe_config_and_disables_raw_access(self):
        dockerfile = (LOG_CONFIG.parent / "Dockerfile").read_text(encoding="utf-8")
        command = json.loads(next(line[4:] for line in dockerfile.splitlines() if line.startswith("CMD ")))
        self.assertIn("--no-access-log", command)
        self.assertEqual(command[command.index("--log-config") + 1], "/app/uvicorn-log-config.json")
        self.assertIn("COPY uvicorn-log-config.json", dockerfile)


class MemoryTransport(asyncio.Transport):
    def __init__(self):
        self.output = bytearray()
        self.closed = False

    def get_extra_info(self, name, default=None):
        return default

    def write(self, data):
        self.output.extend(data)

    def is_closing(self):
        return self.closed

    def close(self):
        self.closed = True

    def pause_reading(self):
        pass

    def resume_reading(self):
        pass


class UvicornProtocolLoggingTests(LoggingSetup, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.configure()
        self.addCleanup(self.restore)

    async def request(self, app, raw):
        config = uvicorn.Config(app, lifespan="off", log_config=None, access_log=False, loop="asyncio", http="h11")
        state = ServerState()
        protocol = H11Protocol(config=config, server_state=state, app_state={}, _loop=asyncio.get_running_loop())
        transport = MemoryTransport()
        protocol.connection_made(transport)
        try:
            protocol.data_received(raw)
            while state.tasks:
                await asyncio.gather(*tuple(state.tasks))
        finally:
            protocol.connection_lost(None)
        return bytes(transport.output)

    async def test_real_uvicorn_request_and_exception_paths_do_not_log_raw_query(self):
        async def application(scope, receive, send):
            if scope["path"] == "/stores":
                await send({"type": "http.response.start", "status": 200, "headers": []})
                await send({"type": "http.response.body", "body": b"ok"})
            else:
                raise RuntimeError(scope["query_string"].decode())

        app = HTTPAccessMiddleware(application)
        query = f"q={MARKERS[0]}&latitude={MARKERS[1]}&cursor={MARKERS[2]}"
        for path, status in (("/stores", b"200"), ("/synthetic-search-private", b"500")):
            raw = (f"GET {path}?{query} HTTP/1.1\r\nHost: example.invalid\r\n"
                   f"Referer: https://example.invalid/{MARKERS[3]}\r\nConnection: close\r\n\r\n").encode()
            output = await self.request(app, raw)
            self.assertIn(b"HTTP/1.1 " + status, output)
        self.assert_private_values_absent()
        errors = [json.loads(line) for line in self.errors.getvalue().splitlines()]
        self.assertTrue(any(row["event"] == "server_exception" for row in errors))
        rows = [json.loads(line) for line in self.access.getvalue().splitlines()]
        self.assertEqual(rows[0]["status"], 200)
        self.assertIsNone(rows[1]["status"])  # No response was started before the app raised.

    async def test_uvicorn_invalid_http_error_path_is_also_sanitized(self):
        async def app(scope, receive, send):
            raise AssertionError("Invalid HTTP must not reach the app.")

        raw = ("GET /?q=" + MARKERS[0] + " HTTP/1.1\r\n" + MARKERS[2] + "\r\n\r\n").encode()
        output = await self.request(app, raw)
        self.assertIn(b"400 Bad Request", output)
        self.assert_private_values_absent()
