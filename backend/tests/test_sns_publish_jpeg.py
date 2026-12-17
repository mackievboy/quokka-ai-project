"""Unit and R2 storage tests for the independent Backend JPEG/R2 publish-asset layer.

Covers ONLY Vincent's Backend JPEG/R2 boundary (zero approval/prepare/migration coupling):
- PNG/JPEG verification (SHA-256, 8,000,000B, 4:5..1.91:1, sRGB RGB, EXIF orientation 1, no crop/pad/upscale)
- Base64 pre/post decode bounds & configurable LLMPublishJPEGClient
- PublishAssetBinding, PublishAssetArtifact, PublishAssetRepository, PublishAssetStoreService
- R2PrivateStore.ensure() conditional PUT (If-None-Match: *), 412 matching bytes vs 412 corrupted bytes
- Mid-read asset revocation / access-recheck byte discard
- SNSPublishR2WriteIssuerClient & load_publish_jpeg_r2_settings Fail-Closed validation
"""

from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import hashlib
from io import BytesIO
import json
from pathlib import Path
import subprocess
import tempfile
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import httpx
from PIL import Image, ImageCms

from app.core.config import ConfigurationError
from app.services.ad_execution import ExecutionError
from app.services.sns_publication import PublicationError
from app.services.sns_publish_asset_store import (
    PublishAssetArtifact,
    PublishAssetBinding,
    PublishAssetRepository,
    PublishAssetStoreService,
    SNSPublishR2WriteIssuerClient,
    load_publish_jpeg_r2_settings,
)
from app.services.sns_publish_jpeg import (
    LLMPublishJPEGClient,
    LocalPillowPublishJPEGClient,
    MAX_BASE64_CHARS,
    MAX_PUBLISH_JPEG_BYTES,
    PublishJPEGError,
    PublishJPEGProcessor,
    decode_base64_jpeg_payload,
    inspect_source_png,
    verify_publish_jpeg_bytes,
)
from app.services.storage import R2PrivateStore, WriteCredentials

ENDPOINT = "https://" + ("0" * 32) + ".r2.cloudflarestorage.com"
PUBLISH_BUCKET = "quokka-dev-sns-publish-jpegs"


def _streaming_transport(handler):
    class _AsyncStream(httpx.AsyncByteStream):
        def __init__(self, body: bytes):
            self._body = body

        async def __aiter__(self):
            yield self._body

    def _wrapped(request: httpx.Request) -> httpx.Response:
        response = handler(request)
        return httpx.Response(
            response.status_code,
            headers=response.headers,
            stream=_AsyncStream(response.content),
        )

    return httpx.MockTransport(_wrapped)


def make_png(width: int, height: int, *, mode: str = "RGBA", color=(220, 80, 40, 200)) -> bytes:
    image = Image.new(mode, (width, height), color)
    buf = BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def make_jpeg(
    width: int,
    height: int,
    *,
    exif_orientation: int | None = None,
    mode: str = "RGB",
    quality: int = 85,
) -> bytes:
    image = Image.new(mode, (width, height), (180, 90, 40) if mode == "RGB" else 128)
    buf = BytesIO()
    kwargs: dict[str, object] = {"format": "JPEG", "quality": quality}
    if exif_orientation is not None:
        exif = image.getexif()
        exif[274] = exif_orientation
        kwargs["exif"] = exif.tobytes()
    image.save(buf, **kwargs)
    return buf.getvalue()


class InMemoryPublishAssetDB:
    """Minimal PublishAssetDBSession implementation for unit testing PublishAssetRepository."""

    def __init__(self) -> None:
        self.rows: dict[UUID, dict] = {}
        self.now = datetime.now(timezone.utc)

    def transaction(self, actor: UUID, store_id: UUID, *, readonly: bool = False):
        db = self

        class _Tx:
            async def __aenter__(self_tx):
                return _FakeAssetConn(db)

            async def __aexit__(self_tx, exc_type, exc, tb):
                return False

        return _Tx()


