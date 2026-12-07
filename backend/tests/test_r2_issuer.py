"""Read-only issuer consumer regressions using synthetic credentials and HTTP."""

import asyncio
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import inspect
import json
import logging
from pathlib import Path
import ssl
import tempfile
import threading
import traceback
import unittest
from unittest.mock import patch

import httpx

from app.core.r2_issuer import ISSUER_PATH, R2IssuerSettings
from app.services.r2_issuer import R2IssuerClient, R2IssuerError

TOKEN = "SYNTHETIC_SERVICE_TOKEN"
SECRET = "SYNTHETIC_TEMP_SECRET"
SESSION = "SYNTHETIC_SESSION_TOKEN"
STORE = "00000000-0000-4000-8000-000000000001"
ASSET = "00000000-0000-4000-8000-000000000002"
KEY = f"stores/{STORE}/thumbnails/{ASSET}.jpg"
NOW = datetime(2026, 12, 7, tzinfo=timezone.utc)
SETTINGS = R2IssuerSettings("https://issuer.example.invalid" + ISSUER_PATH,
                          Path(tempfile.gettempdir()).resolve() / "synthetic-ca.crt", TOKEN)
RESPONSE = {"object_key": KEY, "access_key_id": "SYNTHETIC_ACCESS_KEY", "secret_access_key": SECRET,
            "session_token": SESSION, "expires_at": (NOW + timedelta(seconds=120)).isoformat()}


class Transport(httpx.MockTransport):
    closed = False
    fail_close = False

    async def aclose(self):
        self.closed = True
        if self.fail_close:
            raise RuntimeError(SECRET)
        await super().aclose()


class Stream(httpx.AsyncByteStream):
    def __init__(self, chunks=(), *, pause=False, delay=0):
        self.chunks, self.pause, self.delay = chunks, pause, delay
        self.started, self.closed = asyncio.Event(), False

    async def __aiter__(self):
        self.started.set()
        if self.pause:
            await asyncio.Event().wait()
        for chunk in self.chunks:
            if self.delay:
                await asyncio.sleep(self.delay)
            yield chunk

    async def aclose(self):
        self.closed = True


