import base64
import os
import unittest
from unittest.mock import patch

import httpx
import jwt

from infrastructure.cloudflare.r2_issuer.app import (
    ISSUE_PATH, JOB_ISSUE_PATH, SOURCE_BUCKET, SOURCE_READ_PATH, SOURCE_UPLOAD_PATH,
    IssuerSettings, SourceIssuerSettings, create_app,
)

ACCOUNT = "0" * 32
THUMBNAIL = IssuerSettings(ACCOUNT, "thumb-access", "thumb-secret", "thumb-bearer")
JOB = IssuerSettings(ACCOUNT, "job-access", "job-secret", "job-bearer")
SIGNER = IssuerSettings(ACCOUNT, "source-access", "source-secret-for-local-tests-only", "u" * 40)
SOURCE = SourceIssuerSettings(SIGNER, "r" * 40)
PAYLOAD = {
    "store_id": "00000000-0000-4000-8000-000000000001",
    "asset_id": "00000000-0000-4000-8000-000000000002",
}
KEY = f"stores/{PAYLOAD['store_id']}/sources/{PAYLOAD['asset_id']}.jpg"


def auth(token):
    return {"Authorization": f"Bearer {token}"}


class OwnerSourceIssuerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.app = create_app(THUMBNAIL, job_settings=JOB, source_settings=SOURCE)
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url="https://issuer.test",
        )
        self.addAsyncCleanup(self.client.aclose)

    async def test_scopes_and_expiration(self):
        for path, bearer, actions in (
            (SOURCE_UPLOAD_PATH, SIGNER.service_bearer, ["PutObject", "GetObject"]),
            (SOURCE_READ_PATH, SIGNER.service_bearer, ["GetObject"]),
            (SOURCE_READ_PATH, SOURCE.read_bearer, ["GetObject"]),
        ):
            with self.subTest(path=path, actions=actions):
                response = await self.client.post(path, json=PAYLOAD, headers=auth(bearer))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                data = response.json()
                self.assertEqual(data["object_key"], KEY)
                self.assertEqual(data["bucket"], SOURCE_BUCKET)
                token = base64.b64decode(data["session_token"], validate=True)
                self.assertTrue(token.startswith(b"jwt/"))
                claims = jwt.decode(token[4:], SIGNER.parent_secret_access_key, algorithms=["HS256"],
                                    issuer=SIGNER.parent_access_key_id, audience=SIGNER.r2_host)
                self.assertEqual(claims["bucket"], SOURCE_BUCKET)
                self.assertEqual(claims["actions"], actions)
                self.assertEqual(claims["paths"], {"prefixPaths": [], "objectPaths": [KEY]})
                self.assertEqual(claims["exp"] - claims["iat"], 120)
                self.assertNotIn(SIGNER.parent_secret_access_key, response.text)

    async def test_service_auth_separates_worker_thumbnail_job_and_upload(self):
        for path, bearer in (
            (SOURCE_UPLOAD_PATH, SOURCE.read_bearer),
            (SOURCE_UPLOAD_PATH, THUMBNAIL.service_bearer),
            (SOURCE_READ_PATH, JOB.service_bearer),
            (ISSUE_PATH, SIGNER.service_bearer),
            (JOB_ISSUE_PATH, SOURCE.read_bearer),
        ):
            with self.subTest(path=path):
                response = await self.client.post(path, json=PAYLOAD, headers=auth(bearer))
                self.assertEqual(response.status_code, 401)

    async def test_rejects_request_fields_that_could_expand_scope(self):
        for overrides in (
            {"object_key": KEY}, {"bucket": "any"}, {"actions": ["DeleteObject"]},
            {"ttl": 999}, {"asset_id": "../asset.jpg"}, {"asset_id": "1234567812344abc8000123456789abc"},
        ):
            with self.subTest(overrides=overrides):
                response = await self.client.post(
                    SOURCE_UPLOAD_PATH, json={**PAYLOAD, **overrides}, headers=auth(SIGNER.service_bearer),
                )
                self.assertEqual(response.status_code, 400)

    async def test_opt_in_and_sanitized_failure(self):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_app(THUMBNAIL)), base_url="https://issuer.test",
        ) as disabled:
            response = await disabled.post(SOURCE_UPLOAD_PATH, json=PAYLOAD, headers=auth(SIGNER.service_bearer))
            self.assertEqual(response.status_code, 404)
        with patch("infrastructure.cloudflare.r2_issuer.app.jwt.encode", side_effect=ValueError("private")):
            response = await self.client.post(
                SOURCE_READ_PATH, json=PAYLOAD, headers=auth(SOURCE.read_bearer),
            )
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("private", response.text)

    def test_rejects_partial_settings_and_shared_bearers(self):
        env = {
            "R2_ISSUER_ACCOUNT_ID": ACCOUNT,
            "R2_ISSUER_PARENT_ACCESS_KEY_ID": THUMBNAIL.parent_access_key_id,
            "R2_ISSUER_PARENT_SECRET_ACCESS_KEY": THUMBNAIL.parent_secret_access_key,
            "R2_ISSUER_SERVICE_BEARER": THUMBNAIL.service_bearer,
            "R2_OWNER_SOURCE_ISSUER_READ_BEARER": SOURCE.read_bearer,
        }
        with patch.dict(os.environ, env, clear=True), self.assertRaisesRegex(RuntimeError, "owner source"):
            create_app()
        with self.assertRaisesRegex(RuntimeError, "owner source"):
            create_app(THUMBNAIL, source_settings=SourceIssuerSettings(SIGNER, SIGNER.service_bearer))