class _FakeAssetConn:
    def __init__(self, db: InMemoryPublishAssetDB) -> None:
        self.db = db

    async def execute(self, sql: str, *args):
        if "UPDATE sns_publish.publish_assets SET revoked_at" in sql:
            row = self.db.rows.get(args[0])
            if row and row["revoked_at"] is None:
                row["revoked_at"] = self.db.now

    async def fetchval(self, sql: str, *args):
        if "SELECT clock_timestamp()" in sql:
            return self.db.now
        raise AssertionError(f"Unexpected fetchval: {sql}")

    async def fetchrow(self, sql: str, *args):
        if "FROM sns_publish.publish_assets" in sql and "WHERE id=$1 AND store_id=$2" in sql:
            asset_id, store_id, asset_sha = args
            row = self.db.rows.get(asset_id)
            if (
                row
                and row["store_id"] == store_id
                and row["asset_sha256"] == asset_sha
                and row["stored_at"] is not None
                and row["revoked_at"] is None
            ):
                return dict(row)
            return None
        if "FROM sns_publish.publish_assets" in sql and "stored_at IS NOT NULL" in sql:
            store_id, job_id, rev, att, src_sha = args
            for row in self.db.rows.values():
                if (
                    row["store_id"] == store_id
                    and row["job_id"] == job_id
                    and row["revision"] == rev
                    and row["sns_attempt"] == att
                    and row["source_png_sha256"] == src_sha
                    and row["stored_at"] is not None
                    and row["revoked_at"] is None
                ):
                    return dict(row)
            return None
        if "FROM sns_publish.publish_assets" in sql and "FOR UPDATE" in sql:
            store_id, job_id, rev, att, src_sha = args
            for row in self.db.rows.values():
                if (
                    row["store_id"] == store_id
                    and row["job_id"] == job_id
                    and row["revision"] == rev
                    and row["sns_attempt"] == att
                    and row["source_png_sha256"] == src_sha
                    and row["revoked_at"] is None
                ):
                    return dict(row)
            return None
        if "INSERT INTO sns_publish.publish_assets" in sql:
            (
                asset_id, store_id, job_id, rev, att, src_sha, asset_sha,
                ctype, byte_len, width, height, expires_at, created_by,
            ) = args
            row = {
                "id": asset_id,
                "store_id": store_id,
                "job_id": job_id,
                "revision": rev,
                "sns_attempt": att,
                "source_png_sha256": src_sha,
                "asset_sha256": asset_sha,
                "object_key": f"stores/{store_id}/publish-jpegs/{asset_id}/{asset_sha}.jpg",
                "content_type": ctype,
                "byte_length": byte_len,
                "width": width,
                "height": height,
                "reservation_expires_at": expires_at,
                "stored_at": None,
                "state": "pending",
                "revoked_at": None,
                "created_by": created_by,
                "created_at": self.db.now,
                "updated_at": self.db.now,
            }
            self.db.rows[asset_id] = row
            return dict(row)
        if "UPDATE sns_publish.publish_assets" in sql and "SET stored_at=" in sql:
            asset_id, store_id, asset_sha = args
            row = self.db.rows.get(asset_id)
            if (
                row
                and row["store_id"] == store_id
                and row["asset_sha256"] == asset_sha
                and row["stored_at"] is None
                and row["revoked_at"] is None
            ):
                row["stored_at"] = self.db.now
                row["state"] = "completed"
                row["updated_at"] = self.db.now
                return dict(row)
            return None
        raise AssertionError(f"Unexpected fetchrow: {sql}")


