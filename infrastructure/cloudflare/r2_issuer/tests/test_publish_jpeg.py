import base64
import hashlib
import hmac
import json
import time
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt

from infrastructure.cloudflare.r2_issuer import publish_jpeg
from infrastructure.cloudflare.r2_issuer.app import IssuerSettings, create_app

THUMB = IssuerSettings("a" * 32, "thumbnail-key", "thumbnail-secret", "thumbnail-bearer")
PUBLICATION = publish_jpeg.PublishSettings("publish-key", "b" * 64, "c" * 64, "l" * 40)
WRITER = IssuerSettings(THUMB.account_id, "publish-write-key", "w" * 64, "u" * 48)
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


def lock_rule(condition, *, prefix="stores/", enabled=True):
    return {"id": "test-publish-lock", "enabled": enabled, "prefix": prefix, "condition": condition}


AGE_RULE = lock_rule({"type": "Age", "maxAgeSeconds": 86400})


class PublishJpegTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.requests = []
        self.upstream_status = 200
        self.upstream_content = JPEG
        self.upstream_type = "image/jpeg"
        self.upstream_headers = {}
        self.clock = datetime.now(timezone.utc).replace(microsecond=0)
        self.last_modified = [format_datetime(self.clock - timedelta(hours=1), usegmt=True)]
        self.lock_status = 200
        self.lock_body = {"success": True, "result": {"rules": [AGE_RULE]}}
        self.lock_response_bytes = None

        async def object_store(request):
            self.requests.append(request)
            if request.url.host == "api.cloudflare.com":
                encoded = (json.dumps(self.lock_body).encode()
                           if self.lock_response_bytes is None else self.lock_response_bytes)
                return httpx.Response(self.lock_status, stream=ObjectStream(encoded),
                                      headers={"content-type": "application/json"})
            headers = {"content-type": self.upstream_type,
                       "content-length": str(len(self.upstream_content)), **self.upstream_headers}
            return httpx.Response(
                self.upstream_status, stream=ObjectStream(self.upstream_content),
                headers=[*headers.items(), *(("last-modified", timestamp) for timestamp in self.last_modified)],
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
        self.assertEqual(len(self.requests), 2)
        verification, control_api = self.requests
        self.assertEqual(verification.method, "GET")
        self.assertEqual(verification.url.path, path)
        self.assertEqual(verification.url.query, b"")
        self.assertIn("SignedHeaders=host;x-amz-content-sha256;x-amz-date;x-amz-security-token", verification.headers["authorization"])
        self.assertNotIn(PUBLICATION.secret_access_key, response.text)
        self.assertNotIn(PUBLICATION.approval_secret, response.text)
        self.assertNotIn(PUBLICATION.lock_api_token, str(verification.headers))
        self.assertNotIn(PUBLICATION.lock_api_token, response.text)
        self.assertEqual(control_api.method, "GET")
        self.assertEqual(str(control_api.url), f"https://api.cloudflare.com/client/v4/accounts/{THUMB.account_id}"
                         f"/r2/buckets/{publish_jpeg.BUCKET}/lock")
        self.assertEqual(control_api.headers["authorization"], f"Bearer {PUBLICATION.lock_api_token}")
        self.assertEqual(control_api.headers["cache-control"], "no-cache")
        self.assertNotIn("x-amz-security-token", control_api.headers)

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

    async def test_rejects_age_protection_missing_expired_or_below_thirty_minutes(self):
        for case, age, status in (
            ("missing R2 timestamp", None, 409),
            ("elapsed retention", timedelta(days=1), 409),
            ("10 minutes remaining on existing JPEG", timedelta(hours=23, minutes=50), 409),
            ("one second short", timedelta(hours=23, minutes=30, seconds=1), 409),
            ("exactly 30 minutes", timedelta(hours=23, minutes=30), 200),
            ("sufficient", timedelta(hours=23), 200),
            ("future R2 timestamp", timedelta(seconds=-1), 409),
        ):
            with self.subTest(case=case):
                self.last_modified = [] if age is None else [format_datetime(self.clock - age, usegmt=True)]
                with patch.object(publish_jpeg, "now_utc", return_value=self.clock):
                    response = await self.issue()
                self.assertEqual(response.status_code, status)
                if status == 409:
                    self.assertEqual(response.json()["error"]["code"], "PUBLISH_JPEG_PROTECTION_INSUFFICIENT")
                    self.assertNotIn("get_url", response.json())

    async def test_refuses_duplicate_or_invalid_r2_timestamps_and_ignores_unsigned_metadata(self):
        timestamp = format_datetime(self.clock - timedelta(hours=1), usegmt=True)
        self.upstream_headers["x-amz-meta-immutable-until"] = (self.clock + timedelta(days=2)).isoformat()
        for values in ([], [timestamp, timestamp], ["not a date"], [timestamp.replace("GMT", "PST")]):
            with self.subTest(values=values):
                self.last_modified = values
                response = await self.issue()
                self.assertEqual(response.status_code, 409)
                self.assertNotIn("get_url", response.json())

    async def test_reloads_applicable_rules_on_each_reissue(self):
        first = await self.issue()
        self.assertEqual(first.status_code, 200)
        for rules in (
            [],
            [lock_rule({"type": "Age", "maxAgeSeconds": 86400}, enabled=False)],
            [lock_rule({"type": "Indefinite"}, prefix="different/")],
            [lock_rule({"type": "Age", "maxAgeSeconds": True})],
            [lock_rule({"type": "Age", "maxAgeSeconds": 10**20})],
            [lock_rule({"type": "FutureRule", "date": "2099-01-01T00:00:00Z"})],
        ):
            with self.subTest(rules=rules):
                self.lock_body["result"]["rules"] = rules
                response = await self.issue()
                self.assertEqual(response.status_code, 409)
                self.assertNotIn("get_url", response.json())
        self.assertEqual(sum(r.url.host == "api.cloudflare.com" for r in self.requests), 7)

    async def test_allows_verified_date_or_indefinite_rule_and_honors_longest_match(self):
        self.last_modified = []
        short_date = (self.clock + timedelta(minutes=29)).isoformat()
        long_date = (self.clock + timedelta(minutes=31)).isoformat()
        for condition, status in (
            ({"type": "Date", "date": short_date}, 409),
            ({"type": "Date", "date": long_date}, 200),
            ({"type": "Date", "date": "2100-01-01T00:00:00"}, 409),
            ({"type": "Indefinite"}, 200),
        ):
            with self.subTest(condition=condition):
                self.lock_body["result"]["rules"] = [lock_rule({"type": "Date", "date": short_date}),
                                                     lock_rule(condition)]
                self.assertEqual((await self.issue()).status_code, status)

    async def test_refuses_unavailable_or_malformed_control_plane(self):
        for status, body, raw in (
            (302, {}, None),
            (403, {}, None),
            (200, {"success": False, "result": {"rules": [AGE_RULE]}}, None),
            (200, {"success": True, "result": {}}, None),
            (200, {}, b'{"success":false,"success":true,"result":{"rules":[]}}'),
        ):
            with self.subTest(status=status, body=body):
                self.lock_status, self.lock_body, self.lock_response_bytes = status, body, raw
                response = await self.issue()
                self.assertEqual(response.status_code, 503)
                self.assertNotIn("get_url", response.json())
        with patch.object(publish_jpeg, "MAX_LOCK_RULES_BYTES", 4):
            self.lock_status, self.lock_body, self.lock_response_bytes = 200, {"success": True}, None
            self.assertEqual((await self.issue()).status_code, 503)

    async def test_missing_policy_token_disables_signing_without_r2_requests(self):
        calls = []

        async def unexpected_request(request):
            calls.append(request)
            return httpx.Response(500)

        app = create_app(THUMB, publish_settings=replace(PUBLICATION, lock_api_token=None),
                         publish_transport=httpx.MockTransport(unexpected_request))
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://issuer.test") as client:
                response = await client.post(publish_jpeg.PATH, headers=approval(), json=BODY)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("get_url", response.json())
        self.assertEqual(calls, [])

    async def test_disabled_by_default_and_refuses_reused_secrets(self):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_app(THUMB)), base_url="https://issuer.test",
        ) as client:
            response = await client.post(publish_jpeg.PATH, json=BODY, headers=approval())
            self.assertEqual(response.status_code, 404)
        reused = publish_jpeg.PublishSettings(THUMB.parent_access_key_id, "b" * 64, "c" * 64)
        with self.assertRaisesRegex(RuntimeError, "separate"):
            create_app(THUMB, publish_settings=reused)
        with self.assertRaisesRegex(RuntimeError, "reused"):
            create_app(THUMB, publish_settings=replace(PUBLICATION, lock_api_token="u" * 48),
                       publish_write_settings=WRITER)

class PublishJpegStoreTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.requests = []
        self.put_status = 200
        self.stored = JPEG
        self.get_status = 200

        async def object_store(request):
            self.requests.append(request)
            if request.method == "PUT":
                return httpx.Response(self.put_status)
            return httpx.Response(
                self.get_status, stream=ObjectStream(self.stored),
                headers={"content-type": "image/jpeg", "content-length": str(len(self.stored))},
            )

        app = create_app(THUMB, publish_settings=replace(PUBLICATION, lock_api_token=None),
                         publish_write_settings=WRITER,
                         publish_transport=httpx.MockTransport(object_store))
        await self.enterAsyncContext(app.router.lifespan_context(app))
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://issuer.test",
        ))

    async def save(self, body=JPEG, *, proof=None, bearer=WRITER.service_bearer, content_type="image/jpeg",
                   query=""):
        token = approval()["Authorization"].split(" ", 1)[1] if proof is None else proof
        return await self.client.post(publish_jpeg.STORE_PATH + query, content=body, headers={
            "Authorization": "Bearer " + bearer,
            "X-Publish-Approval": token,
            "Content-Type": content_type,
        })

    async def test_conditional_put_and_get_mint_separate_exact_120_second_sessions(self):
        response = await self.save()
        self.assertEqual(response.status_code, 200)
        key = publish_jpeg.asset_key(BODY)
        self.assertEqual(response.json(), {**BODY, "object_key": key})
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual([request.method for request in self.requests], ["PUT", "GET"])
        put, get = self.requests
        self.assertEqual(put.headers["if-none-match"], "*")
        self.assertIn("if-none-match", put.headers["authorization"])
        self.assertNotIn("if-none-match", get.headers)
        self.assertEqual(put.content, JPEG)
        for req, signer, parent, action in (
            (put, WRITER.parent_access_key_id, WRITER.parent_secret_access_key, "PutObject"),
            (get, PUBLICATION.access_key_id, PUBLICATION.secret_access_key, "GetObject"),
        ):
            self.assertEqual(req.url.path, f"/{publish_jpeg.BUCKET}/{key}")
            prefix, token = base64.b64decode(req.headers["x-amz-security-token"]).split(b"/", 1)
            self.assertEqual(prefix, b"jwt")
            claims = jwt.decode(token, parent, algorithms=["HS256"], audience=THUMB.r2_host)
            self.assertEqual(claims["bucket"], publish_jpeg.BUCKET)
            self.assertEqual(claims["actions"], [action])
            self.assertEqual(claims["paths"], {"prefixPaths": [], "objectPaths": [key]})
            self.assertEqual(claims["exp"] - claims["iat"], 120)
            self.assertIn(f"Credential={signer}/", req.headers["authorization"])

    async def test_replay_requires_verified_bytes_and_never_overwrites(self):
        for status in (409, 412):
            self.put_status = status
            self.stored = JPEG
            response = await self.save()
            self.assertEqual(response.status_code, 200)
            self.stored = b"\xff\xd8different bytes\xff\xd9"
            response = await self.save()
            self.assertEqual(response.status_code, 409)
        self.get_status = 404
        self.assertEqual((await self.save()).status_code, 409)
        self.assertEqual([request.method for request in self.requests], ["PUT", "GET"] * 5)
        self.assertTrue(all(request.headers["if-none-match"] == "*" for request in self.requests
                            if request.method == "PUT"))

    async def test_checks_authentication_and_bytes_before_r2(self):
        self.assertEqual((await self.save(proof="bad-proof")).status_code, 401)
        self.assertEqual((await self.save(bearer=THUMB.service_bearer)).status_code, 401)
        self.assertEqual((await self.save(content_type="image/png")).status_code, 415)
        self.assertEqual((await self.save(query="?asset=other")).status_code, 400)
        self.assertEqual((await self.save(body=JPEG+b"x")).status_code, 409)
        with patch.object(publish_jpeg, "MAX_JPEG_BYTES", len(JPEG)-1):
            self.assertEqual((await self.save()).status_code, 413)
        self.assertEqual(self.requests, [])

    async def test_upstream_failure_does_not_report_success(self):
        self.put_status = 500
        self.assertEqual((await self.save()).status_code, 503)
        self.assertEqual([request.method for request in self.requests], ["PUT"])

    def test_writer_requires_an_independent_read_signer(self):
        with self.assertRaises(RuntimeError):
            create_app(THUMB, publish_write_settings=WRITER)
        with self.assertRaises(RuntimeError):
            create_app(THUMB, publish_settings=PUBLICATION, publish_write_settings=IssuerSettings(
                THUMB.account_id, PUBLICATION.access_key_id, "w"*64, "u"*48))
