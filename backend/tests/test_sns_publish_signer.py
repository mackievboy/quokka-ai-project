"""Isolated unit tests for PR #117 R2PublishJpegSigner, concurrency bounds, and reuse integrity."""

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import jwt

from app.core.config import ConfigurationError
from app.services.sns_publication import PublicationError, PublicationItem
from app.services.sns_publish_asset_store import (
    PublishAssetRecord,
    PublishAssetStoreService,
    load_publish_jpeg_r2_settings,
)
from app.services.sns_publish_signer import (
    AUDIENCE,
    DEFAULT_BUCKET,
    ISSUER,
    PROOF_TTL_SECONDS,
    R2PublishJpegSigner,
    R2PublishJpegSignerSettings,
    SIGN_PATH,
    load_publish_jpeg_signer_settings,
    open_publish_jpeg_signer,
)

NOW = datetime.now(timezone.utc).replace(microsecond=0)
SECRET = "S" * 40


def _make_ca(tmp: Path) -> Path:
    cert, key = tmp / "ca.crt", tmp / "ca.key"
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-keyout", str(key),
         "-out", str(cert), "-days", "1", "-nodes", "-subj", "/CN=localhost"],
        check=True,
        capture_output=True,
    )
    return cert


def _make_item() -> PublicationItem:
    return PublicationItem(
        approval_id=uuid4(),
        store_id=uuid4(),
        job_id=uuid4(),
        revision=1,
        sns_attempt=1,
        asset_id=uuid4(),
        asset_sha256="a" * 64,
        source_png_sha256="b" * 64,
        input_snapshot_sha256="c" * 64,
    )