class PublishJPEGValidationAndAdapterTests(IsolatedAsyncioTestCase):
    async def test_llm_json_base64_adapter_and_backend_reverification(self) -> None:
        png = make_png(1080, 1080, mode="RGBA")
        png_sha = hashlib.sha256(png).hexdigest()
        good_jpeg = make_jpeg(1080, 1080)
        expected_jpeg_sha = hashlib.sha256(good_jpeg).hexdigest()
        captured = []

        def handler(request: httpx.Request) -> httpx.Response:
            captured.append(request)
            self.assertEqual(request.url.path, "/configurable/v1/convert-jpeg")
            self.assertEqual(request.headers["authorization"], "Bearer " + "t" * 32)
            req = json.loads(request.content)
            self.assertEqual(set(req),{'png_base64','expected_png_sha256'})
            self.assertEqual(req["expected_png_sha256"], png_sha)
            self.assertEqual(base64.b64decode(req["png_base64"], validate=True), png)
            return httpx.Response(
                200,
                json={
                    "content_type": "image/jpeg",
                    "jpeg_base64": base64.b64encode(good_jpeg).decode("ascii"),
                    "sha256": "0" * 64,  # Must be ignored; Backend computes SHA-256 itself.
                    "jpeg_sha256":expected_jpeg_sha,"source_png_sha256":png_sha,
                    "byte_length":len(good_jpeg),"width":1080,"height":1080,
                },
            )

        client = LLMPublishJPEGClient(
            "https://llm-internal.example.invalid",
            convert_path="/configurable/v1/convert-jpeg",
            token_provider=AsyncMock(return_value="t" * 32),
            transport=_streaming_transport(handler),
        )
        processor = PublishJPEGProcessor(client, concurrency=1)
        converted = await processor.convert(png, expected_png_sha256=png_sha)
        self.assertEqual(len(captured), 1)
        self.assertEqual(converted.asset_sha256, expected_jpeg_sha)
        self.assertEqual((converted.width, converted.height), (1080, 1080))
        self.assertEqual(converted.byte_length, len(good_jpeg))

    async def test_llm_adapter_rejects_upscale_crop_exif_grayscale_truncated_and_non_jpeg(self) -> None:
        png = make_png(800, 1000, mode="RGB", color=(50, 100, 150))  # exact 4:5
        png_sha = hashlib.sha256(png).hexdigest()
        bad_jpegs = [
            ("upscaled", make_jpeg(1600, 2000)),
            ("cropped_ratio_changed", make_jpeg(800, 800)),
            ("exif_rotated_6", make_jpeg(800, 1000, exif_orientation=6)),
            ("grayscale_non_rgb", make_jpeg(800, 1000, mode="L")),
            ("truncated_no_eoi", make_jpeg(800, 1000)[:-2]),
            ("png_masquerading_as_jpeg", png),
        ]
        for label, bad_bytes in bad_jpegs:
            with self.subTest(label=label):
                def handler(_req, b=bad_bytes):
                    return httpx.Response(
                        200,
                        json={
                            "content_type": "image/jpeg",
                            "jpeg_base64": base64.b64encode(b).decode("ascii"),
                            "jpeg_sha256":hashlib.sha256(b).hexdigest(),"source_png_sha256":png_sha,
                            "byte_length":len(b),"width":800,"height":1000,
                        },
                    )

                client = LLMPublishJPEGClient(
                    "https://llm-internal.example.invalid",
                    convert_path="/configurable/convert",
                    token_provider=AsyncMock(return_value="t" * 32),
                    transport=_streaming_transport(handler),
                )
                processor = PublishJPEGProcessor(client, concurrency=1)
                with self.assertRaises(PublishJPEGError) as ctx:
                    await processor.convert(png, expected_png_sha256=png_sha)
                self.assertEqual(ctx.exception.code, "PUBLISH_IMAGE_UNSUPPORTED")

    def test_base64_bounds_ratio_limits_non_srgb_icc_and_env_fail_closed(self) -> None:
        for bad_payload in (
            {"jpeg_base64": "not valid base64!!!"},
            {"jpeg_base64": "A" * (MAX_BASE64_CHARS + 4)},
            {"jpeg_base64": "AAAA\nAAAA"},
            {"content_type": "image/png", "jpeg_base64": "AAAA"},
            "not-a-dict",
        ):
            with self.assertRaises(PublishJPEGError) as ctx:
                decode_base64_jpeg_payload(bad_payload)
            self.assertEqual(ctx.exception.code, "PUBLISH_IMAGE_UNSUPPORTED")

        # Exact ratio boundaries: 4:5 (800x1000) & 1.91:1 (1910x1000) pass; outside rejected.
        for dims in ((800, 1000), (1910, 1000)):
            p = make_png(*dims, mode="RGB", color=(10, 20, 30))
            info = inspect_source_png(p, expected_png_sha256=hashlib.sha256(p).hexdigest())
            self.assertEqual((info.width, info.height), dims)
        for dims in ((799, 1000), (300, 1000), (1911, 1000), (2000, 1000)):
            p = make_png(*dims, mode="RGB", color=(10, 20, 30))
            with self.assertRaises(PublishJPEGError) as ctx:
                inspect_source_png(p, expected_png_sha256=hashlib.sha256(p).hexdigest())
            self.assertEqual(ctx.exception.code, "PUBLISH_IMAGE_UNSUPPORTED")

        # Non-sRGB ICC profile (XYZ) fails closed.
        xyz_profile = ImageCms.createProfile("XYZ")
        img = Image.new("RGB", (400, 400), (20, 40, 60))
        buf = BytesIO()
        img.save(buf, format="JPEG", icc_profile=ImageCms.ImageCmsProfile(xyz_profile).tobytes())
        with self.assertRaises(PublishJPEGError) as ctx:
            verify_publish_jpeg_bytes(buf.getvalue(), source_width=400, source_height=400)
        self.assertEqual(ctx.exception.code, "PUBLISH_IMAGE_UNSUPPORTED")

        # Missing env fails closed (never hardcodes a convert path).
        with self.assertRaises(PublicationError):
            LLMPublishJPEGClient.from_env(token_provider=AsyncMock(return_value="t" * 32), environ={})


