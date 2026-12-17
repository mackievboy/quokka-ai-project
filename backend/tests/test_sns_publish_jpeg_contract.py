"""Fake HTTPS TLS contract tests for LLMPublishJPEGClient + open_publish_jpeg_r2_components.

Strictly Backend-only: spawns a self-contained Fake HTTPS TLS FastAPI server with
a configurable convert path (/mock/v1/convert-publish-jpeg). Does NOT import or
depend on llm/ service code or approval/prepare layers.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
from io import BytesIO
from pathlib import Path
import socket
import ssl
import subprocess
import sys
import tempfile
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
from PIL import Image

from app.services.sns_publish_asset_store import (
    load_publish_jpeg_r2_settings,
    open_publish_jpeg_r2_components,
)
from app.services.sns_publish_jpeg import (
    LLMPublishJPEGClient,
    PublishJPEGError,
    PublishJPEGProcessor,
)
from test_sns_publish_jpeg import InMemoryPublishAssetDB, ENDPOINT, PUBLISH_BUCKET, make_png

SERVICE_TOKEN = "contract-test-jpeg-service-token-0123456789"
CONFIGURED_CONVERT_PATH = "/mock/v1/convert-publish-jpeg"


def _generate_self_signed_cert(directory: Path) -> tuple[Path, Path]:
    cert = directory / "server.crt"
    key = directory / "server.key"
    subprocess.run(
        [
            "openssl", "req", "-x509", "-newkey", "rsa:2048",
            "-keyout", str(key), "-out", str(cert),
            "-days", "1", "-nodes",
            "-subj", "/CN=localhost",
            "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1",
        ],
        check=True,
        capture_output=True,
    )
    return cert, key


class FakeHTTPSJpegContractTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.tmp = Path(self.tmpdir.name)
        self.cert, self.key = _generate_self_signed_cert(self.tmp)
        self.ssl_ctx = ssl.create_default_context(cafile=str(self.cert))

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]

        server_code = f"""
import base64, hashlib
from io import BytesIO
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from PIL import Image, ImageCms, ImageOps

TOKEN = {SERVICE_TOKEN!r}
CONVERT_PATH = {CONFIGURED_CONVERT_PATH!r}
SRGB = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
STATE = {{'force_504': False}}
fake_app = FastAPI()

@fake_app.get('/health')
async def health():
    return {{'status': 'ok'}}

@fake_app.post('/__test__/state')
async def set_state(request: Request):
    STATE.update(await request.json())
    return {{'ok': True}}

@fake_app.post(CONVERT_PATH)
async def convert_jpeg(request: Request):
    if request.headers.get('authorization') != 'Bearer ' + TOKEN:
        return JSONResponse({{'error': {{'code': 'UNAUTHORIZED'}}}}, status_code=401)
    if STATE.get('force_504'):
        return JSONResponse({{'error': {{'code': 'CONVERSION_TIMEOUT'}}}}, status_code=504)
    body = await request.json()
    raw = base64.b64decode(body['png_base64'].encode('ascii'), validate=True)
    if hashlib.sha256(raw).hexdigest() != body['expected_png_sha256']:
        return JSONResponse({{'error': {{'code': 'PUBLISH_IMAGE_UNSUPPORTED'}}}}, status_code=422)
    with Image.open(BytesIO(raw)) as img:
        img = ImageOps.exif_transpose(img)
        w, h = img.size
        if w * 5 < h * 4 or w * 100 > h * 191:
            return JSONResponse({{'error': {{'code': 'PUBLISH_IMAGE_UNSUPPORTED'}}}}, status_code=422)
        if img.mode == 'RGBA':
            bg = Image.new('RGB', (w, h), (255, 255, 255))
            bg.paste(img, mask=img.getchannel('A'))
            rgb = bg
        else:
            rgb = img.convert('RGB')
    out = BytesIO()
    rgb.save(out, format='JPEG', quality=88, optimize=True, progressive=False, icc_profile=SRGB)
    jpeg = out.getvalue()
    return {{
        'content_type': 'image/jpeg',
        'jpeg_base64': base64.b64encode(jpeg).decode('ascii'),
        'sha256': '0' * 64,  # Deliberately bogus so Backend proves server-side SHA-256 recomputation.
        'jpeg_sha256': hashlib.sha256(jpeg).hexdigest(),
        'source_png_sha256': hashlib.sha256(raw).hexdigest(),
        'byte_length': len(jpeg),
        'width': w,
        'height': h,
    }}

