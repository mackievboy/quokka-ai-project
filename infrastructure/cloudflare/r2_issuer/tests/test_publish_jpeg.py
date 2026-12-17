import hashlib
import hmac
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt

from infrastructure.cloudflare.r2_issuer import publish_jpeg
from infrastructure.cloudflare.r2_issuer.app import IssuerSettings, create_app

THUMB = IssuerSettings("a" * 32, "thumbnail-key", "thumbnail-secret", "thumbnail-bearer")
PUBLICATION = publish_jpeg.PublishSettings("publish-key", "b" * 64, "c" * 64)
JPEG = b"\xff\xd8bounded test JPEG bytes\xff\xd9"
BODY = {
    "approval_id": "00000000-0000-4000-8000-000000000001",
    "store_id": "00000000-0000-4000-8000-000000000002",
    "asset_id": "00000000-0000-4000-8000-000000000003",
    "sha256": hashlib.sha256(JPEG).hexdigest(),
}


def approval(body=BODY, **overrides):
    now = int(time.time())
    claims = {
        **body, "iss": publish_jpeg.ISSUER, "aud": publish_jpeg.AUDIENCE, "iat": now, "exp": now + 60,
        **overrides,
    }
    return {"Authorization": "Bearer " + jwt.encode(claims, PUBLICATION.approval_secret, algorithm="HS256")}


class ObjectStream(httpx.AsyncByteStream):
    def __init__(self, data):
        self.data = data

    async def __aiter__(self):
        yield self.data[:1]
        yield self.data[1:-1]
        yield self.data[-1:]


class PublishJpegTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.requests = []
        self.upstream_status = 200
        self.upstream_content = JPEG
        self.upstream_type = "image/jpeg"
        self.upstream_headers = {}

        async def object_store(request):
            self.requests.append(request)
            return httpx.Response(
                self.upstream_status, stream=ObjectStream(self.upstream_content),
                headers={"content-type": self.upstream_type, "content-length": str(len(self.upstream_content)),
                         **self.upstream_headers},
            )

        app = create_app(THUMB, publish_settings=PUBLICATION, publish_transport=httpx.MockTransport(object_store))
        await self.enterAsyncContext(app.router.lifespan_context(app))
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://issuer.test",
        ))

    async def issue(self, body=BODY, headers=None):
        return await self.client.post(
            publish_jpeg.PATH, json=body, headers=approval() if headers is None else headers,
        )

    async def test_issues_an_exact_get_url_after_verifying_the_object(self):
        response = await self.issue()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        result = response.json()
        self.assertEqual(set(result), {*BODY, "get_url", "expires_at"})
        self.assertEqual({name: result[name] for name in BODY}, BODY)
        parsed = urlsplit(result["get_url"])
        path = f"/{publish_jpeg.BUCKET}/stores/{BODY['store_id']}/publish-jpegs/{BODY['asset_id']}/{BODY['sha256']}.jpg"
        self.assertEqual((parsed.scheme, parsed.netloc, parsed.path), ("https", THUMB.r2_host, path))
        query = parse_qs(parsed.query)
        self.assertEqual(query["X-Amz-Expires"], ["1800"])
        self.assertEqual(query["X-Amz-SignedHeaders"], ["host"])
        stamp = query["X-Amz-Date"][0]
        signed_at = datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        self.assertEqual(datetime.fromisoformat(result["expires_at"]) - signed_at, timedelta(minutes=30))
        unsigned_query, signature = parsed.query.rsplit("&X-Amz-Signature=", 1)
        scope = f"{stamp[:8]}/auto/s3/aws4_request"
        canonical = f"GET\n{path}\n{unsigned_query}\nhost:{THUMB.r2_host}\n\nhost\nUNSIGNED-PAYLOAD"
        digest = hashlib.sha256(canonical.encode()).hexdigest()
        key = ("AWS4" + PUBLICATION.secret_access_key).encode()
        for component in scope.split("/"):
            key = hmac.new(key, component.encode(), hashlib.sha256).digest()
        expected = hmac.new(key, f"AWS4-HMAC-SHA256\n{stamp}\n{scope}\n{digest}".encode(), hashlib.sha256)
        self.assertEqual(signature, expected.hexdigest())
        self.assertEqual(len(self.requests), 1)
        verification = self.requests[0]
        self.assertEqual(verification.method, "GET")
        self.assertEqual(verification.url.path, path)
        self.assertEqual(verification.url.query, b"")
        self.assertIn("SignedHeaders=host;x-amz-content-sha256;x-amz-date", verification.headers["authorization"])
        self.assertNotIn(PUBLICATION.secret_access_key, response.text)
        self.assertNotIn(PUBLICATION.approval_secret, response.text)

    async def test_denies_invalid_signatures_and_expired_or_unscoped_approvals(self):
        now = int(time.time())
        for headers in (
            {}, {"Authorization": f"Bearer {THUMB.service_bearer}"},
            approval(iat=now - 60, exp=now - 1), approval(exp=now + 600),
            approval(aud="some-other-service"), approval(iss="some-other-caller"),
        ):
            with self.subTest(headers_present=bool(headers)):
                response = await self.issue(headers=headers)
                self.assertEqual(response.status_code, 401)
        self.assertFalse(self.requests)

    async def test_denies_body_differences_before_touching_r2(self):
        for name, value in (
            ("approval_id", BODY["asset_id"]), ("store_id", BODY["approval_id"]),
            ("asset_id", BODY["store_id"]), ("sha256", "0" * 64),
        ):
            response = await self.issue({**BODY, name: value})
            self.assertEqual(response.status_code, 403)
        for overrides in ({"url": "https://invalid.example"}, {"bucket": "other"}, {"ttl": 60}, {"asset_id": "../x"}):
            response = await self.issue({**BODY, **overrides})
            self.assertEqual(response.status_code, 400)
        self.assertFalse(self.requests)

    async def test_rejects_missing_mislabeled_truncated_or_modified_assets(self):
        for content, mime, status, extra in (
            (JPEG, "image/jpeg", 404, {}),
            (JPEG, "image/png", 200, {}),
            (b"\xff\xd8another approved-style object\xff\xd9", "image/jpeg", 200, {}),
            (JPEG, "image/jpeg", 200, {"content-length": "8000001"}),
            (JPEG, "image/jpeg", 200, {"content-length": str(len(JPEG) + 1)}),
            (JPEG, "image/jpeg", 206, {"content-range": "bytes 0-4/10"}),
        ):
            self.upstream_content, self.upstream_type = content, mime
            self.upstream_status, self.upstream_headers = status, extra
            response = await self.issue()
            self.assertEqual(response.status_code, 409)
            self.assertNotIn("get_url", response.json())

    async def test_never_follows_redirects_or_signs_after_approval_expires(self):
        self.upstream_status = 302
        self.upstream_headers = {"location": "https://invalid.example"}
        response = await self.issue()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(len(self.requests), 1)
        self.upstream_status = 200
        self.upstream_headers = {}
        with patch.object(publish_jpeg, "now_utc", side_effect=[
            datetime.now(timezone.utc), datetime.now(timezone.utc) + timedelta(minutes=2),
        ]):
            response = await self.issue()
        self.assertEqual(response.status_code, 401)
        self.assertNotIn("get_url", response.json())

    async def test_disabled_by_default_and_refuses_reused_secrets(self):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_app(THUMB)), base_url="https://issuer.test",
        ) as client:
            response = await client.post(publish_jpeg.PATH, json=BODY, headers=approval())
            self.assertEqual(response.status_code, 404)
        reused = publish_jpeg.PublishSettings(THUMB.parent_access_key_id, "b" * 64, "c" * 64)
        with self.assertRaisesRegex(RuntimeError, "separate"):
            create_app(THUMB, publish_settings=reused)