class PublishAssetStoreAndR2Tests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.now = datetime.now(timezone.utc)
        self.actor = uuid4()
        self.store = uuid4()
        self.job = uuid4()
        self.png_bytes = make_png(1080, 1080, mode="RGBA")
        self.png_sha = hashlib.sha256(self.png_bytes).hexdigest()

        self.r2_objects: dict[str, bytes] = {}
        self.r2_puts: list[str] = []
        self.force_r2_412_with_bytes: bytes | None = None

        def r2_handler(request: httpx.Request) -> httpx.Response:
            prefix = f"/{PUBLISH_BUCKET}/"
            self.assertTrue(request.url.path.startswith(prefix))
            key = request.url.path[len(prefix):]
            if request.method == "GET":
                if key not in self.r2_objects:
                    return httpx.Response(404)
                return httpx.Response(200, content=self.r2_objects[key], headers={"content-type": "image/jpeg"})
            if request.method == "PUT":
                self.assertEqual(request.headers.get("if-none-match"), "*")
                self.r2_puts.append(key)
                if self.force_r2_412_with_bytes is not None:
                    self.r2_objects[key] = self.force_r2_412_with_bytes
                    return httpx.Response(412)
                if key in self.r2_objects:
                    return httpx.Response(412)
                self.r2_objects[key] = request.content
                return httpx.Response(200)
            return httpx.Response(405)

        async def issue_creds(key: str, _remaining: float) -> WriteCredentials:
            return WriteCredentials(
                object_key=key,
                access_key_id="testaccesskey1234",
                secret_access_key="testsecretkey1234567890abcdef",
                session_token="testsessiontoken1234567890",
                expires_at=self.now + timedelta(seconds=120),
            )

        self.storage = R2PrivateStore(
            ENDPOINT,
            PUBLISH_BUCKET,
            issue_creds,
            max_bytes=MAX_PUBLISH_JPEG_BYTES,
            transport=httpx.MockTransport(r2_handler),
            clock=lambda: self.now,
        )
        await self.enterAsyncContext(self.storage)

        self.db = InMemoryPublishAssetDB()
        self.db.now = self.now
        self.repo = PublishAssetRepository(self.db)
        self.processor = PublishJPEGProcessor(LocalPillowPublishJPEGClient(), concurrency=2)
        self.service = PublishAssetStoreService(
            repository=self.repo,
            publish_storage=self.storage,
            processor=self.processor,
            clock=lambda: self.now,
        )

    def test_binding_and_artifact_key_and_integrity_checks(self) -> None:
        jpeg = make_jpeg(600, 600)
        sha = hashlib.sha256(jpeg).hexdigest()
        asset_id = uuid4()
        binding = PublishAssetBinding(self.store, asset_id, sha)
        artifact = PublishAssetArtifact(len(jpeg), sha)
        self.assertEqual(
            artifact.object_key(binding),
            f"stores/{self.store}/publish-jpegs/{asset_id}/{sha}.jpg",
        )
        artifact.verify(jpeg, "image/jpeg")

        # Mismatched binding SHA or corrupted bytes rejected.
        with self.assertRaises(ExecutionError):
            artifact.object_key(PublishAssetBinding(self.store, asset_id, "f" * 64))
        with self.assertRaises(ExecutionError):
            artifact.verify(jpeg[:-2] + b"\x00\x00", "image/jpeg")

    async def test_ensure_publish_asset_idempotent_and_read_post_io_revocation_discards(self) -> None:
        record1, replayed1 = await self.service.ensure_publish_asset(
            actor=self.actor,
            store_id=self.store,
            job_id=self.job,
            revision=1,
            sns_attempt=1,
            png_bytes=self.png_bytes,
            expected_png_sha256=self.png_sha,
        )
        self.assertFalse(replayed1)
        self.assertEqual(len(self.r2_puts), 1)
        dto = record1.to_api_dict(caption_sha256="c" * 64)
        self.assertEqual(dto["id"], str(record1.id))
        self.assertEqual(dto["caption_sha256"], "c" * 64)
        self.assertEqual(dto["preview_uri"], f"/owner/stores/{self.store}/ad-jobs/{self.job}/instagram/publish-asset/content")

        # Replay returns same record without extra PUT.
        record2, replayed2 = await self.service.ensure_publish_asset(
            actor=self.actor,
            store_id=self.store,
            job_id=self.job,
            revision=1,
            sns_attempt=1,
            png_bytes=self.png_bytes,
            expected_png_sha256=self.png_sha,
        )
        self.assertTrue(replayed2)
        self.assertEqual(record2.id, record1.id)
        self.assertEqual(len(self.r2_puts), 1)

        # Verified preview read succeeds.
        body = await self.service.read_verified_jpeg(
            actor=self.actor,
            store_id=self.store,
            job_id=self.job,
            revision=1,
            sns_attempt=1,
            source_png_sha256=self.png_sha,
            recheck_access=AsyncMock(return_value=True),
        )
        self.assertEqual(hashlib.sha256(body).hexdigest(), record1.asset_sha256)

        # Mid-read access revocation discards bytes and raises PUBLICATION_NOT_FOUND.
        with self.assertRaises(PublicationError) as ctx:
            await self.service.read_verified_jpeg(
                actor=self.actor,
                store_id=self.store,
                job_id=self.job,
                revision=1,
                sns_attempt=1,
                source_png_sha256=self.png_sha,
                recheck_access=AsyncMock(return_value=False),
            )
        self.assertEqual(ctx.exception.code, "PUBLICATION_NOT_FOUND")

    async def test_r2_412_matching_bytes_succeeds_and_corrupted_bytes_rejected(self) -> None:
        expected = await self.processor.convert(self.png_bytes, expected_png_sha256=self.png_sha)

        # 1. 412 where existing object bytes match exact JPEG -> authenticated GET verifies and succeeds.
        self.force_r2_412_with_bytes = expected.body
        rec_ok, replayed = await self.service.ensure_publish_asset(
            actor=self.actor,
            store_id=self.store,
            job_id=self.job,
            revision=1,
            sns_attempt=1,
            png_bytes=self.png_bytes,
            expected_png_sha256=self.png_sha,
        )
        self.assertFalse(replayed)
        self.assertEqual(rec_ok.asset_sha256, expected.asset_sha256)
        self.assertIsNotNone(rec_ok.stored_at)

        # 2. 412 where existing object bytes are corrupted -> rejected and DB row stays uncompleted!
        self.db.rows.clear()
        self.r2_objects.clear()
        self.force_r2_412_with_bytes = b"\xff\xd8\xff" + b"CORRUPTED" + b"\xff\xd9"
        with self.assertRaises(PublicationError) as ctx:
            await self.service.ensure_publish_asset(
                actor=self.actor,
                store_id=self.store,
                job_id=self.job,
                revision=1,
                sns_attempt=1,
                png_bytes=self.png_bytes,
                expected_png_sha256=self.png_sha,
            )
        self.assertEqual(ctx.exception.code, "PUBLICATION_UNAVAILABLE")
        only_row = next(iter(self.db.rows.values()))
        self.assertIsNone(only_row["stored_at"])

    async def test_env_settings_fail_closed_and_r2_write_issuer_client(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            cert, key = tmp / "ca.crt", tmp / "ca.key"
            subprocess.run(
                ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-keyout", str(key),
                 "-out", str(cert), "-days", "1", "-nodes", "-subj", "/CN=localhost"],
                check=True,
                capture_output=True,
            )
            valid_env = {
                "LLM_PUBLISH_JPEG_ORIGIN": "https://llm.internal.example",
                "LLM_PUBLISH_JPEG_CONVERT_PATH": "/configurable/convert-jpeg",
                "LLM_SERVICE_TOKEN": "s" * 32,
                "LLM_PUBLISH_JPEG_CA_FILE": str(cert),
                "SNS_PUBLISH_R2_ENDPOINT": ENDPOINT,
                "SNS_PUBLISH_R2_BUCKET": PUBLISH_BUCKET,
                "SNS_PUBLISH_R2_ISSUER_URL": "https://issuer.internal.example/internal/r2/publish-credentials",
                "SNS_PUBLISH_R2_ISSUER_CA_CERT": str(cert),
                "SNS_PUBLISH_R2_ISSUER_SERVICE_BEARER": "issuer-bearer-secret-123456",
            }
            settings = load_publish_jpeg_r2_settings(environ=valid_env)
            self.assertEqual(settings.llm_jpeg_convert_path, "/configurable/convert-jpeg")

            # Missing any required key fails closed.
            for missing in list(valid_env):
                broken = {k: v for k, v in valid_env.items() if k != missing}
                with self.assertRaises(ConfigurationError):
                    load_publish_jpeg_r2_settings(environ=broken)

            # Shared thumbnail bucket rejected.
            with self.assertRaises(ConfigurationError):
                load_publish_jpeg_r2_settings(environ={**valid_env, "SNS_PUBLISH_R2_BUCKET": "quokka-dev-store-thumbnails"})

            # R2 Write Issuer validates object_key match and rejects mismatches.
            target_key = f"stores/{self.store}/publish-jpegs/{uuid4()}/{'a' * 64}.jpg"

            def issuer_handler(req: httpx.Request) -> httpx.Response:
                self.assertEqual(req.headers["authorization"], "Bearer " + settings.publish_r2_issuer.service_bearer)
                return httpx.Response(
                    200,
                    json={
                        "object_key": target_key,
                        "access_key_id": "TEST_ACCESS_KEY_1234",
                        "secret_access_key": "test_secret_access_key_123456",
                        "session_token": "test_session_token_123456",
                        "expires_at": (self.now + timedelta(seconds=90)).isoformat(),
                    },
                )

            async with SNSPublishR2WriteIssuerClient(
                settings.publish_r2_issuer,
                bucket=settings.publish_r2_bucket,
                transport=httpx.MockTransport(issuer_handler),
                clock=lambda: self.now,
            ) as issuer:
                creds = await issuer(target_key, 5.0)
                self.assertEqual(creds.object_key, target_key)
                with self.assertRaises(PublicationError):
                    await issuer("stores/other/key.jpg", 5.0)

    def test_dimension_4096_and_12mp_pixel_limits(self) -> None:
        # 4096 x 2929 = 11,997,184 px (ratio ~1.398) passes
        ok_png = make_png(4096, 2929, mode="RGB", color=(10, 20, 30))
        info = inspect_source_png(ok_png, expected_png_sha256=hashlib.sha256(ok_png).hexdigest())
        self.assertEqual((info.width, info.height), (4096, 2929))

        # 4097px wide exceeds MAX_PUBLISH_JPEG_DIMENSION (4096)
        too_wide_png = make_png(4097, 2928, mode="RGB", color=(10, 20, 30))
        with self.assertRaises(PublishJPEGError) as ctx_w:
            inspect_source_png(too_wide_png, expected_png_sha256=hashlib.sha256(too_wide_png).hexdigest())
        self.assertEqual(ctx_w.exception.code, "PUBLISH_IMAGE_UNSUPPORTED")

        # 3500 x 3500 = 12,250,000 px exceeds 12MP
        too_many_px_png = make_png(3500, 3500, mode="RGB", color=(10, 20, 30))
        with self.assertRaises(PublishJPEGError) as ctx_px:
            inspect_source_png(too_many_px_png, expected_png_sha256=hashlib.sha256(too_many_px_png).hexdigest())
        self.assertEqual(ctx_px.exception.code, "PUBLISH_IMAGE_UNSUPPORTED")

        too_wide_jpeg = make_jpeg(4097, 2928, quality=50)
        with self.assertRaises(PublishJPEGError) as ctx_jw:
            verify_publish_jpeg_bytes(too_wide_jpeg, source_width=4097, source_height=2928)
        self.assertEqual(ctx_jw.exception.code, "PUBLISH_IMAGE_UNSUPPORTED")

        too_many_px_jpeg = make_jpeg(3500, 3500, quality=50)
        with self.assertRaises(PublishJPEGError) as ctx_jpx:
            verify_publish_jpeg_bytes(too_many_px_jpeg, source_width=3500, source_height=3500)
        self.assertEqual(ctx_jpx.exception.code, "PUBLISH_IMAGE_UNSUPPORTED")

    async def test_llm_redirect_timeout_and_oversized_response_fail_closed(self) -> None:
        png = make_png(400, 400, mode="RGB", color=(10, 20, 30))
        png_sha = hashlib.sha256(png).hexdigest()

        # 1. Redirect (302) must not be followed
        calls = 0
        def redirect_handler(_req):
            nonlocal calls
            calls += 1
            return httpx.Response(302, headers={"location": "https://attacker.example/evil"})

        c_redir = LLMPublishJPEGClient(
            "https://llm-internal.example.invalid",
            convert_path="/configurable/convert",
            token_provider=AsyncMock(return_value="t" * 32),
            transport=_streaming_transport(redirect_handler),
        )
        with self.assertRaises(PublishJPEGError) as ctx_r:
            await c_redir.convert_png_to_jpeg(png, source_png_sha256=png_sha)
        self.assertEqual(ctx_r.exception.code, "PUBLICATION_UNAVAILABLE")
        self.assertEqual(calls, 1)

        # 2. Timeout must fail closed without retry
        t_calls = 0
        def timeout_handler(_req):
            nonlocal t_calls
            t_calls += 1
            raise httpx.ReadTimeout("simulated timeout")

        c_to = LLMPublishJPEGClient(
            "https://llm-internal.example.invalid",
            convert_path="/configurable/convert",
            token_provider=AsyncMock(return_value="t" * 32),
            transport=httpx.MockTransport(timeout_handler),
        )
        with self.assertRaises(PublishJPEGError) as ctx_t:
            await c_to.convert_png_to_jpeg(png, source_png_sha256=png_sha)
        self.assertEqual(ctx_t.exception.code, "PUBLICATION_UNAVAILABLE")
        self.assertEqual(t_calls, 1)

        # 3. Oversized JSON response rejected before full decode
        big_body = b'{"content_type":"image/jpeg","jpeg_base64":"' + (b"A" * 11_000_050) + b'"}'
        def big_handler(_req):
            return httpx.Response(200, content=big_body, headers={"content-type": "application/json"})

        c_big = LLMPublishJPEGClient(
            "https://llm-internal.example.invalid",
            convert_path="/configurable/convert",
            token_provider=AsyncMock(return_value="t" * 32),
            transport=_streaming_transport(big_handler),
        )
        with self.assertRaises(PublishJPEGError) as ctx_b:
            await c_big.convert_png_to_jpeg(png, source_png_sha256=png_sha)
        self.assertEqual(ctx_b.exception.code, "PUBLICATION_UNAVAILABLE")

    async def test_r2_lost_put_response_resolved_by_get_without_reput(self) -> None:
        r2_objects: dict[str, bytes] = {}
        put_count = 0
        get_count = 0

        def lost_put_handler(request: httpx.Request) -> httpx.Response:
            nonlocal put_count, get_count
            key = request.url.path[len(f"/{PUBLISH_BUCKET}/"):]
            if request.method == "GET":
                get_count += 1
                if key not in r2_objects:
                    return httpx.Response(404)
                return httpx.Response(200, content=r2_objects[key], headers={"content-type": "image/jpeg"})
            if request.method == "PUT":
                put_count += 1
                # Server actually stored the object, but the HTTP reply was lost.
                r2_objects[key] = request.content
                raise httpx.ReadTimeout("lost PUT reply")
            return httpx.Response(405)

        async def issue_creds(key: str, _remaining: float) -> WriteCredentials:
            return WriteCredentials(
                object_key=key,
                access_key_id="testaccesskey1234",
                secret_access_key="testsecretkey1234567890abcdef",
                session_token="testsessiontoken1234567890",
                expires_at=self.now + timedelta(seconds=120),
            )

        async with R2PrivateStore(
            ENDPOINT,
            PUBLISH_BUCKET,
            issue_creds,
            max_bytes=MAX_PUBLISH_JPEG_BYTES,
            transport=httpx.MockTransport(lost_put_handler),
            clock=lambda: self.now,
        ) as storage:
            svc = PublishAssetStoreService(
                repository=self.repo,
                publish_storage=storage,
                processor=self.processor,
                clock=lambda: self.now,
            )
            record, replayed = await svc.ensure_publish_asset(
                actor=self.actor,
                store_id=self.store,
                job_id=self.job,
                revision=1,
                sns_attempt=1,
                png_bytes=self.png_bytes,
                expected_png_sha256=self.png_sha,
            )
        self.assertFalse(replayed)
        self.assertEqual(put_count, 1)  # Must NEVER repeat PUT
        self.assertEqual(get_count, 2)  # Initial 404 GET + post-PUT verification GET
        self.assertIsNotNone(record.stored_at)

    async def test_concurrent_same_input_and_distinct_revision_attempt_source(self) -> None:
        import asyncio
        r1, r2 = await asyncio.gather(
            self.service.ensure_publish_asset(
                actor=self.actor,
                store_id=self.store,
                job_id=self.job,
                revision=1,
                sns_attempt=1,
                png_bytes=self.png_bytes,
                expected_png_sha256=self.png_sha,
            ),
            self.service.ensure_publish_asset(
                actor=self.actor,
                store_id=self.store,
                job_id=self.job,
                revision=1,
                sns_attempt=1,
                png_bytes=self.png_bytes,
                expected_png_sha256=self.png_sha,
            ),
        )
        self.assertEqual(r1[0].id, r2[0].id)
        self.assertEqual(len(self.db.rows), 1)
        self.assertEqual(len(self.r2_puts), 1)

        # Changing revision creates a new asset (does not reuse revision=1)
        rec_rev2, replayed_rev2 = await self.service.ensure_publish_asset(
            actor=self.actor,
            store_id=self.store,
            job_id=self.job,
            revision=2,
            sns_attempt=1,
            png_bytes=self.png_bytes,
            expected_png_sha256=self.png_sha,
        )
        self.assertFalse(replayed_rev2)
        self.assertNotEqual(rec_rev2.id, r1[0].id)

        # Changing sns_attempt creates a new asset
        rec_att2, replayed_att2 = await self.service.ensure_publish_asset(
            actor=self.actor,
            store_id=self.store,
            job_id=self.job,
            revision=1,
            sns_attempt=2,
            png_bytes=self.png_bytes,
            expected_png_sha256=self.png_sha,
        )
        self.assertFalse(replayed_att2)
        self.assertNotEqual(rec_att2.id, r1[0].id)

        # Changing source PNG creates a new asset
        other_png = make_png(1080, 1080, mode="RGBA", color=(10, 200, 30, 255))
        other_sha = hashlib.sha256(other_png).hexdigest()
        rec_src2, replayed_src2 = await self.service.ensure_publish_asset(
            actor=self.actor,
            store_id=self.store,
            job_id=self.job,
            revision=1,
            sns_attempt=1,
            png_bytes=other_png,
            expected_png_sha256=other_sha,
        )
        self.assertFalse(replayed_src2)
        self.assertNotEqual(rec_src2.id, r1[0].id)

    async def test_cancellation_propagates_from_processor(self) -> None:
        import asyncio
        started = asyncio.Event()
        gate = asyncio.Event()

        class _SlowClient:
            async def convert_png_to_jpeg(self, _png, *, source_png_sha256, max_bytes=MAX_PUBLISH_JPEG_BYTES):
                started.set()
                await gate.wait()
                return make_jpeg(400, 400)

        png = make_png(400, 400, mode="RGB", color=(10, 20, 30))
        sha = hashlib.sha256(png).hexdigest()
        proc = PublishJPEGProcessor(_SlowClient(), concurrency=1)
        task = asyncio.create_task(proc.convert(png, expected_png_sha256=sha))
        await started.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        gate.set()
        await proc.aclose()
