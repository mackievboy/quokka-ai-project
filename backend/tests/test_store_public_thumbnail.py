"""End-to-end unit & boundary tests for store photo -> public thumbnail publication."""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import hashlib
from io import BytesIO
import sys
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import httpx
from PIL import Image

from app.api.public_read import create_public_read_router
from app.api.thumbnails import NoStoreImages, create_thumbnail_router
from app.core.config import CursorSettings
from app.owner_management_dev import assemble_management
from app.security.jwt import JwtVerifier
from app.security.store_access import OwnerError
from app.services.owner_management import ManagementRuntime
from app.services.public_read import Region, RegionCatalog, Store
from app.services.public_read_source import PublicReadRuntime, PublicReadSnapshot
from app.services.r2_issuer import R2ReadCredentials
from app.services.source_jpeg import SourceJPEGDecoder, SourceJPEGLimits
from app.services.storage import R2PrivateStore, WriteCredentials
from app.services.store_thumbnails import (
    PreparedThumbnail,
    StoreThumbnailPublisher,
    render_public_thumbnail_jpeg,
)
from app.services.thumbnails import ThumbnailAsset, ThumbnailRuntime
from test_auth import SETTINGS, USER_ID, jwk, token

STORE_ID = UUID("00000000-0000-4000-8000-000000000001")
OTHER_USER_ID = "00000000-0000-4000-8000-000000000099"
SOURCE_1 = UUID("00000000-0000-4000-8000-000000000201")
SOURCE_2 = UUID("00000000-0000-4000-8000-000000000202")
FOREIGN_SOURCE = UUID("00000000-0000-4000-8000-000000000299")
NOW = datetime(2026, 12, 18, 3, 0, 0, tzinfo=timezone.utc)
R2_ENDPOINT = "https://" + ("0" * 32) + ".r2.cloudflarestorage.com"
THUMB_BUCKET = "quokka-dev-store-thumbnails"
PUBLIC_ORIGIN = "https://api.trucksekwon.invalid"


def make_jpeg(color=(220, 80, 40), size=(1600, 1200), *, with_exif=True) -> bytes:
    img = Image.new("RGB", size, color)
    buf = BytesIO()
    kwargs = {"format": "JPEG", "quality": 92}
    if with_exif:
        exif = img.getexif()
        exif[0x010F] = "PrivateCameraMaker"
        exif[0x0110] = "PrivateModelGPS"
        kwargs["exif"] = exif
    img.save(buf, **kwargs)
    return buf.getvalue()


@asynccontextmanager
async def no_io(app):
    yield


class InMemoryR2Transport(httpx.AsyncBaseTransport):
    """Simulates Cloudflare R2 PUT (If-None-Match: *) and GET with failure injection."""

    def __init__(self, bucket: str):
        self.bucket = bucket
        self.objects: dict[str, tuple[bytes, str]] = {}
        self.fail_next_put = False
        self.put_count = 0
        self.get_count = 0
        self.put_delay = 0.0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        prefix = f"/{self.bucket}/"
        if not request.url.path.startswith(prefix):
            return httpx.Response(404)
        key = request.url.path[len(prefix):]
        if request.method == "PUT":
            self.put_count += 1
            if self.put_delay:
                await asyncio.sleep(self.put_delay)
            if self.fail_next_put:
                self.fail_next_put = False
                return httpx.Response(500)
            if request.headers.get("if-none-match") != "*":
                return httpx.Response(400)
            if key in self.objects:
                return httpx.Response(412)
            body = await request.aread()
            self.objects[key] = (body, request.headers.get("content-type", "application/octet-stream"))
            return httpx.Response(200)
        if request.method == "GET":
            self.get_count += 1
            entry = self.objects.get(key)
            if entry is None:
                return httpx.Response(404)
            body, ctype = entry
            return httpx.Response(200, content=body, headers={"content-type": ctype})
        return httpx.Response(405)