class PublishJpegSignerTests(IsolatedAsyncioTestCase):
    async def test_signer_matches_pr117_contract_and_redacts_secret(self):
        item = _make_item()
        expected_key = f"stores/{item.store_id}/publish-jpegs/{item.asset_id}/{item.asset_sha256}.jpg"
        expected_url = f"https://r2.example.invalid/{DEFAULT_BUCKET}/{expected_key}?X-Amz-Signature=deadbeef"
        expires = (NOW + timedelta(seconds=1800)).strftime("%Y-%m-%dT%H:%M:%SZ")
        seen = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["path"] = request.url.path
            seen["auth"] = request.headers["authorization"]
            seen["body"] = json.loads(request.content)
            return httpx.Response(200, json={**seen["body"], "get_url": expected_url, "expires_at": expires})

        with tempfile.TemporaryDirectory() as td:
            cert = _make_ca(Path(td))
            env = {
                "R2_PUBLISH_JPEG_ISSUER_URL": f"https://r2-issuer.internal{SIGN_PATH}",
                "R2_PUBLISH_JPEG_ISSUER_CA_CERT": str(cert),
                "R2_PUBLISH_JPEG_APPROVAL_SECRET": SECRET,
            }
            settings = load_publish_jpeg_signer_settings(environ=env)
            self.assertNotIn(SECRET, repr(settings))
            async with open_publish_jpeg_signer(
                settings,
                transport=httpx.MockTransport(handler),
                clock=lambda: NOW,
            ) as signer:
                url, exp_dt, sha = await signer(item)

        self.assertEqual(url, expected_url)
        self.assertEqual(sha, item.asset_sha256)
        self.assertEqual(exp_dt, NOW + timedelta(seconds=1800))
        self.assertEqual(seen["path"], SIGN_PATH)
        token = seen["auth"].removeprefix("Bearer ")
        claims = jwt.decode(
            token, SECRET, algorithms=["HS256"], issuer=ISSUER, audience=AUDIENCE,
            options={"require": ["iss", "aud", "iat", "exp", "approval_id", "store_id", "asset_id", "sha256"]},
        )
        self.assertEqual(claims["exp"] - claims["iat"], PROOF_TTL_SECONDS)
        self.assertEqual(claims["sha256"], item.asset_sha256)

    async def test_signer_rejects_mismatch_expired_bad_url_and_409(self):
        item = _make_item()
        expected_key = f"stores/{item.store_id}/publish-jpegs/{item.asset_id}/{item.asset_sha256}.jpg"
        good_url = f"https://r2.example.invalid/{DEFAULT_BUCKET}/{expected_key}?X-Amz-Signature=deadbeef"
        good_exp = (NOW + timedelta(seconds=600)).strftime("%Y-%m-%dT%H:%M:%SZ")
        base_body = {
            "approval_id": str(item.approval_id),
            "store_id": str(item.store_id),
            "asset_id": str(item.asset_id),
            "sha256": item.asset_sha256,
        }
        cases = [
            (409, {"error": {"code": "PUBLISH_JPEG_MISMATCH"}}, "INPUT_CHANGED"),
            (503, {"error": {"code": "CREDENTIAL_ISSUANCE_UNAVAILABLE"}}, "PUBLICATION_UNAVAILABLE"),
            (200, {**base_body, "sha256": "0" * 64, "get_url": good_url, "expires_at": good_exp}, "INPUT_CHANGED"),
            (200, {**base_body, "get_url": good_url, "expires_at": (NOW - timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ")}, "INPUT_CHANGED"),
            (200, {**base_body, "get_url": good_url.replace("https://", "http://"), "expires_at": good_exp}, "INPUT_CHANGED"),
            (200, {**base_body, "get_url": good_url + "#frag", "expires_at": good_exp}, "INPUT_CHANGED"),
            (200, {**base_body, "get_url": "https://r2.example.invalid/wrong/path.jpg?sig=1", "expires_at": good_exp}, "INPUT_CHANGED"),
            (200, {**base_body, "get_url": good_url, "expires_at": good_exp, "extra": "x"}, "INPUT_CHANGED"),
        ]
        with tempfile.TemporaryDirectory() as td:
            cert = _make_ca(Path(td))
            settings = R2PublishJpegSignerSettings(
                endpoint=f"https://r2-issuer.internal{SIGN_PATH}",
                ca_cert=cert,
                approval_secret=SECRET,
            )
            for status, payload, expected_code in cases:
                async with R2PublishJpegSigner(
                    settings,
                    transport=httpx.MockTransport(lambda _r, s=status, p=payload: httpx.Response(s, json=p)),
                    clock=lambda: NOW,
                ) as signer:
                    with self.assertRaises(PublicationError) as ctx:
                        await signer(item)
                    self.assertEqual(ctx.exception.code, expected_code)

    async def test_concurrency_settings_match_1_to_4_range(self):
        with tempfile.TemporaryDirectory() as td:
            cert = _make_ca(Path(td))
            base_env = {
                "LLM_PUBLISH_JPEG_ORIGIN": "https://llm.internal.example",
                "LLM_PUBLISH_JPEG_CONVERT_PATH": "/configured/path",
                "LLM_SERVICE_TOKEN": "llm-secret-token-value-1234567890",
                "LLM_PUBLISH_JPEG_CA_FILE": str(cert),
                "SNS_PUBLISH_R2_ENDPOINT": "https://" + ("0" * 32) + ".r2.cloudflarestorage.com",
                "SNS_PUBLISH_R2_BUCKET": "quokka-dev-sns-publish-jpegs",
                "SNS_PUBLISH_R2_ISSUER_URL": "https://issuer.internal.example/internal/r2/creds",
                "SNS_PUBLISH_R2_ISSUER_CA_CERT": str(cert),
                "SNS_PUBLISH_R2_ISSUER_SERVICE_BEARER": "issuer-secret-bearer-1234567890",
            }
            for ok in ("1", "2", "4"):
                loaded = load_publish_jpeg_r2_settings(environ={**base_env, "SNS_PUBLISH_JPEG_CONCURRENCY": ok})
                self.assertEqual(loaded.llm_jpeg_concurrency, int(ok))
            for bad in ("0", "5", "8"):
                with self.assertRaises(ConfigurationError):
                    load_publish_jpeg_r2_settings(environ={**base_env, "SNS_PUBLISH_JPEG_CONCURRENCY": bad})

    async def test_reuse_existing_asset_verifies_r2_bytes_and_access(self):
        actor, store_id, job_id, asset_id = uuid4(), uuid4(), uuid4(), uuid4()
        jpeg_bytes = b"\xff\xd8\xff\xe0" + b"x" * 20 + b"\xff\xd9"
        sha = hashlib.sha256(jpeg_bytes).hexdigest()
        record = PublishAssetRecord(
            id=asset_id, store_id=store_id, job_id=job_id, revision=1, sns_attempt=1,
            source_png_sha256="d" * 64, asset_sha256=sha,
            object_key=f"stores/{store_id}/publish-jpegs/{asset_id}/{sha}.jpg",
            content_type="image/jpeg", byte_length=len(jpeg_bytes),
            width=1080, height=1080, stored_at=NOW,
        )
        repo = SimpleNamespace(
            get_current=AsyncMock(return_value=record),
            verify_completed=AsyncMock(return_value=record),
        )
        storage = SimpleNamespace(fetch=AsyncMock(return_value=jpeg_bytes))
        processor = SimpleNamespace(convert=AsyncMock())
        svc = PublishAssetStoreService(repository=repo, publish_storage=storage, processor=processor)

        # Valid reuse: returns existing, re-verifies bytes without reconverting
        got, replayed = await svc.ensure_publish_asset(
            actor=actor, store_id=store_id, job_id=job_id, revision=1, sns_attempt=1,
            png_bytes=b"ignored", expected_png_sha256="d" * 64,
            recheck_access=AsyncMock(return_value=True),
        )
        self.assertTrue(replayed)
        self.assertEqual(got.id, asset_id)
        processor.convert.assert_not_called()
        storage.fetch.assert_awaited_once()
        repo.verify_completed.assert_awaited_once()

        # Corrupted R2 bytes -> Fail-Closed PUBLICATION_UNAVAILABLE
        storage.fetch = AsyncMock(return_value=b"\xff\xd8\xff\xe0" + b"Y" * 20 + b"\xff\xd9")
        with self.assertRaises(PublicationError) as ctx_corrupt:
            await svc.ensure_publish_asset(
                actor=actor, store_id=store_id, job_id=job_id, revision=1, sns_attempt=1,
                png_bytes=b"ignored", expected_png_sha256="d" * 64,
            )
        self.assertEqual(ctx_corrupt.exception.code, "PUBLICATION_UNAVAILABLE")

        # Revoked mid-read -> PUBLICATION_NOT_FOUND
        storage.fetch = AsyncMock(return_value=jpeg_bytes)
        repo.verify_completed = AsyncMock(return_value=None)
        with self.assertRaises(PublicationError) as ctx_revoked:
            await svc.ensure_publish_asset(
                actor=actor, store_id=store_id, job_id=job_id, revision=1, sns_attempt=1,
                png_bytes=b"ignored", expected_png_sha256="d" * 64,
            )
        self.assertEqual(ctx_revoked.exception.code, "PUBLICATION_NOT_FOUND")
