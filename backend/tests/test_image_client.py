"""Image trial HTTP boundary: fixture only; never reaches a real service."""

import asyncio
from dataclasses import replace
import hashlib
import json
import logging
from pathlib import Path
import runpy
import ssl
from tempfile import TemporaryDirectory
import unittest

import httpx

from app.services.image_client import ImageClient, ImageClientError, ImageClientSettings

SOURCE = "1" * 64
BODY = b"synthetic-verified-jpeg"
HASH = hashlib.sha256(BODY).hexdigest()
PAYLOAD = dict(job={"product": "fixture"}, photo_base64="Zml4dHVyZQ==", photo_sha256=SOURCE)


def settings():
    return ImageClientSettings("https://image.invalid", "demo", "synthetic-service-bearer", 1, 0.2, 4096, 8192, 1024)


def record(job="trial-1"):
    return dict(job_id=job, source_sha256=SOURCE, revision=1, published=False, status="rendered",
        channels={name: dict(status="rendered", attempt=1, files=[filename]) for name, filename in
                  (("sns", "final.png"), ("landing", "landing.png"), ("thumbnail", "app-512.jpg"))},
        artifacts={filename: dict(size=len(BODY), byte_length=len(BODY), sha256=HASH,
                                  media_type="image/jpeg", width=512, height=512)
                   for filename in ("final.png", "landing.png", "app-512.jpg")})


class ImageClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_submit_status_and_artifact_use_fixed_scope_and_verified_identity(self):
        calls = []

        def reply(request):
            calls.append(request)
            if "/assets/" in request.url.path:
                return httpx.Response(200, content=BODY, headers={"ETag": '"' + HASH + '"', "Content-Type": "image/jpeg"})
            return httpx.Response(202 if request.method == "POST" else 200, json=record(), headers={"Set-Cookie": "private=value"})

        async with ImageClient(settings(), transport=httpx.MockTransport(reply)) as client:
            with TemporaryDirectory() as folder:
                await client.submit("trial-1", PAYLOAD)
                receipt = await client.artifact("trial-1", "thumbnail", "app-512.jpg", Path(folder) / "out.jpg",
                    source_sha256=SOURCE, revision=1, attempt=1)
                self.assertEqual((Path(folder) / "out.jpg").read_bytes(), BODY)
                self.assertEqual(receipt["sha256"], HASH)
                self.assertEqual(len(list(Path(folder).iterdir())), 1)
        self.assertTrue(all(r.url.host == "image.invalid" and r.url.path.startswith(
            "/stores/demo/internal/research/image-operations/v1/jobs/trial-1") for r in calls))
        self.assertTrue(all(r.headers["Authorization"] == "Bearer synthetic-service-bearer" for r in calls))
        self.assertTrue(all("cookie" not in r.headers for r in calls))
        self.assertEqual(json.loads(calls[0].content), PAYLOAD)

    async def test_post_transport_or_invalid_success_is_unknown_and_never_retried(self):
        for kind in ("transport", "json", "identity", "limit", "503"):
            calls = []

            def reply(request):
                calls.append(request)
                if kind == "transport":
                    raise httpx.ReadError("synthetic-secret-origin-token")
                if kind == "json":
                    return httpx.Response(202, content=b"not-json", headers={"Content-Type": "application/json"})
                value = record("wrong" if kind == "identity" else "trial-1")
                return httpx.Response(503 if kind == "503" else 202, json=value)

            configuration = replace(settings(), max_json_bytes=1) if kind == "limit" else settings()
            async with ImageClient(configuration, transport=httpx.MockTransport(reply)) as client:
                with self.assertRaises(ImageClientError) as caught:
                    await client.submit("trial-1", PAYLOAD)
                self.assertTrue(caught.exception.outcome_unknown)
                self.assertNotIn("synthetic-secret", str(caught.exception))
                self.assertEqual(len(calls), 1)

    async def test_redirect_and_auth_error_are_not_followed_or_retried(self):
        for status in (302, 401, 409):
            calls = []
            def reply(request):
                calls.append(request)
                return httpx.Response(status, headers={"Location": "https://other.invalid/private"})
            async with ImageClient(settings(), transport=httpx.MockTransport(reply)) as client:
                with self.assertRaises(ImageClientError) as caught:
                    await client.submit("trial-1", PAYLOAD)
                self.assertFalse(caught.exception.outcome_unknown)
                self.assertEqual(len(calls), 1)

    async def test_input_limits_and_scope_fail_before_transport(self):
        def forbidden(request):
            self.fail("Invalid input must not reach transport")
        async with ImageClient(replace(settings(), max_request_bytes=200), transport=httpx.MockTransport(forbidden)) as client:
            for job, payload in (("../escape", PAYLOAD), ("trial-1", {**PAYLOAD, "authorization": "secret"}),
                                 ("trial-1", {**PAYLOAD, "photo_base64": "x" * 201}),
                                 ("trial-1", {**PAYLOAD, "photo_sha256": "invalid"})):
                with self.assertRaises(ImageClientError):
                    await client.submit(job, payload)

    async def test_status_rejects_source_revision_publication_and_duplicate_json(self):
        for change in (dict(source_sha256="2" * 64), dict(revision=True), dict(revision=2),
                       dict(published=True), dict(channels=[]), dict(channels={"sns": "rendered"})):
            async with ImageClient(settings(), transport=httpx.MockTransport(lambda r: httpx.Response(200, json={**record(), **change}))) as client:
                with self.assertRaises(ImageClientError):
                    await client.status("trial-1", source_sha256=SOURCE)
        duplicate = json.dumps(record())[:-1] + ',"revision":1}'
        async with ImageClient(settings(), transport=httpx.MockTransport(lambda r: httpx.Response(
                200, content=duplicate, headers={"Content-Type": "application/json"}))) as client:
            with self.assertRaises(ImageClientError):
                await client.status("trial-1", source_sha256=SOURCE)

    async def test_bad_headers_bytes_and_changed_attempt_never_publish_and_clean_temp(self):
        for mode in ("headers", "hash", "length", "attempt", "metadata_limit", "changed"):
            requests = []
            def reply(request):
                requests.append(request)
                value = record()
                if mode == "attempt" or (mode == "changed" and len(requests) == 3):
                    value["channels"]["sns"]["attempt"] = 2
                if mode == "metadata_limit":
                    value["artifacts"]["app-512.jpg"]["size"] = 1025
                if "/assets/" not in request.url.path:
                    return httpx.Response(200, json=value)
                content = BODY[:-1] + b"!" if mode == "hash" else BODY + b"!" if mode == "length" else BODY
                return httpx.Response(200, content=content, headers={"ETag": '"' + HASH + '"',
                    "Content-Length": str(len(BODY)), "Content-Type": "text/html" if mode == "headers" else "image/jpeg"})
            with TemporaryDirectory() as folder:
                async with ImageClient(settings(), transport=httpx.MockTransport(reply)) as client:
                    with self.assertRaises(ImageClientError):
                        await client.artifact("trial-1", "thumbnail", "app-512.jpg", Path(folder) / "out.jpg",
                            source_sha256=SOURCE, revision=1, attempt=1)
                self.assertEqual(list(Path(folder).iterdir()), [])

    async def test_destination_is_never_overwritten(self):
        with TemporaryDirectory() as folder:
            target = Path(folder) / "out.jpg"
            target.write_bytes(b"user-file")
            async with ImageClient(settings(), transport=httpx.MockTransport(lambda r: httpx.Response(200, json=record()))) as client:
                with self.assertRaises(ImageClientError):
                    await client.artifact("trial-1", "thumbnail", "app-512.jpg", target, source_sha256=SOURCE, revision=1, attempt=1)
            self.assertEqual(target.read_bytes(), b"user-file")

    async def test_timeout_and_cancellation_propagate_and_private_logs_are_filtered(self):
        entered = asyncio.Event()
        async def blocked(request):
            entered.set()
            await asyncio.Event().wait()
        async with ImageClient(replace(settings(), timeout_seconds=.02, connect_timeout_seconds=.01),
                               transport=httpx.MockTransport(blocked)) as client:
            with self.assertRaises(ImageClientError) as caught:
                await client.submit("trial-1", PAYLOAD)
            self.assertTrue(caught.exception.outcome_unknown)
            task = asyncio.create_task(client.status("trial-1", source_sha256=SOURCE))
            await entered.wait()
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        async with ImageClient(settings(), transport=httpx.MockTransport(lambda r: httpx.Response(200, json=record()))) as client:
            with self.assertNoLogs("httpx", level=logging.INFO):
                await client.status("trial-1", source_sha256=SOURCE)
            with self.assertLogs("httpx", level=logging.INFO):
                logging.getLogger("httpx").info("unrelated request survives")

    async def test_configuration_requires_explicit_loopback_and_verified_tls(self):
        for changes in (dict(origin="http://127.0.0.1:8869"), dict(origin="http://10.0.0.1", allow_loopback_http=True),
                        dict(origin="https://secret@image.invalid"), dict(origin="https://image.invalid/path"),
                        dict(store_scope="../escape"), dict(store_scope="0" * 36), dict(bearer="secret\nheader"),
                        dict(timeout_seconds=float("nan")), dict(max_artifact_bytes=True)):
            with self.assertRaises(ImageClientError):
                replace(settings(), **changes)
        self.assertEqual(replace(settings(), origin="http://127.0.0.1:8869", allow_loopback_http=True).store_scope, "demo")
        context = ssl.create_default_context()
        configuration = replace(settings(), tls_context=context)
        context.check_hostname = False
        with self.assertRaises(ImageClientError):
            async with ImageClient(configuration):
                pass


