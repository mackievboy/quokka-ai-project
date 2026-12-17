import base64
import hashlib
import os
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from uuid import UUID, uuid5

import httpx
import jwt

from infrastructure.cloudflare.r2_issuer.app import (
    ISSUE_PATH,
    JOB_ISSUE_PATH,
    MAX_REQUEST_BYTES,
    IssuerSettings,
    create_app,
)

SETTINGS = IssuerSettings(
    account_id="0" * 32,
    parent_access_key_id="synthetic-access-key",
    parent_secret_access_key="synthetic-parent-secret-for-local-tests-only",
    service_bearer="synthetic-backend-service-bearer",
)
AUTH = {"Authorization": f"Bearer {SETTINGS.service_bearer}"}
REQUEST = {
    "store_id": "00000000-0000-4000-8000-000000000001",
    "asset_id": "00000000-0000-4000-8000-000000000002",
    "content_type": "image/jpeg",
    "purpose": "relay_read",
}
JOB_SETTINGS = IssuerSettings("0" * 32, "job-access-key", "job-signing-secret-used-in-local-tests",
                              "job-worker-bearer")
JOB_AUTH = {"Authorization": f"Bearer {JOB_SETTINGS.service_bearer}"}
DISPATCHES = {"sns": "00000000-0000-4000-8000-000000000003",
              "landing": "00000000-0000-4000-8000-000000000004"}
JOB_KEYS = [
    f"stores/{REQUEST['store_id']}/ad-jobs/{REQUEST['asset_id']}/revisions/7/"
    f"{channel}/1/{uuid5(UUID(DISPATCHES[channel]), name)}.{extension}"
    for channel, name, extension in (
        ("sns", "sns_final", "png"), ("sns", "sns_base_art", "png"),
        ("sns", "sns_artwork", "svg"), ("sns", "sns_information", "svg"),
        ("sns", "sns_information_fields", "json"), ("sns", "app_thumbnail", "jpg"),
        ("landing", "landing_image", "png"), ("landing", "landing_result", "json"),
    )
]
JOB_REQUEST = {"store_id": REQUEST["store_id"], "job_id": REQUEST["asset_id"],
               "revision": 7, "dispatch_ids": DISPATCHES, "object_keys": JOB_KEYS}


class IssuerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_app(SETTINGS)),
            base_url="https://issuer.test",
        )
        self.addAsyncCleanup(self.client.aclose)

    def assert_error(self, response, status, code, fields=()):
        self.assertEqual(response.status_code, status)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        error = response.json()["error"]
        self.assertEqual(set(error), {"code", "message", "fields"})
        self.assertEqual(error["code"], code)
        self.assertEqual(error["fields"], list(fields))
        self.assertNotIn(SETTINGS.service_bearer, response.text)
        self.assertNotIn(SETTINGS.parent_secret_access_key, response.text)

    async def test_job_route_requires_separate_configuration_and_authentication(self):
        disabled = await self.client.post(JOB_ISSUE_PATH, json=JOB_REQUEST, headers=JOB_AUTH)
        self.assertEqual(disabled.status_code, 404)
        with self.assertRaises(RuntimeError):
            create_app(SETTINGS, job_settings=SETTINGS)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_app(SETTINGS, job_settings=JOB_SETTINGS)),
            base_url="https://issuer.test",
        ) as client:
            denied = await client.post(JOB_ISSUE_PATH, json=JOB_REQUEST, headers=AUTH)
            self.assert_error(denied, 401, "SERVICE_AUTHENTICATION_FAILED")
            denied = await client.post(ISSUE_PATH, json=REQUEST, headers=JOB_AUTH)
            self.assert_error(denied, 401, "SERVICE_AUTHENTICATION_FAILED")

    async def test_job_route_signs_only_the_eight_recomputed_keys(self):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_app(SETTINGS, job_settings=JOB_SETTINGS)),
            base_url="https://issuer.test",
        ) as client:
            for overrides in (
                {"object_keys": JOB_KEYS[:-1]},
                {"object_keys": JOB_KEYS[:-1] + [JOB_KEYS[0]]},
                {"object_keys": JOB_KEYS[:-1] + [JOB_KEYS[-1].replace("/landing/1/", "/landing/2/")]},
                {"object_keys": JOB_KEYS[:-1] + [JOB_KEYS[-1].replace(REQUEST["store_id"], REQUEST["asset_id"])]},
                {"object_keys": JOB_KEYS[:-1] + [JOB_KEYS[-1].replace("/revisions/7/", "/revisions/6/")]},
                {"dispatch_ids": {**DISPATCHES, "landing": DISPATCHES["sns"]}},
                {"actions": ["DeleteObject"]},
                {"bucket": "other-bucket"},
            ):
                response = await client.post(JOB_ISSUE_PATH, json={**JOB_REQUEST, **overrides}, headers=JOB_AUTH)
                self.assert_error(response, 400, "INVALID_CREDENTIAL_REQUEST")
            response = await client.post(JOB_ISSUE_PATH, json=JOB_REQUEST, headers=JOB_AUTH)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        result = response.json()
        self.assertEqual(result["r2_endpoint"], f"https://{JOB_SETTINGS.r2_host}")
        self.assertEqual(result["object_keys"], JOB_KEYS)
        token = base64.b64decode(result["session_token"], validate=True).removeprefix(b"jwt/")
        claims = jwt.decode(token, JOB_SETTINGS.parent_secret_access_key, algorithms=["HS256"],
                            issuer=JOB_SETTINGS.parent_access_key_id, audience=JOB_SETTINGS.r2_host)
        self.assertEqual(claims["bucket"], "quokka-dev-ad-results")
        self.assertEqual(claims["actions"], ["PutObject", "GetObject"])
        self.assertEqual(claims["paths"], {"prefixPaths": [], "objectPaths": JOB_KEYS})
        self.assertEqual(claims["exp"] - claims["iat"], 120)
        self.assertEqual(result["secret_access_key"], hashlib.sha256(token).hexdigest())

    async def test_read_credentials_are_signed_for_one_key_and_one_action(self):
        response = await self.client.post(ISSUE_PATH, json=REQUEST, headers=AUTH)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        credentials = response.json()
        self.assertEqual(set(credentials), {
            "object_key", "access_key_id", "secret_access_key", "session_token", "expires_at",
        })
        key = f"stores/{REQUEST['store_id']}/thumbnails/{REQUEST['asset_id']}.jpg"
        self.assertEqual(credentials["object_key"], key)
        token = base64.b64decode(credentials["session_token"], validate=True)
        self.assertTrue(token.startswith(b"jwt/"))
        signed = token.removeprefix(b"jwt/")
        claims = jwt.decode(
            signed, SETTINGS.parent_secret_access_key, algorithms=["HS256"],
            issuer=SETTINGS.parent_access_key_id, audience=SETTINGS.r2_host,
        )
        self.assertEqual(claims["sub"], SETTINGS.account_id)
        self.assertEqual(claims["bucket"], "quokka-dev-store-thumbnails")
        self.assertEqual(claims["actions"], ["GetObject"])
        self.assertEqual(claims["paths"], {"prefixPaths": [], "objectPaths": [key]})
        self.assertNotIn("scope", claims)
        self.assertEqual(claims["exp"] - claims["iat"], 120)
        expected_expiry = datetime.fromtimestamp(claims["exp"], timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertEqual(credentials["expires_at"], expected_expiry)
        self.assertEqual(credentials["access_key_id"], SETTINGS.parent_access_key_id)
        self.assertEqual(credentials["secret_access_key"], hashlib.sha256(signed).hexdigest())

    async def test_authentication_failure_takes_precedence_over_body_errors(self):
        for headers in ({}, {"Authorization": "Bearer wrong"}, list(AUTH.items()) * 2):
            with self.subTest(headers_present=bool(headers)):
                response = await self.client.post(ISSUE_PATH, content=b"invalid", headers=headers)
                self.assert_error(response, 401, "SERVICE_AUTHENTICATION_FAILED")
                self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")

    async def test_extra_fields_do_not_change_scope_or_get_echoed(self):
        for field in ("bucket", "object_key", "ttl", "actions"):
            with self.subTest(field=field):
                response = await self.client.post(
                    ISSUE_PATH, json={**REQUEST, field: "PRIVATE-MARKER"}, headers=AUTH,
                )
                self.assert_error(response, 400, "INVALID_CREDENTIAL_REQUEST")
                self.assertNotIn("PRIVATE-MARKER", response.text)

    async def test_missing_or_invalid_values_report_only_known_fields(self):
        invalid_values = {
            "store_id": "not-a-uuid",
            "asset_id": REQUEST["asset_id"].replace("-", ""),
            "content_type": "image/webp",
            "purpose": "delete",
        }
        for field, value in invalid_values.items():
            with self.subTest(field=field):
                invalid = await self.client.post(
                    ISSUE_PATH, json={**REQUEST, field: value}, headers=AUTH,
                )
                self.assert_error(invalid, 400, "INVALID_CREDENTIAL_REQUEST", (field,))
                missing = await self.client.post(
                    ISSUE_PATH, json={name: val for name, val in REQUEST.items() if name != field}, headers=AUTH,
                )
                self.assert_error(missing, 400, "INVALID_CREDENTIAL_REQUEST", (field,))

    async def test_duplicate_malformed_and_oversize_bodies_are_rejected(self):
        for body in (b'{"purpose":"upload","purpose":"relay_read"}', b"{", b" " * (MAX_REQUEST_BYTES + 1)):
            response = await self.client.post(
                ISSUE_PATH, content=body, headers={**AUTH, "Content-Type": "application/json"},
            )
            self.assert_error(response, 400, "INVALID_CREDENTIAL_REQUEST")

    async def test_query_parameters_and_wrong_media_type_are_rejected(self):
        with_query = await self.client.post(
            ISSUE_PATH, params={"bucket": "PRIVATE-MARKER"}, json=REQUEST, headers=AUTH,
        )
        self.assert_error(with_query, 400, "INVALID_CREDENTIAL_REQUEST")
        self.assertNotIn("PRIVATE-MARKER", with_query.text)
        wrong_media_type = await self.client.post(
            ISSUE_PATH, data=REQUEST, headers=AUTH,
        )
        self.assert_error(wrong_media_type, 400, "INVALID_CREDENTIAL_REQUEST")

    async def test_upload_request_is_denied_before_signing(self):
        with patch("infrastructure.cloudflare.r2_issuer.app.jwt.encode") as signer:
            response = await self.client.post(ISSUE_PATH, json={**REQUEST, "purpose": "upload"}, headers=AUTH)
        self.assert_error(response, 403, "CREDENTIAL_SCOPE_FORBIDDEN", ("purpose",))
        signer.assert_not_called()

    async def test_signer_failure_returns_redacted_503(self):
        with patch("infrastructure.cloudflare.r2_issuer.app.jwt.encode", side_effect=RuntimeError("PRIVATE-MARKER")):
            response = await self.client.post(ISSUE_PATH, json=REQUEST, headers=AUTH)
        self.assert_error(response, 503, "CREDENTIAL_ISSUANCE_UNAVAILABLE")
        self.assertNotIn("PRIVATE-MARKER", response.text)

    async def test_wrong_method_and_docs_are_not_enabled(self):
        for path, status in ((ISSUE_PATH, 405), (ISSUE_PATH + "/", 404), ("/docs", 404), ("/openapi.json", 404)):
            response = await self.client.get(path, headers=AUTH)
            self.assertEqual(response.status_code, status)
            self.assertEqual(response.headers["Cache-Control"], "no-store")


class IssuerSettingsTests(unittest.TestCase):
    def test_environment_loads_the_development_signer(self):
        settings_env = {
            "R2_ISSUER_ACCOUNT_ID": SETTINGS.account_id,
            "R2_ISSUER_PARENT_ACCESS_KEY_ID": SETTINGS.parent_access_key_id,
            "R2_ISSUER_PARENT_SECRET_ACCESS_KEY": SETTINGS.parent_secret_access_key,
            "R2_ISSUER_SERVICE_BEARER": SETTINGS.service_bearer,
        }
        with patch.dict(os.environ, settings_env, clear=True):
            self.assertEqual(IssuerSettings.from_environment(), SETTINGS)

    def test_missing_configuration_fails_at_startup(self):
        with patch.dict(os.environ, {}, clear=True), self.assertRaisesRegex(RuntimeError, "R2_ISSUER_ACCOUNT_ID"):
            create_app()

    def test_settings_repr_omits_credentials(self):
        for secret in (SETTINGS.parent_access_key_id, SETTINGS.parent_secret_access_key, SETTINGS.service_bearer):
            self.assertNotIn(secret, repr(SETTINGS))