class FakeState:
    """In-memory transactional store matching Postgres constraints & RLS rules."""

    def __init__(self):
        self.lock = asyncio.Lock()
        self.store = {
            "id": STORE_ID,
            "name": "쿼카 닭강정",
            "description": "바삭한 닭강정",
            "category_code": "food",
            "base_region_code": "11680",
            "thumbnail_asset_id": None,
            "photo_asset_id": None,
            "is_public": True,
            "is_public_eligible": True,
            "deleted_at": None,
            "created_at": NOW,
            "updated_at": NOW,
        }
        self.sources: dict[tuple[UUID, UUID], bytes] = {
            (STORE_ID, SOURCE_1): make_jpeg((220, 60, 40), (1600, 1200), with_exif=True),
            (STORE_ID, SOURCE_2): make_jpeg((40, 120, 220), (1800, 900), with_exif=True),
        }
        self.image_assets: dict[UUID, dict] = {}
        self.tick = 0

    def next_updated_at(self) -> datetime:
        self.tick += 1
        return NOW + timedelta(seconds=self.tick)


class FakeManagementRepo:
    def __init__(self, state: FakeState):
        self.state = state

    def _authorize(self, actor: UUID, store_id: UUID):
        if str(actor) != USER_ID or store_id != STORE_ID or self.state.store["deleted_at"] is not None:
            raise OwnerError("STORE_NOT_FOUND")

    async def get_store(self, actor: UUID, store_id: UUID):
        self._authorize(actor, store_id)
        return dict(self.state.store)

    async def has_active_thumbnail(self, actor: UUID, store_id: UUID, thumbnail_asset_id: UUID | None):
        self._authorize(actor, store_id)
        if thumbnail_asset_id is None:
            return False
        asset = self.state.image_assets.get(thumbnail_asset_id)
        return bool(
            asset is not None
            and asset["store_id"] == store_id
            and asset["stored_at"] is not None
            and asset["is_public_eligible"]
            and asset["revoked_at"] is None
            and asset["deleted_at"] is None
        )

    async def update(self, actor: UUID, store_id: UUID, changes: dict, *, kind="store", identity=None,
                     expected_updated_at=None, public_thumbnail=None, reused_thumbnail_id=None):
        self._authorize(actor, store_id)
        async with self.state.lock:
            row = self.state.store
            if expected_updated_at is not None and row["updated_at"] != expected_updated_at:
                raise OwnerError("VERSION_CONFLICT")
            if reused_thumbnail_id is not None:
                if (row['thumbnail_asset_id'] != reused_thumbnail_id
                        or str(row['photo_asset_id']) != changes.get('photo_asset_id')
                        or not await self.has_active_thumbnail(actor,store_id,reused_thumbnail_id)):
                    raise OwnerError('VERSION_CONFLICT')
            if "photo_asset_id" in changes and changes["photo_asset_id"] is not None:
                photo_uuid = UUID(changes["photo_asset_id"])
                if (store_id, photo_uuid) not in self.state.sources:
                    raise OwnerError("VALIDATION_ERROR", ("photo_asset_id",))
            previous_thumb = row["thumbnail_asset_id"]
            if public_thumbnail is not None:
                if type(public_thumbnail) is not PreparedThumbnail:
                    raise ValueError("PreparedThumbnail required")
                art = public_thumbnail.artifact
                if (
                    art.store_id != store_id
                    or UUID(changes["photo_asset_id"]) != public_thumbnail.source_asset_id
                    or public_thumbnail.asset_id == public_thumbnail.source_asset_id
                ):
                    raise ValueError("Public thumbnail binding mismatch")
                self.state.image_assets[public_thumbnail.asset_id] = {
                    "id": public_thumbnail.asset_id,
                    "store_id": store_id,
                    "kind": "store_thumbnail",
                    "object_key": f"stores/{store_id}/thumbnails/{public_thumbnail.asset_id}.jpg",
                    "content_type": art.content_type,
                    "byte_length": art.byte_length,
                    "sha256": art.sha256,
                    "width": art.width,
                    "height": art.height,
                    "stored_at": datetime.now(timezone.utc),
                    "is_public_eligible": True,
                    "revoked_at": None,
                    "deleted_at": None,
                }
                row["thumbnail_asset_id"] = public_thumbnail.asset_id
            elif "photo_asset_id" in changes and changes["photo_asset_id"] is None:
                row["thumbnail_asset_id"] = None

            for k, v in changes.items():
                if k == "photo_asset_id":
                    row[k] = UUID(v) if v is not None else None
                else:
                    row[k] = v
            row["updated_at"] = self.state.next_updated_at()

            if previous_thumb is not None and row["thumbnail_asset_id"] != previous_thumb:
                old = self.state.image_assets.get(previous_thumb)
                if old is not None and old["revoked_at"] is None:
                    old["revoked_at"] = datetime.now(timezone.utc)
                    old["is_public_eligible"] = False
            return dict(row)