class R2IssuerClientTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.requests = []
        self.reply = lambda request: httpx.Response(200, json=RESPONSE, headers={"cache-control": "no-store"})
        async def handler(request):
            self.requests.append(request)
            result = self.reply(request)
            return await result if inspect.isawaitable(result) else result
        self.transport = Transport(handler)
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.tls = patch("app.services.r2_issuer._tls_context", return_value=self.context)
        self.tls.start()
        self.addCleanup(self.tls.stop)
        self.client = await R2IssuerClient(SETTINGS, transport=self.transport, clock=lambda: NOW).__aenter__()

    async def asyncTearDown(self):
        await self.client.__aexit__()

    async def failure(self, kind, **kwargs):
        with self.assertRaises(R2IssuerError) as caught:
            await self.client.issue_read(STORE, ASSET, **kwargs)
        self.assertEqual(caught.exception.kind, kind)
        rendered = "".join(traceback.format_exception(caught.exception))
        for secret in (TOKEN, SECRET, SESSION, KEY):
            self.assertNotIn(secret, rendered)
        return caught.exception

    async def test_exact_read_only_payload_authentication_and_private_result(self):
        result = await self.client.issue_read(STORE, ASSET)
        self.assertEqual(result.object_key, KEY)
        self.assertEqual(result.secret_access_key, SECRET)
        self.assertEqual(result.expires_at, NOW + timedelta(seconds=120))
        for secret in (SECRET, SESSION, KEY, "SYNTHETIC_ACCESS_KEY"):
            self.assertNotIn(secret, repr(result))
        self.assertEqual(len(self.requests), 1)
        request = self.requests[0]
        self.assertEqual(request.method, "POST")
        self.assertEqual(str(request.url), SETTINGS.endpoint)
        self.assertEqual(request.headers["authorization"], "Bearer " + TOKEN)
        self.assertEqual(json.loads(request.content), {
            "store_id": STORE, "asset_id": ASSET, "content_type": "image/jpeg", "purpose": "relay_read"})

    async def test_invalid_identifiers_and_budgets_never_send(self):
        for value in (None, "", "../secret", STORE.replace("-", ""), STORE.upper().replace("00000001", "0000000A")):
            with self.assertRaises(R2IssuerError):
                await self.client.issue_read(value, ASSET)
        for value in (True, 0, -1, float("nan"), float("inf"), 10**400):
            await self.failure("invalid_request", remaining_seconds=value)
        self.assertEqual(self.requests, [])

    async def test_key_mismatch_missing_fields_bad_opaque_values_are_rejected(self):
        variants = [None, [], {}, {**RESPONSE, "object_key": KEY.replace(ASSET, STORE)}]
        for name in RESPONSE:
            variants.append({key: value for key, value in RESPONSE.items() if key != name})
        for name in ("access_key_id", "secret_access_key", "session_token"):
            for value in (None, "", " ", "x\ny", {}, "x" * 16385):
                variants.append({**RESPONSE, name: value})
        for body in variants:
            self.reply = lambda request: httpx.Response(200, json=body)
            await self.failure("invalid_response")

    async def test_expiry_exact_refresh_and_ttl_boundaries_and_utc_requirement(self):
        for remaining, allowed in ((-1, False), (0, False), (30, False), (31, True), (120, True), (121, False)):
            self.reply = lambda request: httpx.Response(200, json={**RESPONSE,
                "expires_at": (NOW + timedelta(seconds=remaining)).isoformat()})
            if allowed:
                await self.client.issue_read(STORE, ASSET)
            else:
                await self.failure("invalid_response")
        for value in (None, "", "2026-12-07T00:02:00", "2026-12-07T09:02:00+09:00", "2026-02-30T00:00:00Z"):
            self.reply = lambda request: httpx.Response(200, json={**RESPONSE, "expires_at": value})
            await self.failure("invalid_response")
        self.reply = lambda request: httpx.Response(200, json={**RESPONSE, "expires_at": "2026-12-07T00:02:00Z"})
        await self.client.issue_read(STORE, ASSET)

    async def test_clock_is_checked_after_body_not_at_request_start(self):
        self.client._clock = lambda: NOW + timedelta(seconds=91)
        await self.failure("invalid_response")

    async def test_response_extra_fields_are_not_retained(self):
        self.reply = lambda request: httpx.Response(200, json={**RESPONSE, "endpoint": SECRET, "bucket": SECRET})
        result = await self.client.issue_read(STORE, ASSET)
        self.assertEqual(set(vars(result)), set(RESPONSE))
        self.assertFalse(hasattr(result, "endpoint"))

    async def test_http_failures_never_parse_bodies_follow_redirects_or_retry(self):
        for status, kind in ((400, "invalid_request"), (401, "authentication_failed"), (403, "scope_forbidden"),
                             (429, "http_error"), (500, "unavailable"), (502, "unavailable"),
                             (503, "unavailable"), (504, "unavailable"), (302, "http_error")):
            self.reply = lambda request: httpx.Response(status, text=SECRET, headers={"location": "https://other.invalid"})
            before = len(self.requests)
            error = await self.failure(kind)
            self.assertEqual(error.http_status, status)
            self.assertEqual(len(self.requests), before + 1)

    async def test_invalid_json_duplicate_properties_and_media_are_rejected(self):
        for body, headers in ((b"not JSON", {"content-type": "application/json"}),
                              (b"\xff", {"content-type": "application/json"}),
                              (b'{"x":1,"x":2}', {"content-type": "application/json"}),
                              (b'{"x":NaN}', {"content-type": "application/json"}),
                              (b"{}", {"content-type": "text/html"}),
                              (b"{}", {"content-type": "application/json", "content-encoding": "gzip"})):
            stream = Stream([body])
            self.reply = lambda request: httpx.Response(200, stream=stream, headers=headers)
            await self.failure("invalid_response")
            self.assertTrue(stream.closed)

    async def test_actual_byte_cap_ignores_content_length_and_closes_stream(self):
        body = json.dumps(RESPONSE).encode()
        self.client.settings = replace(SETTINGS, max_response_bytes=len(body))
        self.reply = lambda request: httpx.Response(200, content=body, headers={"content-type": "application/json", "content-length": "1"})
        await self.client.issue_read(STORE, ASSET)
        stream = Stream([body, b" "])
        self.reply = lambda request: httpx.Response(200, stream=stream, headers={"content-type": "application/json", "content-length": "1"})
        await self.failure("invalid_response")
        self.assertTrue(stream.closed)

    async def test_total_and_remaining_budget_include_headers_and_stream(self):
        async def delayed_headers(request):
            await asyncio.Event().wait()
        self.reply = delayed_headers
        await self.failure("timeout", remaining_seconds=0.02)
        stream = Stream([b"{", b"}", b" "], delay=0.015)
        self.reply = lambda request: httpx.Response(200, stream=stream, headers={"content-type": "application/json"})
        await self.failure("timeout", remaining_seconds=0.02)
        self.assertTrue(stream.closed)
        self.assertEqual(len(self.requests), 2)

    async def test_cancel_closes_stream_and_client_is_reusable(self):
        stream = Stream(pause=True)
        self.reply = lambda request: httpx.Response(200, stream=stream, headers={"content-type": "application/json"})
        task = asyncio.create_task(self.client.issue_read(STORE, ASSET))
        await asyncio.wait_for(stream.started.wait(), 1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertTrue(stream.closed)
        self.reply = lambda request: httpx.Response(200, json=RESPONSE)
        await self.client.issue_read(STORE, ASSET)

    async def test_transport_errors_are_redacted_and_single_attempt(self):
        for exception, kind in ((httpx.ConnectError(SECRET), "connection_error"),
                                (httpx.ReadTimeout(SECRET), "timeout"), (RuntimeError(SECRET), "client_error")):
            def reply(request):
                raise exception
            self.reply = reply
            await self.failure(kind)
        self.assertEqual(len(self.requests), 3)

    async def test_concurrent_results_cookies_and_http_logs_do_not_leak_credentials(self):
        async def reply(request):
            await asyncio.sleep(0)
            asset = json.loads(request.content)["asset_id"]
            return httpx.Response(200, json={**RESPONSE, "object_key": f"stores/{STORE}/thumbnails/{asset}.jpg"},
                                  headers={"set-cookie": "secret=" + SECRET + "; Path=/"})
        self.reply = reply
        with self.assertLogs("httpx", logging.INFO) as logs:
            results = await asyncio.gather(self.client.issue_read(STORE, ASSET), self.client.issue_read(STORE, STORE))
            await self.client.issue_read(STORE, ASSET)
        self.assertNotEqual(results[0].object_key, results[1].object_key)
        self.assertTrue(all("cookie" not in request.headers for request in self.requests))
        for secret in (TOKEN, SECRET, SESSION, KEY):
            self.assertNotIn(secret, str(logs.output))

    async def test_lifecycle_failure_and_original_exception_preservation(self):
        candidate = R2IssuerClient(SETTINGS, transport=Transport(lambda r: httpx.Response(200, json=RESPONSE)))
        with self.assertRaises(R2IssuerError):
            await candidate.issue_read(STORE, ASSET)
        for original in (TimeoutError(), asyncio.CancelledError(), R2IssuerError("scope_forbidden")):
            transport = Transport(lambda r: httpx.Response(200, json=RESPONSE))
            transport.fail_close = True
            with self.assertRaises(type(original)) as caught:
                async with R2IssuerClient(SETTINGS, transport=transport):
                    raise original
            self.assertIs(caught.exception, original)
            self.assertTrue(transport.closed)

    async def test_tls_context_is_required_and_passed_with_no_proxy_retry_or_redirect(self):
        transport = Transport(lambda r: httpx.Response(200, json=RESPONSE))
        constructor = httpx.AsyncClient
        with (patch("httpx.AsyncHTTPTransport", return_value=transport) as factory,
              patch("httpx.AsyncClient", wraps=constructor) as clients):
            async with R2IssuerClient(SETTINGS, clock=lambda: NOW) as candidate:
                await candidate.issue_read(STORE, ASSET)
        self.assertIs(factory.call_args.kwargs["verify"], self.context)
        self.assertIs(clients.call_args.kwargs["verify"], self.context)
        self.assertFalse(factory.call_args.kwargs["trust_env"])
        self.assertEqual(factory.call_args.kwargs["retries"], 0)
        self.assertFalse(clients.call_args.kwargs["follow_redirects"])
        self.context.check_hostname = False
        with self.assertRaises(R2IssuerError) as caught:
            await R2IssuerClient(SETTINGS).__aenter__()
        self.assertEqual(caught.exception.kind, "client_error")

    async def test_missing_ca_and_client_initialization_errors_are_redacted(self):
        for target in ("app.services.r2_issuer._tls_context", "httpx.AsyncClient"):
            transport = Transport(lambda r: httpx.Response(200, json=RESPONSE))
            with patch(target, side_effect=RuntimeError(SECRET)):
                with self.assertRaises(R2IssuerError) as caught:
                    await R2IssuerClient(SETTINGS, transport=transport).__aenter__()
            self.assertEqual(caught.exception.kind, "client_error")
            self.assertNotIn(SECRET, "".join(traceback.format_exception(caught.exception)))
            self.assertTrue(transport.closed)

    async def test_startup_cancellation_closes_supplied_transport_and_propagates(self):
        transport = Transport(lambda r: httpx.Response(200, json=RESPONSE))
        with patch("asyncio.to_thread", side_effect=asyncio.CancelledError()):
            with self.assertRaises(asyncio.CancelledError):
                await R2IssuerClient(SETTINGS, transport=transport).__aenter__()
        self.assertTrue(transport.closed)


class R2IssuerLocalTLSTests(unittest.IsolatedAsyncioTestCase):
    """Loopback-only HTTPS with generated test CA/keys; never the shared VM."""

    @classmethod
    def setUpClass(cls):
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import NameOID
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        cls.directory = tempfile.TemporaryDirectory(prefix="quokka-r2-test-tls-")
        cls.addClassCleanup(cls.directory.cleanup)
        directory = Path(cls.directory.name)
        now = datetime.now(timezone.utc)

        def certificate(subject, issuer, public_key, signer, ca=False):
            builder = (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer)
                .public_key(public_key).serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=1))
                .add_extension(x509.BasicConstraints(ca=ca, path_length=0 if ca else None), critical=True))
            if not ca:
                builder = builder.add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
            return builder.sign(signer, hashes.SHA256())

        ca_key = ec.generate_private_key(ec.SECP256R1())
        ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Synthetic issuer test CA")])
        ca = certificate(ca_name, ca_name, ca_key.public_key(), ca_key, ca=True)
        server_key = ec.generate_private_key(ec.SECP256R1())
        server_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
        cert = certificate(server_name, ca_name, server_key.public_key(), ca_key)
        other_key = ec.generate_private_key(ec.SECP256R1())
        other_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Untrusted synthetic CA")])
        other = certificate(other_name, other_name, other_key.public_key(), other_key, ca=True)
        cls.ca_path, cls.other_ca_path = directory / "ca.crt", directory / "other-ca.crt"
        cls.ca_path.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
        cls.other_ca_path.write_bytes(other.public_bytes(serialization.Encoding.PEM))
        cert_path, key_path = directory / "server.crt", directory / "synthetic-test.key"
        cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        key_path.write_bytes(server_key.private_bytes(serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers.get("content-length", "0")))
                valid = self.path == ISSUER_PATH and self.headers.get("authorization") == "Bearer " + TOKEN
                data = json.dumps(RESPONSE if valid else {"error": "synthetic"}).encode()
                self.send_response(200 if valid else 401)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.addClassCleanup(cls.server.server_close)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert_path, key_path)
        cls.server.socket = context.wrap_socket(cls.server.socket, server_side=True)
        cls.thread = threading.Thread(target=lambda: cls.server.serve_forever(poll_interval=0.01), daemon=True)
        cls.thread.start()
        cls.addClassCleanup(cls.thread.join, 2)
        cls.addClassCleanup(cls.server.shutdown)

    def settings(self, hostname="localhost", ca=None):
        return R2IssuerSettings(f"https://{hostname}:{self.server.server_port}" + ISSUER_PATH,
                                self.ca_path if ca is None else ca, TOKEN)

    async def test_trusted_mounted_ca_and_matching_hostname_succeed(self):
        async with R2IssuerClient(self.settings(), clock=lambda: NOW) as client:
            result = await client.issue_read(STORE, ASSET)
        self.assertEqual(result.object_key, KEY)
        self.assertEqual(result.secret_access_key, SECRET)

    async def test_untrusted_ca_and_hostname_mismatch_are_rejected(self):
        for settings in (self.settings(ca=self.other_ca_path), self.settings(hostname="127.0.0.1")):
            async with R2IssuerClient(settings, clock=lambda: NOW) as client:
                with self.assertRaises(R2IssuerError) as caught:
                    await client.issue_read(STORE, ASSET)
            self.assertEqual(caught.exception.kind, "connection_error")
            for secret in (TOKEN, SECRET, SESSION):
                self.assertNotIn(secret, "".join(traceback.format_exception(caught.exception)))