class ImageTrialRunnerTests(unittest.IsolatedAsyncioTestCase):
    async def test_terminal_hold_and_invalid_input_record_incomplete_without_false_success(self):
        module = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/check_image_trial.py"))
        for mode in ("hold", "invalid_input"):
            calls = []
            def reply(request):
                calls.append(request)
                value = record()
                value["channels"]["landing"]["status"] = "hold"
                return httpx.Response(202 if request.method == "POST" else 200, json=value)
            payload = {**PAYLOAD, "unexpected": "blocked"} if mode == "invalid_input" else PAYLOAD
            with TemporaryDirectory() as folder:
                output = Path(folder) / "trial"
                async with ImageClient(settings(), transport=httpx.MockTransport(reply)) as client:
                    with self.assertRaises(ImageClientError):
                        await module["run_trial"](client, "trial-1", payload, output, deadline_seconds=1, poll_seconds=.01)
                saved = json.loads((output / "receipt.json").read_text(encoding="utf-8"))
                self.assertEqual(saved["status"], "incomplete")
                self.assertEqual(saved["submit_outcome"], "accepted" if mode == "hold" else "rejected_or_not_sent")
                self.assertEqual(len(calls), 2 if mode == "hold" else 0)

    async def test_query_only_recovery_never_posts_and_preserves_existing_output(self):
        module = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/check_image_trial.py"))
        calls = []
        def reply(request):
            calls.append(request)
            self.assertEqual(request.method, "GET")
            if "/assets/" in request.url.path:
                return httpx.Response(200, content=BODY, headers={"ETag": '"' + HASH + '"', "Content-Type": "image/jpeg"})
            return httpx.Response(200, json=record())
        with TemporaryDirectory() as folder:
            output = Path(folder) / "new"
            async with ImageClient(settings(), transport=httpx.MockTransport(reply)) as client:
                result = await module["run_trial"](client, "trial-1", PAYLOAD, output,
                    deadline_seconds=1, poll_seconds=.01, query_only=True)
                count = len(calls)
                with self.assertRaises(FileExistsError):
                    await module["run_trial"](client, "trial-1", PAYLOAD, output,
                        deadline_seconds=1, poll_seconds=.01, query_only=True)
            self.assertEqual(count, len(calls))
            self.assertEqual(result["submit_outcome"], "query_only_no_post")

    async def test_lost_202_queries_same_job_then_recovers_three_files_and_receipts(self):
        module = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/check_image_trial.py"))
        calls = []
        def reply(request):
            calls.append(request)
            if request.method == "POST":
                raise httpx.ReadError("lost 202")
            if "/assets/" in request.url.path:
                return httpx.Response(200, content=BODY, headers={"ETag": '"' + HASH + '"', "Content-Type": "image/jpeg"})
            return httpx.Response(200, json=record())
        with TemporaryDirectory() as folder:
            output = Path(folder) / "new"
            async with ImageClient(settings(), transport=httpx.MockTransport(reply)) as client:
                result = await module["run_trial"](client, "trial-1", PAYLOAD, output, deadline_seconds=1, poll_seconds=.01)
            self.assertEqual(result["status"], "verified_files_recovered")
            self.assertEqual(result["channels"]["sns"], {"status": "rendered", "attempt": 1})
            self.assertEqual(result["submit_outcome"], "unknown_query_same_job")
            self.assertEqual(len(result["receipts"]), 3)
            self.assertEqual(sum(r.method == "POST" for r in calls), 1)
            self.assertEqual(json.loads((output / "receipt.json").read_text(encoding="utf-8")), result)
            self.assertFalse(result["owner_api_connected"])