class FakeSourceDownloader:
    def __init__(self, state: FakeState):
        self.state = state
        self.calls = 0

    async def download(self, actor: UUID, store_id: UUID, asset_id: UUID, *, remaining: float) -> bytes:
        self.calls += 1
        if str(actor) != USER_ID or store_id != STORE_ID:
            raise OwnerError("STORE_NOT_FOUND")
        body = self.state.sources.get((store_id, asset_id))
        if body is None:
            raise OwnerError("SOURCE_ASSET_NOT_FOUND")
        return body


class FakePublicReadSource:
    """Enforces public_read RLS: is_public AND is_public_eligible AND deleted_at IS NULL."""

    def __init__(self, state: FakeState):
        self.state = state

    async def snapshot(self, request) -> PublicReadSnapshot:
        s = self.state.store
        stores = ()
        if s["is_public"] and s["is_public_eligible"] and s["deleted_at"] is None:
            thumb_id = s["thumbnail_asset_id"]
            if thumb_id is not None:
                asset = self.state.image_assets.get(thumb_id)
                if not (
                    asset is not None
                    and asset["store_id"] == s["id"]
                    and asset["stored_at"] is not None
                    and asset["is_public_eligible"]
                    and asset["revoked_at"] is None
                    and asset["deleted_at"] is None
                ):
                    thumb_id = None
            stores = (
                Store(
                    id=s["id"],
                    name=s["name"],
                    category=s["category_code"],
                    created_at=s["created_at"],
                    base_region=s["base_region_code"],
                    public=s["is_public"],
                    public_eligible=s["is_public_eligible"],
                    deleted=False,
                    description=s["description"],
                    thumbnail_asset_id=thumb_id,
                ),
            )
        catalog = RegionCatalog(
            version="v1",
            regions=(
                Region(code="11", level="sido", active=True),
                Region(code="11680", level="sigungu", parent_code="11", active=True),
            ),
        )
        return PublicReadSnapshot(
            stores=stores,
            catalog=catalog,
            category_names={"food": "푸드트럭"},
            region_names={"11": "서울특별시", "11680": "강남구"},
        )


class FakePublicThumbnailRepo:
    """Enforces current_public_thumbnail + image_parent_store RLS policies."""

    def __init__(self, state: FakeState):
        self.state = state

    async def load(self, store_id: UUID, asset_id: UUID, remaining_seconds: float):
        s = self.state.store
        if s["id"] != store_id or not (s["is_public"] and s["is_public_eligible"] and s["deleted_at"] is None):
            return None
        if s["thumbnail_asset_id"] != asset_id:
            return None
        a = self.state.image_assets.get(asset_id)
        if (
            a is None
            or a["store_id"] != store_id
            or a["stored_at"] is None
            or not a["is_public_eligible"]
            or a["revoked_at"] is not None
            or a["deleted_at"] is not None
        ):
            return None
        return ThumbnailAsset(
            id=a["id"],
            store_id=a["store_id"],
            object_key=a["object_key"],
            content_type=a["content_type"],
            byte_length=a["byte_length"],
            sha256=a["sha256"],
        )


