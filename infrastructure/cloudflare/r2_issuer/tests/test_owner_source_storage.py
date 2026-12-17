import base64
from datetime import datetime, timedelta, timezone
import hashlib
import unittest
from unittest.mock import AsyncMock

import httpx
import jwt

from app.services.ad_execution import ExecutionError
from app.services.service_http import ServiceHTTP, ServiceHTTPSettings
from app.services.storage import R2PrivateStore
from infrastructure.cloudflare.r2_issuer.app import create_app
from infrastructure.cloudflare.r2_issuer.owner_source_storage import (
    MAX_BYTES, SOURCE_BUCKET, ManagementSourceStore, OwnerSourceCredentials,
)
from test_owner_source import KEY, SIGNER, SOURCE, THUMBNAIL

ENDPOINT = f"https://{SIGNER.r2_host}"
JPEG = b"mock original JPEG bytes"


class SourceArtifact:
    content_type = "image/jpeg"
    byte_length = len(JPEG)
    sha256 = hashlib.sha256(JPEG).hexdigest()

    def object_key(self, binding):
        return KEY

    def verify(self, body, content_type):
        if body != JPEG or content_type != self.content_type:
            raise ExecutionError("ARTIFACT_INTEGRITY_MISMATCH")


class OwnerSourceStorageTests(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_untrusted_response_metadata(self):
        now = datetime.now(timezone.utc).replace(microsecond=0)
        response = {
            "bucket": SOURCE_BUCKET, "r2_endpoint": ENDPOINT, "object_key": KEY,
            "access_key_id": "test", "secret_access_key": "0" * 64, "session_token": "YQ==",
            "expires_at": (now + timedelta(seconds=120)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        issuer = OwnerSourceCredentials(AsyncMock(), SIGNER.service_bearer, ENDPOINT, clock=lambda: now)
        for overrides in (
            {"bucket": "wrong-bucket"}, {"r2_endpoint": "https://other.example"},
            {"object_key": KEY.replace("sources", "thumbnails")}, {"session_token": "bad\r\nheader"},
            {"expires_at": now.strftime("%Y-%m-%dT%H:%M:%SZ")}, {"extra": True},
        ):
            with self.subTest(overrides=overrides):
                issuer.http.request.return_value = {**response, **overrides}
                with self.assertRaises(ExecutionError):
                    await issuer.issue(KEY, 2, upload=True)
        issuer.http.request.reset_mock()
        with self.assertRaises(ExecutionError):
            await issuer.issue(KEY.replace("sources", "thumbnails"), 2, upload=False)
        issuer.http.request.assert_not_called()

    @unittest.skipUnless(hasattr(R2PrivateStore, "fetch"), "Requires the PR #115 storage implementation")
    async def test_upload_replay_and_read_use_only_the_expected_actions(self):
        requests = []
        content = None

        async def object_store(request):
            nonlocal content
            claims = jwt.decode(
                base64.b64decode(request.headers["x-amz-security-token"])[4:],
                SIGNER.parent_secret_access_key, algorithms=["HS256"], audience=SIGNER.r2_host,
            )
            self.assertEqual(request.url.path, f"/{SOURCE_BUCKET}/{KEY}")
            self.assertEqual(claims["paths"], {"prefixPaths": [], "objectPaths": [KEY]})
            requests.append((request.method, claims["actions"]))
            if request.method == "PUT":
                self.assertEqual(request.headers["if-none-match"], "*")
                self.assertIn("if-none-match", request.headers["authorization"])
                self.assertIsNone(content)
                content = await request.aread()
                return httpx.Response(200)
            if content is None:
                return httpx.Response(404)
            return httpx.Response(200, content=content, headers={"content-type": "image/jpeg"})

        issuer_app = create_app(THUMBNAIL, source_settings=SOURCE)
        settings = ServiceHTTPSettings("https://issuer.test", 3, 2, 512, 12288, 4)
        async with ServiceHTTP(settings, transport=httpx.ASGITransport(app=issuer_app)) as http:
            manager = OwnerSourceCredentials(http, SIGNER.service_bearer, ENDPOINT)
            worker = OwnerSourceCredentials(http, SOURCE.read_bearer, ENDPOINT)

            async def issue_upload(key, remaining):
                return await manager.issue(key, remaining, upload=True)

            async def issue_download(key, remaining):
                return await manager.issue(key, remaining, upload=False)

            async def issue_worker_read(key, remaining):
                return await worker.issue(key, remaining, upload=False)

            artifact = SourceArtifact()
            deadline = datetime.now(timezone.utc) + timedelta(seconds=10)
            async with R2PrivateStore(ENDPOINT, SOURCE_BUCKET, issue_upload, max_bytes=MAX_BYTES,
                                      transport=httpx.MockTransport(object_store)) as upload_store:
                store = ManagementSourceStore(ENDPOINT, issue_download, upload_store)
                store.transport = httpx.MockTransport(object_store)
                async with store:
                    await store.ensure(None, artifact, JPEG, 5, write_deadline=deadline)
                    await store.ensure(None, artifact, JPEG, 5, write_deadline=deadline)
                    self.assertEqual(await store.fetch(None, artifact, 5), JPEG)
            async with R2PrivateStore(ENDPOINT, SOURCE_BUCKET, issue_worker_read, max_bytes=MAX_BYTES,
                                      transport=httpx.MockTransport(object_store)) as reader:
                self.assertEqual(await reader.fetch(None, artifact, 5), JPEG)

        self.assertEqual(requests, [
            ("GET", ["PutObject", "GetObject"]), ("PUT", ["PutObject", "GetObject"]),
            ("GET", ["PutObject", "GetObject"]), ("GET", ["PutObject", "GetObject"]),
            ("GET", ["GetObject"]), ("GET", ["GetObject"]),
        ])