uvicorn.run(
    fake_app,
    host='127.0.0.1',
    port={self.port},
    ssl_certfile={str(self.cert)!r},
    ssl_keyfile={str(self.key)!r},
    log_level='warning',
)
"""
        runner = self.tmp / "fake_https_jpeg_server.py"
        runner.write_text(server_code, encoding="utf-8")

        self.proc = await asyncio.create_subprocess_exec(
            sys.executable, str(runner),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        self.origin = f"https://localhost:{self.port}"
        async with httpx.AsyncClient(verify=self.ssl_ctx, trust_env=False) as probe:
            for _ in range(100):
                if self.proc.returncode is not None:
                    err = (await self.proc.stderr.read()).decode("utf-8", errors="replace")
                    raise RuntimeError(f"Fake HTTPS server failed ({self.proc.returncode}): {err}")
                try:
                    if (await probe.get(f"{self.origin}/health", timeout=0.5)).status_code == 200:
                        break
                except Exception:
                    await asyncio.sleep(0.1)
            else:
                raise RuntimeError("Fake HTTPS server did not start in time")

    async def asyncTearDown(self) -> None:
        if getattr(self, "proc", None) is not None and self.proc.returncode is None:
            self.proc.terminate()
            try:
                await asyncio.wait_for(self.proc.wait(), timeout=5)
            except TimeoutError:
                self.proc.kill()
                await self.proc.wait()

    async def test_configurable_https_client_and_error_contracts(self) -> None:
        client = LLMPublishJPEGClient(
            self.origin,
            convert_path=CONFIGURED_CONVERT_PATH,
            token_provider=AsyncMock(return_value=SERVICE_TOKEN),
            ssl_context=self.ssl_ctx,
        )
        processor = PublishJPEGProcessor(client, concurrency=2)

        # 1. Valid RGBA PNG over TLS -> Backend recomputes exact SHA-256.
        png = make_png(1080, 1080, mode="RGBA")
        png_sha = hashlib.sha256(png).hexdigest()
        converted = await processor.convert(png, expected_png_sha256=png_sha)
        self.assertEqual((converted.width, converted.height), (1080, 1080))
        self.assertEqual(converted.asset_sha256, hashlib.sha256(converted.body).hexdigest())
        self.assertNotEqual(converted.asset_sha256, "0" * 64)

        # 2. Unsupported aspect ratio -> 422 PUBLISH_IMAGE_UNSUPPORTED.
        bad_png = make_png(300, 1000, mode="RGB", color=(10, 20, 30))
        with self.assertRaises(PublishJPEGError) as ctx_ratio:
            await client.convert_png_to_jpeg(bad_png, source_png_sha256=hashlib.sha256(bad_png).hexdigest())
        self.assertEqual(ctx_ratio.exception.code, "PUBLISH_IMAGE_UNSUPPORTED")

        # 3. Wrong Bearer token -> 401 -> Fail-Closed PUBLICATION_UNAVAILABLE.
        bad_auth = LLMPublishJPEGClient(
            self.origin,
            convert_path=CONFIGURED_CONVERT_PATH,
            token_provider=AsyncMock(return_value="w" * 32),
            ssl_context=self.ssl_ctx,
        )
        with self.assertRaises(PublishJPEGError) as ctx_auth:
            await bad_auth.convert_png_to_jpeg(png, source_png_sha256=png_sha)
        self.assertEqual(ctx_auth.exception.code, "PUBLICATION_UNAVAILABLE")

        # 4. Upstream 504 timeout -> Fail-Closed PUBLICATION_UNAVAILABLE.
        async with httpx.AsyncClient(verify=self.ssl_ctx, trust_env=False) as ctrl:
            await ctrl.post(f"{self.origin}/__test__/state", json={"force_504": True})
        try:
            with self.assertRaises(PublishJPEGError) as ctx_504:
                await client.convert_png_to_jpeg(png, source_png_sha256=png_sha)
            self.assertEqual(ctx_504.exception.code, "PUBLICATION_UNAVAILABLE")
        finally:
            async with httpx.AsyncClient(verify=self.ssl_ctx, trust_env=False) as ctrl:
                await ctrl.post(f"{self.origin}/__test__/state", json={"force_504": False})

    async def test_open_publish_jpeg_r2_components_end_to_end_with_fake_r2_and_issuer(self) -> None:
        now = datetime.now(timezone.utc)
        r2_objects: dict[str, bytes] = {}

        def r2_handler(req: httpx.Request) -> httpx.Response:
            key = req.url.path[len(f"/{PUBLISH_BUCKET}/"):]
            if req.method == "GET":
                return (
                    httpx.Response(200, content=r2_objects[key], headers={"content-type": "image/jpeg"})
                    if key in r2_objects
                    else httpx.Response(404)
                )
            if req.method == "PUT":
                self.assertEqual(req.headers.get("if-none-match"), "*")
                if key in r2_objects:
                    return httpx.Response(412)
                r2_objects[key] = req.content
                return httpx.Response(200)
            return httpx.Response(405)

        def issuer_handler(req: httpx.Request) -> httpx.Response:
            payload = req.read()
            import json as _json
            body = _json.loads(payload)
            return httpx.Response(
                200,
                json={
                    "object_key": body["object_key"],
                    "access_key_id": "SCOPED_KEY_12345678",
                    "secret_access_key": "scoped_secret_1234567890abcdef",
                    "session_token": "scoped_session_1234567890abcdef",
                    "expires_at": (now + timedelta(seconds=120)).isoformat(),
                },
            )

        settings = load_publish_jpeg_r2_settings(
            environ={
                "LLM_PUBLISH_JPEG_ORIGIN": self.origin,
                "LLM_PUBLISH_JPEG_CONVERT_PATH": CONFIGURED_CONVERT_PATH,
                "LLM_SERVICE_TOKEN": SERVICE_TOKEN,
                "LLM_PUBLISH_JPEG_CA_FILE": str(self.cert),
                "SNS_PUBLISH_R2_ENDPOINT": ENDPOINT,
                "SNS_PUBLISH_R2_BUCKET": PUBLISH_BUCKET,
                "SNS_PUBLISH_R2_ISSUER_URL": "https://issuer.local.invalid/internal/r2/publish-credentials",
                "SNS_PUBLISH_R2_ISSUER_CA_CERT": str(self.cert),
                "SNS_PUBLISH_R2_ISSUER_SERVICE_BEARER": "issuer-bearer-token-123456",
            }
        )
        fake_db = InMemoryPublishAssetDB()
        fake_db.now = now
        actor, store_id, job_id = uuid4(), uuid4(), uuid4()
        png = make_png(800, 1000, mode="RGBA")  # exact 4:5
        png_sha = hashlib.sha256(png).hexdigest()

        async with open_publish_jpeg_r2_components(
            settings=settings,
            r2_transport=httpx.MockTransport(r2_handler),
            r2_issuer_transport=httpx.MockTransport(issuer_handler),
            clock=lambda: now,
        ) as components:
            store_svc = components.bind_store_service(fake_db, clock=lambda: now)
            record, replayed = await store_svc.ensure_publish_asset(
                actor=actor,
                store_id=store_id,
                job_id=job_id,
                revision=1,
                sns_attempt=1,
                png_bytes=png,
                expected_png_sha256=png_sha,
            )
            self.assertFalse(replayed)
            self.assertEqual((record.width, record.height), (800, 1000))
            self.assertEqual(len(r2_objects), 1)

            fetched = await store_svc.read_verified_jpeg(
                actor=actor,
                store_id=store_id,
                job_id=job_id,
                revision=1,
                sns_attempt=1,
                source_png_sha256=png_sha,
            )
            self.assertEqual(hashlib.sha256(fetched).hexdigest(), record.asset_sha256)