class FakeThumbnailIssuer:
    async def issue_read(self, store_id: str, asset_id: str, *, remaining_seconds: float):
        return R2ReadCredentials(
            object_key=f"stores/{store_id}/thumbnails/{asset_id}.jpg",
            access_key_id="read-key",
            secret_access_key="0" * 64,
            session_token="read-token",
            expires_at=datetime.now(timezone.utc) + timedelta(seconds=90),
        )


class FakeThumbnailReader:
    def __init__(self, r2_transport: InMemoryR2Transport):
        self.r2 = r2_transport

    async def read(self, asset: ThumbnailAsset, credentials: R2ReadCredentials, remaining: float) -> bytes:
        entry = self.r2.objects.get(credentials.object_key)
        if entry is None:
            raise RuntimeError("Missing object")
        return entry[0]


class StorePublicThumbnailTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.state = FakeState()
        self.r2_transport = InMemoryR2Transport(THUMB_BUCKET)

        async def issue_write_creds(key: str, remaining: float):
            return WriteCredentials(
                object_key=key,
                access_key_id="write-key",
                secret_access_key="1" * 64,
                session_token="write-token",
                expires_at=datetime.now(timezone.utc) + timedelta(seconds=90),
            )

        self.thumb_store = R2PrivateStore(
            R2_ENDPOINT, THUMB_BUCKET, issue_write_creds, max_bytes=1048576, transport=self.r2_transport
        )
        await self.thumb_store.__aenter__()
        self.addAsyncCleanup(self.thumb_store.__aexit__)

        self.jwks_client = httpx.AsyncClient(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"keys": [jwk()]}))
        )
        self.addAsyncCleanup(self.jwks_client.aclose)

        self.decoder = SourceJPEGDecoder(SourceJPEGLimits(10485760, 4096, 4096, 12000000), concurrency=2)
        self.addAsyncCleanup(self.decoder.aclose)

        self.repo = FakeManagementRepo(self.state)
        self.downloader = FakeSourceDownloader(self.state)
        self.publisher = StoreThumbnailPublisher(self.downloader, self.thumb_store, max_bytes=1048576)
        self.runtime = ManagementRuntime(
            JwtVerifier(SETTINGS, self.jwks_client),
            self.repo,
            decoder=self.decoder,
            uploader=self.downloader,
            reservation_seconds=120,
            photo_concurrency=2,
            thumbnail_publisher=self.publisher,
        )

        self.app = assemble_management(self.runtime, lifespan_handler=no_io)
        cursor_codec = CursorSettings(b"synthetic-cursor-secret-material-123", "test", "v1").codec(
            lambda: datetime.now(timezone.utc)
        )
        public_runtime = PublicReadRuntime(
            FakePublicReadSource(self.state), cursor_codec, thumbnail_origin=PUBLIC_ORIGIN
        )
        thumb_runtime = ThumbnailRuntime(
            FakePublicThumbnailRepo(self.state),
            FakeThumbnailIssuer(),
            FakeThumbnailReader(self.r2_transport),
            max_bytes=1048576,
        )
        self.app.add_middleware(NoStoreImages)
        self.app.include_router(create_public_read_router(public_runtime))
        self.app.include_router(create_thumbnail_router(thumb_runtime))

        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url=PUBLIC_ORIGIN)
        self.addAsyncCleanup(self.client.aclose)

        self.owner_headers = {"authorization": "Bearer " + token(), "content-type": "application/json"}
        self.other_headers = {
            "authorization": "Bearer " + token(claims={"sub": OTHER_USER_ID}),
            "content-type": "application/json",
        }
        self.store_url = f"/owner/stores/{STORE_ID}"

    def test_render_strips_exif_and_bounds_dimensions_and_size(self):
        original = make_jpeg((200, 100, 50), (2400, 1800), with_exif=True)
        with Image.open(BytesIO(original)) as orig_img:
            self.assertGreater(len(orig_img.getexif()), 0)

        rendered = render_public_thumbnail_jpeg(original, max_bytes=200_000, max_dimension=1200)
        self.assertLessEqual(rendered.byte_length, 200_000)
        self.assertLessEqual(max(rendered.width, rendered.height), 1200)
        self.assertTrue(rendered.body.startswith(b"\xff\xd8"))
        self.assertTrue(rendered.body.endswith(b"\xff\xd9"))
        self.assertEqual(rendered.sha256, hashlib.sha256(rendered.body).hexdigest())
        self.assertNotIn(b"PrivateCameraMaker", rendered.body)
        with Image.open(BytesIO(rendered.body)) as clean_img:
            self.assertEqual(len(clean_img.getexif()), 0)

    async def test_1_initial_photo_registration_and_3_public_url_retrieval(self):
        res = await self.client.patch(
            self.store_url, headers=self.owner_headers, json={"photo_asset_id": str(SOURCE_1)}
        )
        self.assertEqual(res.status_code, 200, res.text)
        item = res.json()["item"]
        self.assertEqual(item["photo_asset_id"], str(SOURCE_1))
        thumb_id = item["thumbnail_asset_id"]
        self.assertIsNotNone(thumb_id)
        self.assertNotEqual(thumb_id, str(SOURCE_1))  # Never copy photo_asset_id!

        expected_url = f"{PUBLIC_ORIGIN}/stores/{STORE_ID}/thumbnails/{thumb_id}"

        # Public list (/stores) and detail (/stores/{id}) both expose thumbnail_url
        list_res = await self.client.get("/stores")
        self.assertEqual(list_res.status_code, 200)
        self.assertEqual(list_res.json()["items"][0]["thumbnail_url"], expected_url)

        detail_res = await self.client.get(f"/stores/{STORE_ID}")
        self.assertEqual(detail_res.status_code, 200)
        self.assertEqual(detail_res.json()["item"]["thumbnail_url"], expected_url)

        # Public thumbnail relay serves EXIF-free JPEG with Cache-Control: no-store
        img_res = await self.client.get(f"/stores/{STORE_ID}/thumbnails/{thumb_id}")
        self.assertEqual(img_res.status_code, 200)
        self.assertEqual(img_res.headers["content-type"], "image/jpeg")
        self.assertEqual(img_res.headers["cache-control"], "no-store")
        self.assertNotIn(b"PrivateCameraMaker", img_res.content)
        with Image.open(BytesIO(img_res.content)) as served:
            self.assertEqual(len(served.getexif()), 0)

    async def test_2_replace_photo_revokes_previous_and_serves_new(self):
        r1 = await self.client.patch(
            self.store_url, headers=self.owner_headers, json={"photo_asset_id": str(SOURCE_1)}
        )
        self.assertEqual(r1.status_code, 200)
        thumb1 = r1.json()["item"]["thumbnail_asset_id"]

        r2 = await self.client.patch(
            self.store_url, headers=self.owner_headers, json={"photo_asset_id": str(SOURCE_2)}
        )
        self.assertEqual(r2.status_code, 200)
        thumb2 = r2.json()["item"]["thumbnail_asset_id"]
        self.assertNotEqual(thumb1, thumb2)
        self.assertEqual(r2.json()["item"]["photo_asset_id"], str(SOURCE_2))

        # Old thumbnail is tombstoned & immediately blocked (404)
        old_asset = self.state.image_assets[UUID(thumb1)]
        self.assertIsNotNone(old_asset["revoked_at"])
        self.assertFalse(old_asset["is_public_eligible"])
        old_res = await self.client.get(f"/stores/{STORE_ID}/thumbnails/{thumb1}")
        self.assertEqual(old_res.status_code, 404)

        # New thumbnail is served (200)
        new_res = await self.client.get(f"/stores/{STORE_ID}/thumbnails/{thumb2}")
        self.assertEqual(new_res.status_code, 200)
        self.assertEqual(new_res.headers["content-type"], "image/jpeg")

    async def test_4_private_store_blocks_public_thumbnail_access(self):
        r1 = await self.client.patch(
            self.store_url, headers=self.owner_headers, json={"photo_asset_id": str(SOURCE_1)}
        )
        thumb_id = r1.json()["item"]["thumbnail_asset_id"]
        self.assertEqual((await self.client.get(f"/stores/{STORE_ID}/thumbnails/{thumb_id}")).status_code, 200)

        # Owner switches store to private
        r_priv = await self.client.patch(self.store_url, headers=self.owner_headers, json={"is_public": False})
        self.assertEqual(r_priv.status_code, 200)

        # Public thumbnail relay and public read immediately return 404 / empty
        self.assertEqual((await self.client.get(f"/stores/{STORE_ID}/thumbnails/{thumb_id}")).status_code, 404)
        self.assertEqual((await self.client.get(f"/stores/{STORE_ID}")).status_code, 404)
        self.assertEqual((await self.client.get("/stores")).json()["items"], [])

    async def test_5_other_owner_and_foreign_source_are_blocked(self):
        res_other = await self.client.patch(
            self.store_url, headers=self.other_headers, json={"photo_asset_id": str(SOURCE_1)}
        )
        self.assertEqual(res_other.status_code, 404)
        self.assertEqual(self.r2_transport.put_count, 0)
        self.assertIsNone(self.state.store["thumbnail_asset_id"])

        res_foreign = await self.client.patch(
            self.store_url, headers=self.owner_headers, json={"photo_asset_id": str(FOREIGN_SOURCE)}
        )
        self.assertEqual(res_foreign.status_code, 404)
        self.assertEqual(self.r2_transport.put_count, 0)

    async def test_6_r2_storage_failure_preserves_existing_valid_photo(self):
        r1 = await self.client.patch(
            self.store_url, headers=self.owner_headers, json={"photo_asset_id": str(SOURCE_1)}
        )
        self.assertEqual(r1.status_code, 200)
        thumb1 = r1.json()["item"]["thumbnail_asset_id"]

        # Inject R2 PUT failure on replacement
        self.r2_transport.fail_next_put = True
        r_fail = await self.client.patch(
            self.store_url, headers=self.owner_headers, json={"photo_asset_id": str(SOURCE_2)}
        )
        self.assertEqual(r_fail.status_code, 503)

        # Existing photo_asset_id, thumbnail_asset_id, and public URL remain completely intact!
        self.assertEqual(self.state.store["photo_asset_id"], SOURCE_1)
        self.assertEqual(str(self.state.store["thumbnail_asset_id"]), thumb1)
        self.assertIsNone(self.state.image_assets[UUID(thumb1)]["revoked_at"])
        self.assertEqual((await self.client.get(f"/stores/{STORE_ID}/thumbnails/{thumb1}")).status_code, 200)

    async def test_7a_duplicate_request_is_idempotent_and_repairs_missing_thumbnail(self):
        r1 = await self.client.patch(
            self.store_url, headers=self.owner_headers, json={"photo_asset_id": str(SOURCE_1)}
        )
        thumb1 = r1.json()["item"]["thumbnail_asset_id"]
        puts_after_first = self.r2_transport.put_count

        # Duplicate PATCH with same photo_asset_id does NOT re-upload or rotate thumbnail
        r_dup = await self.client.patch(
            self.store_url, headers=self.owner_headers, json={"photo_asset_id": str(SOURCE_1), "name": "쿼카 닭강정 본점"}
        )
        self.assertEqual(r_dup.status_code, 200)
        self.assertEqual(r_dup.json()["item"]["thumbnail_asset_id"], thumb1)
        self.assertEqual(self.r2_transport.put_count, puts_after_first)

        # Simulate legacy store state where photo_asset_id exists but thumbnail_asset_id is NULL
        self.state.store["thumbnail_asset_id"] = None
        r_repair = await self.client.patch(
            self.store_url, headers=self.owner_headers, json={"photo_asset_id": str(SOURCE_1)}
        )
        self.assertEqual(r_repair.status_code, 200)
        repaired_thumb = r_repair.json()["item"]["thumbnail_asset_id"]
        self.assertIsNotNone(repaired_thumb)
        self.assertEqual(self.r2_transport.put_count, puts_after_first + 1)
        self.assertEqual((await self.client.get(f"/stores/{STORE_ID}/thumbnails/{repaired_thumb}")).status_code, 200)

    async def test_7b_concurrent_requests_maintain_consistency(self):
        # Case 1: Concurrent PATCH with same expected_updated_at -> exactly one 200, one 409
        self.r2_transport.put_delay = 0.05
        expected = self.state.store["updated_at"].isoformat().replace("+00:00", "Z")
        res_a, res_b = await asyncio.gather(
            self.client.patch(
                self.store_url,
                headers=self.owner_headers,
                json={"photo_asset_id": str(SOURCE_1), "expected_updated_at": expected},
            ),
            self.client.patch(
                self.store_url,
                headers=self.owner_headers,
                json={"photo_asset_id": str(SOURCE_2), "expected_updated_at": expected},
            ),
        )
        statuses = sorted([res_a.status_code, res_b.status_code])
        self.assertEqual(statuses, [200, 409])
        winner = res_a.json()["item"] if res_a.status_code == 200 else res_b.json()["item"]
        self.assertEqual(str(self.state.store["photo_asset_id"]), winner["photo_asset_id"])
        self.assertEqual(str(self.state.store["thumbnail_asset_id"]), winner["thumbnail_asset_id"])
        self.assertEqual(
            (await self.client.get(f"/stores/{STORE_ID}/thumbnails/{winner['thumbnail_asset_id']}")).status_code, 200
        )

        # Case 2: Concurrent PATCH without expected_updated_at -> both succeed serialized, only final thumb is active
        r_x, r_y = await asyncio.gather(
            self.client.patch(self.store_url, headers=self.owner_headers, json={"photo_asset_id": str(SOURCE_1)}),
            self.client.patch(self.store_url, headers=self.owner_headers, json={"photo_asset_id": str(SOURCE_2)}),
        )
        self.assertEqual(sorted([r_x.status_code, r_y.status_code]), [200, 200])
        active_assets = [
            a["id"] for a in self.state.image_assets.values() if a["revoked_at"] is None and a["is_public_eligible"]
        ]
        self.assertEqual(active_assets, [self.state.store["thumbnail_asset_id"]])

    async def test_reused_thumbnail_conflicts_when_photo_changes_after_precheck(self):
        first = await self.client.patch(self.store_url, headers=self.owner_headers,
                                        json={'photo_asset_id': str(SOURCE_1)})
        self.assertEqual(first.status_code, 200)
        check = self.repo.has_active_thumbnail

        async def interleave(actor,store_id,asset_id):
            active = await check(actor,store_id,asset_id)
            replacement = await self.client.patch(self.store_url, headers=self.owner_headers,
                                                  json={'photo_asset_id': str(SOURCE_2)})
            self.assertEqual(replacement.status_code, 200)
            return active

        with patch.object(self.repo, 'has_active_thumbnail', interleave):
            response = await self.client.patch(self.store_url, headers=self.owner_headers,
                                               json={'photo_asset_id': str(SOURCE_1)})
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self.state.store['photo_asset_id'], SOURCE_2)
        active = [a['id'] for a in self.state.image_assets.values() if a['revoked_at'] is None]
        self.assertEqual(active, [self.state.store['thumbnail_asset_id']])

    async def test_db_failure_records_unlinked_candidate_without_secrets(self):
        with patch.object(self.repo, 'update', AsyncMock(side_effect=OwnerError('VERSION_CONFLICT'))):
            with self.assertLogs('app.services.store_thumbnails', level='INFO') as captured:
                response = await self.client.patch(self.store_url, headers=self.owner_headers,
                                                   json={'photo_asset_id': str(SOURCE_1)})
        self.assertEqual(response.status_code, 409)
        self.assertIsNone(self.state.store['thumbnail_asset_id'])
        candidate_key = next(iter(self.r2_transport.objects))
        log = '\n'.join(captured.output)
        self.assertIn('event=upload_started', log)
        self.assertIn('event=link_uncertain', log)
        self.assertIn(candidate_key, log)
        for secret in ('PrivateCameraMaker', 'write-token', self.owner_headers['authorization']):
            self.assertNotIn(secret, log)

    async def test_upload_cancellation_records_candidate(self):
        with patch.object(self.thumb_store, 'ensure', AsyncMock(side_effect=asyncio.CancelledError)):
            with self.assertLogs('app.services.store_thumbnails', level='WARNING') as captured:
                with self.assertRaises(asyncio.CancelledError):
                    await self.publisher.publish_from_source(UUID(USER_ID), STORE_ID, SOURCE_1, remaining=5)
        self.assertIn('event=upload_uncertain', '\n'.join(captured.output))

    async def test_8_clearing_photo_clears_and_revokes_thumbnail(self):
        r1 = await self.client.patch(
            self.store_url, headers=self.owner_headers, json={"photo_asset_id": str(SOURCE_1)}
        )
        thumb1 = r1.json()["item"]["thumbnail_asset_id"]
        r_clear = await self.client.patch(
            self.store_url, headers=self.owner_headers, json={"photo_asset_id": None}
        )
        self.assertEqual(r_clear.status_code, 200)
        self.assertIsNone(r_clear.json()["item"]["photo_asset_id"])
        self.assertIsNone(r_clear.json()["item"]["thumbnail_asset_id"])
        self.assertEqual((await self.client.get(f"/stores/{STORE_ID}/thumbnails/{thumb1}")).status_code, 404)


class R2IssuerThumbnailUploadTests(unittest.IsolatedAsyncioTestCase):
    async def test_split_credential_thumbnail_upload_endpoint_and_readonly_preservation(self):
        repo_root = str(Path(__file__).resolve().parents[2])
        if repo_root not in sys.path:
            sys.path.insert(0, repo_root)
        from infrastructure.cloudflare.r2_issuer import app as r2_app

        read_cfg = r2_app.IssuerSettings(
            account_id="0" * 32,
            parent_access_key_id="read-parent-ak-001",
            parent_secret_access_key="r" * 40,
            service_bearer="B" * 40,
        )
        write_cfg = r2_app.IssuerSettings(
            account_id="0" * 32,
            parent_access_key_id="write-parent-ak-002",
            parent_secret_access_key="w" * 40,
            service_bearer="W" * 40,
        )
        issuer = r2_app.create_app(read_cfg, thumbnail_write_settings=write_cfg)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=issuer), base_url="https://issuer.invalid") as client:
            # Read-only endpoint still rejects purpose="upload"
            ro_upload = await client.post(
                r2_app.ISSUE_PATH,
                headers={"authorization": f"Bearer {read_cfg.service_bearer}", "content-type": "application/json"},
                json={"store_id": str(STORE_ID), "asset_id": str(SOURCE_1), "content_type": "image/jpeg", "purpose": "upload"},
            )
            self.assertEqual(ro_upload.status_code, 403)

            # New split-credential thumbnail upload endpoint rejects read bearer
            wrong_bearer = await client.post(
                r2_app.THUMBNAIL_UPLOAD_PATH,
                headers={"authorization": f"Bearer {read_cfg.service_bearer}", "content-type": "application/json"},
                json={"store_id": str(STORE_ID), "asset_id": str(SOURCE_1)},
            )
            self.assertEqual(wrong_bearer.status_code, 401)

            # Valid thumbnail write bearer issues scoped credentials for quokka-dev-store-thumbnails
            ok = await client.post(
                r2_app.THUMBNAIL_UPLOAD_PATH,
                headers={"authorization": f"Bearer {write_cfg.service_bearer}", "content-type": "application/json"},
                json={"store_id": str(STORE_ID), "asset_id": str(SOURCE_1)},
            )
            self.assertEqual(ok.status_code, 200, ok.text)
            body = ok.json()
            self.assertEqual(body["bucket"], r2_app.DEVELOPMENT_BUCKET)
            self.assertEqual(body["object_key"], f"stores/{STORE_ID}/thumbnails/{SOURCE_1}.jpg")
            self.assertIn("access_key_id", body)
            self.assertIn("secret_access_key", body)
            self.assertIn("session_token", body)
            self.assertIn("expires_at", body)


if __name__ == "__main__":
    unittest.main()
