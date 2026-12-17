"""Unit, ASGI API, and R2 mock tests for Instagram publish JPEG and approval issuer.

Synthetic data only. No real DB, R2, Meta, or external network calls.
"""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
from io import BytesIO
import json
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import httpx
from PIL import Image

from app.api.sns_owner import instagram_router
from app.owner_result_dev import result_app
from app.security.jwt import AuthenticatedUser
from app.security.store_access import OwnerError
from app.services.ad_jobs import OwnerRuntime
from app.services.publish_jpeg_converter import (
    MAX_PUBLISH_JPEG_BYTES,
    PublishJPEGConverter,
    PublishJPEGError,
    convert_sns_png_to_publish_jpeg,
)
from app.services.sns_approval_sql import (
    ApprovalIssuerService,
    ApproverDatabase,
    PublishAssetArtifact,
    PublishAssetBinding,
    compute_publish_content,
    validate_approval_payload,
)
from app.services.sns_owner import OwnerInstagram, approved_input
from app.services.sns_publication import PreparedPublication, PublicationError, fingerprint
from app.services.storage import R2PrivateStore, WriteCredentials
from test_owner_result_api import empty_lifespan
from test_service_adapters import BINDING, SNAPSHOT as TEMPLATE

ACCOUNT = '17840000000000001'
ENDPOINT = 'https://' + ('0' * 32) + '.r2.cloudflarestorage.com'
PUBLISH_BUCKET = 'quokka-dev-sns-publish-jpegs'


def make_png(width: int, height: int, *, mode: str = 'RGBA', color=(220, 80, 40, 200)) -> bytes:
    image = Image.new(mode, (width, height), color)
    if width >= 16 and height >= 16:
        # Add deterministic variation so quality ladder differences are observable.
        pixels = image.load()
        for x in range(0, width, 4):
            for y in range(0, height, 4):
                if mode == 'RGBA':
                    pixels[x, y] = ((x * 13) % 255, (y * 17) % 255, ((x + y) * 7) % 255, 255)
                else:
                    pixels[x, y] = ((x * 13) % 255, (y * 17) % 255, ((x + y) * 7) % 255)
    buf = BytesIO()
    image.save(buf, format='PNG')
    return buf.getvalue()


def make_snapshot(now: datetime) -> dict:
    snapshot = deepcopy(TEMPLATE)
    snapshot['session'].update(
        start_at=now.isoformat(),
        end_at=(now + timedelta(hours=2)).isoformat(),
    )
    return snapshot


class FakeApproverDB:
    """In-memory transactional fake matching ApproverDatabase SQL queries."""
    def __init__(self, snapshot: dict, *, store_id: UUID, job_id: UUID):
        self.store_id = store_id
        self.job_id = job_id
        self.snapshot = snapshot
        self.publish_assets: dict[UUID, dict] = {}
        self.approvals: dict[UUID, dict] = {}
        self.blocking_states: list[str] = []
        self.now = datetime.now(timezone.utc)
        self.fail_complete = False

    def transaction(self, actor: UUID, store_id: UUID, *, readonly: bool = False):
        db = self

        class _Tx:
            async def __aenter__(self_tx):
                return _FakeConn(db, actor, store_id)

            async def __aexit__(self_tx, exc_type, exc, tb):
                return False

        return _Tx()


class _FakeConn:
    def __init__(self, db: FakeApproverDB, actor: UUID, store_id: UUID):
        self.db = db
        self.actor = actor
        self.store_id = store_id

    async def execute(self, sql: str, *args):
        if 'UPDATE sns_publish.publish_assets SET revoked_at' in sql:
            row = self.db.publish_assets.get(args[0])
            if row and row['revoked_at'] is None:
                row['revoked_at'] = self.db.now
        elif 'UPDATE sns_publish.approvals SET revoked_at' in sql:
            row = self.db.approvals.get(args[0])
            if row and row['revoked_at'] is None:
                row['revoked_at'] = self.db.now

    async def fetchval(self, sql: str, *args):
        if 'SELECT clock_timestamp()' in sql:
            return self.db.now
        if 'SELECT input_snapshot FROM public.ad_jobs' in sql:
            store_id, job_id = args
            if store_id == self.db.store_id and job_id == self.db.job_id:
                return json.dumps(self.db.snapshot)
            return None
        if 'SELECT EXISTS(' in sql and 'sns_publish.items' in sql:
            return bool(self.db.blocking_states)
        if 'UPDATE sns_publish.approvals SET revoked_at' in sql and 'RETURNING id' in sql:
            row = self.db.approvals.get(args[0])
            if row and row['revoked_at'] is None:
                row['revoked_at'] = self.db.now
                return row['id']
            return None
        raise AssertionError(f'Unexpected fetchval SQL: {sql}')

    async def fetch(self, sql: str, *args):
        if 'FROM sns_publish.items i' in sql:
            return [{'state': s} for s in self.db.blocking_states]
        raise AssertionError(f'Unexpected fetch SQL: {sql}')

    async def fetchrow(self, sql: str, *args):
        if 'FROM sns_publish.publish_assets' in sql and 'stored_at IS NOT NULL' in sql and 'source_png_sha256=$5' in sql:
            store_id, job_id, rev, att, src_sha = args
            for row in self.db.publish_assets.values():
                if (row['store_id'] == store_id and row['job_id'] == job_id
                        and row['revision'] == rev and row['sns_attempt'] == att
                        and row['source_png_sha256'] == src_sha
                        and row['stored_at'] is not None and row['revoked_at'] is None):
                    return dict(row)
            return None
        if 'FROM sns_publish.publish_assets' in sql and 'FOR UPDATE' in sql:
            store_id, job_id, rev, att, src_sha = args
            for row in self.db.publish_assets.values():
                if (row['store_id'] == store_id and row['job_id'] == job_id
                        and row['revision'] == rev and row['sns_attempt'] == att
                        and row['source_png_sha256'] == src_sha
                        and row['revoked_at'] is None):
                    return dict(row)
            return None
        if 'INSERT INTO sns_publish.publish_assets' in sql:
            (asset_id, store_id, job_id, rev, att, src_sha, asset_sha,
             ctype, byte_len, width, height, expires_at, created_by) = args
            row = {
                'id': asset_id, 'store_id': store_id, 'job_id': job_id,
                'revision': rev, 'sns_attempt': att,
                'source_png_sha256': src_sha, 'asset_sha256': asset_sha,
                'object_key': f'stores/{store_id}/publish-jpegs/{asset_id}/{asset_sha}.jpg',
                'content_type': ctype, 'byte_length': byte_len,
                'width': width, 'height': height,
                'reservation_expires_at': expires_at,
                'stored_at': None, 'state': 'pending', 'revoked_at': None,
                'created_by': created_by, 'created_at': self.db.now, 'updated_at': self.db.now,
            }
            self.db.publish_assets[asset_id] = row
            return dict(row)
        if 'UPDATE sns_publish.publish_assets' in sql and 'SET stored_at=' in sql:
            if self.db.fail_complete:
                raise PublicationError('PUBLICATION_DATABASE_UNAVAILABLE')
            asset_id, store_id, asset_sha = args
            row = self.db.publish_assets.get(asset_id)
            if (row and row['store_id'] == store_id and row['asset_sha256'] == asset_sha
                    and row['stored_at'] is None and row['revoked_at'] is None):
                row['stored_at'] = self.db.now
                row['state'] = 'completed'
                row['updated_at'] = self.db.now
                return dict(row)
            return None
        if 'FROM sns_publish.publish_assets' in sql and 'WHERE id=$1 AND store_id=$2' in sql:
            asset_id, store_id, asset_sha = args
            row = self.db.publish_assets.get(asset_id)
            if (row and row['store_id'] == store_id and row['asset_sha256'] == asset_sha
                    and row['stored_at'] is not None and row['revoked_at'] is None):
                return dict(row)
            return None
        if 'FROM sns_publish.approvals' in sql and 'ORDER BY revision DESC' in sql:
            account, store_id, job_id, actor = args
            matches = [
                r for r in self.db.approvals.values()
                if r['account_id'] == account and r['store_id'] == store_id
                and r['job_id'] == job_id and r['approved_by'] == actor
                and r['revoked_at'] is None
            ]
            if not matches:
                return None
            matches.sort(key=lambda r: (r['revision'], r['sns_attempt'], r['approved_at']), reverse=True)
            return dict(matches[0])
        if 'FROM sns_publish.approvals' in sql and 'FOR UPDATE' in sql:
            account, job_id, rev, att = args
            for row in self.db.approvals.values():
                if (row['account_id'] == account and row['job_id'] == job_id
                        and row['revision'] == rev and row['sns_attempt'] == att
                        and row['revoked_at'] is None):
                    return dict(row)
            return None
        if 'INSERT INTO sns_publish.approvals' in sql:
            (approval_id, account, store_id, job_id, rev, att, asset_id,
             asset_sha, src_sha, snap_sha, actor, valid_until) = args
            row = {
                'id': approval_id, 'account_id': account, 'store_id': store_id,
                'job_id': job_id, 'revision': rev, 'sns_attempt': att,
                'asset_id': asset_id, 'asset_sha256': asset_sha,
                'source_png_sha256': src_sha, 'input_snapshot_sha256': snap_sha,
                'approved_by': actor, 'approved_at': self.db.now,
                'valid_until': valid_until, 'revoked_at': None,
            }
            self.db.approvals[approval_id] = row
            return dict(row)
        raise AssertionError(f'Unexpected fetchrow SQL: {sql}')


class FakeApproverDatabase(ApproverDatabase):
    def __init__(self, fake_db: FakeApproverDB):
        self.fake_db = fake_db
        self.pool = None
        self.db_timeout = 5

    def transaction(self, actor: UUID, store_id: UUID, *, readonly: bool = False):
        return self.fake_db.transaction(actor, store_id, readonly=readonly)


class PublishJPEGConverterTests(IsolatedAsyncioTestCase):
    def test_converts_rgba_png_to_srgb_jpeg_with_server_sha_and_orientation_1(self):
        png = make_png(1080, 1080, mode='RGBA', color=(255, 100, 50, 128))
        png_sha = hashlib.sha256(png).hexdigest()
        converted = convert_sns_png_to_publish_jpeg(png, expected_png_sha256=png_sha)
        self.assertEqual(converted.content_type, 'image/jpeg')
        self.assertEqual((converted.width, converted.height), (1080, 1080))
        self.assertLessEqual(converted.byte_length, MAX_PUBLISH_JPEG_BYTES)
        self.assertEqual(converted.byte_length, len(converted.body))
        self.assertEqual(converted.asset_sha256, hashlib.sha256(converted.body).hexdigest())
        self.assertTrue(converted.body.startswith(b'\xff\xd8\xff'))
        self.assertTrue(converted.body.endswith(b'\xff\xd9'))
        with Image.open(BytesIO(converted.body)) as decoded:
            self.assertEqual(decoded.format, 'JPEG')
            self.assertEqual(decoded.mode, 'RGB')
            self.assertEqual(decoded.size, (1080, 1080))
            self.assertEqual(decoded.getexif().get(274, 1), 1)
            # Transparent RGBA pixels were composited onto white, not black.
            self.assertGreater(decoded.getpixel((1, 1))[0], 200)

    def test_aspect_ratio_boundaries_enforced_without_cropping(self):
        # Exact 4:5 and 1.91:1 boundaries pass without cropping.
        for dims in ((800, 1000), (1910, 1000), (1080, 1350)):
            converted = convert_sns_png_to_publish_jpeg(make_png(*dims, mode='RGB', color=(10, 20, 30)))
            self.assertEqual((converted.width, converted.height), dims)

        # Outside 4:5 .. 1.91:1 fails closed without cropping.
        for dims in ((300, 1000), (799, 1000), (1911, 1000), (2000, 1000)):
            with self.assertRaises(PublishJPEGError) as ctx:
                convert_sns_png_to_publish_jpeg(make_png(*dims, mode='RGB', color=(10, 20, 30)))
            self.assertEqual(ctx.exception.code, 'PUBLISH_IMAGE_UNSUPPORTED')

    def test_size_limit_failure_and_corrupt_or_mismatched_png_rejected(self):
        png = make_png(600, 600, mode='RGB', color=(120, 90, 40))
        with self.assertRaises(PublishJPEGError) as ctx:
            convert_sns_png_to_publish_jpeg(png, max_bytes=1024)
        self.assertEqual(ctx.exception.code, 'PUBLISH_IMAGE_UNSUPPORTED')

        with self.assertRaises(PublishJPEGError) as ctx:
            convert_sns_png_to_publish_jpeg(png, expected_png_sha256='0' * 64)
        self.assertEqual(ctx.exception.code, 'INPUT_CHANGED')

        for bad in (b'', b'\xff\xd8\xff\xd9', b'\x89PNG\r\n\x1a\ncorrupt'):
            with self.assertRaises(PublishJPEGError) as ctx:
                convert_sns_png_to_publish_jpeg(bad)
            self.assertEqual(ctx.exception.code, 'PUBLISH_IMAGE_UNSUPPORTED')

    async def test_bounded_converter_rejects_excess_concurrency(self):
        converter = PublishJPEGConverter(concurrency=1)
        await converter._slots.acquire()
        try:
            with self.assertRaises(PublishJPEGError) as ctx:
                await converter.convert(make_png(100, 100, mode='RGB', color=(1, 2, 3)))
            self.assertEqual(ctx.exception.code, 'PUBLISH_CONVERSION_BUSY')
        finally:
            converter._slots.release()
        await converter.aclose()
        with self.assertRaises(PublishJPEGError) as ctx:
            await converter.convert(make_png(100, 100, mode='RGB', color=(1, 2, 3)))
        self.assertEqual(ctx.exception.code, 'PUBLICATION_UNAVAILABLE')


class PublishAssetAndApprovalAPITests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.now = datetime.now(timezone.utc)
        self.actor = uuid4()
        self.other_actor = uuid4()
        self.store, self.job = BINDING.store_id, BINDING.job_id
        self.snapshot = make_snapshot(self.now)
        self.png_bytes = make_png(1080, 1080, mode='RGBA')
        self.png_sha = hashlib.sha256(self.png_bytes).hexdigest()
        self.view = {
            'state': 'stored',
            'current_revision': 1,
            'confirmed_revision': 1,
            'publish_eligible': True,
            'channels': [{'channel': 'sns', 'state': 'stored', 'attempt': 1}],
            'confirmed_result': {
                'revision': 1,
                'instagram_caption': 'Owner confirmed caption',
                'hashtags': ['#trucksekwon', '#foodtruck'],
            },
            'assets': {
                'sns_final': SimpleNamespace(
                    sha256=self.png_sha,
                    content_type='image/png',
                    byte_length=len(self.png_bytes),
                ),
            },
        }
        self.r2_objects: dict[str, bytes] = {}
        self.r2_puts: list[str] = []
        self.r2_gets: list[str] = []

        def r2_handler(request: httpx.Request) -> httpx.Response:
            prefix = f'/{PUBLISH_BUCKET}/'
            self.assertTrue(request.url.path.startswith(prefix))
            key = request.url.path[len(prefix):]
            if request.method == 'GET':
                self.r2_gets.append(key)
                if key not in self.r2_objects:
                    return httpx.Response(404)
                return httpx.Response(
                    200,
                    content=self.r2_objects[key],
                    headers={'content-type': 'image/jpeg'},
                )
            if request.method == 'PUT':
                self.assertEqual(request.headers.get('if-none-match'), '*')
                self.assertEqual(request.headers.get('content-type'), 'image/jpeg')
                self.r2_puts.append(key)
                if key in self.r2_objects:
                    return httpx.Response(412)
                self.r2_objects[key] = request.content
                return httpx.Response(200)
            return httpx.Response(405)

        async def issue_creds(key: str, _remaining: float) -> WriteCredentials:
            return WriteCredentials(
                object_key=key,
                access_key_id='testaccesskey1234',
                secret_access_key='testsecretkey1234567890abcdef',
                session_token='testsessiontoken1234567890',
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

        self.fake_db = FakeApproverDB(self.snapshot, store_id=self.store, job_id=self.job)
        self.fake_db.now = self.now
        self.results = SimpleNamespace(owner_status=AsyncMock(side_effect=self._owner_status))
        self.owner_images = SimpleNamespace(get=AsyncMock(return_value=self.png_bytes))
        self.converter = PublishJPEGConverter(concurrency=2)
        self.approval_service = ApprovalIssuerService(
            results=self.results,
            owner_result_images=self.owner_images,
            approver_db=FakeApproverDatabase(self.fake_db),
            publish_storage=self.storage,
            publish_read_storage=self.storage,
            account=ACCOUNT,
            converter=self.converter,
            approval_ttl_seconds=3600,
            reservation_seconds=300,
            clock=lambda: self.now,
        )

        # Keep existing PR #114 endpoints mounted alongside new routes.
        self.instagram_service = SimpleNamespace(
            status=AsyncMock(return_value={'state': 'prepared', 'caption': 'c', 'plan_hash': 'a' * 64,
                                           'revision': 1, 'image_sha256': 'b' * 64, 'media_id': None}),
            prepare=AsyncMock(),
            approve=AsyncMock(),
        )
        self.current_actor = self.actor
        self.app = result_app(empty_lifespan)
        self.app.state.runtime = OwnerRuntime(
            SimpleNamespace(verify=AsyncMock(side_effect=lambda _token: AuthenticatedUser(self.current_actor, 0))),
            self.results,
        )
        self.app.include_router(instagram_router(self.instagram_service, approval_service=self.approval_service))
        self.base_path = f'/owner/stores/{self.store}/ad-jobs/{self.job}/instagram'
        self.client = await self.enterAsyncContext(
            httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url='https://owner.example.invalid')
        )
        self.auth = {'Authorization': 'Bearer local-test-token'}

    async def _owner_status(self, actor, store_id, job_id, *, include_assets=False):
        if actor != self.actor or store_id != self.store or job_id != self.job:
            raise OwnerError('JOB_NOT_FOUND')
        return self.view

    async def test_full_publish_asset_preview_approval_revoke_reapprove_flow(self):
        # 1. Create publish asset (201)
        resp = await self.client.post(self.base_path + '/publish-asset', headers=self.auth)
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.headers['cache-control'], 'no-store')
        body = resp.json()
        self.assertFalse(body['replayed'])
        item = body['item']
        self.assertEqual(item['content_type'], 'image/jpeg')
        self.assertEqual(item['source_png_sha256'], self.png_sha)
        self.assertEqual(item['preview_uri'], self.base_path + '/publish-asset/content')
        self.assertEqual(len(self.r2_puts), 1)
        expected_key = f"stores/{self.store}/publish-jpegs/{item['id']}/{item['asset_sha256']}.jpg"
        self.assertEqual(self.r2_puts[0], expected_key)
        self.assertIn(expected_key, self.r2_objects)

        # 2. Idempotent replay (200, no extra R2 PUT)
        replay = await self.client.post(self.base_path + '/publish-asset', headers=self.auth)
        self.assertEqual(replay.status_code, 200)
        self.assertTrue(replay.json()['replayed'])
        self.assertEqual(replay.json()['item'], item)
        self.assertEqual(len(self.r2_puts), 1)

        # 3. Preview JPEG content (200 image/jpeg, no-store, nosniff)
        preview = await self.client.get(self.base_path + '/publish-asset/content', headers=self.auth)
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.headers['content-type'], 'image/jpeg')
        self.assertEqual(preview.headers['cache-control'], 'no-store')
        self.assertEqual(preview.headers['x-content-type-options'], 'nosniff')
        self.assertEqual(hashlib.sha256(preview.content).hexdigest(), item['asset_sha256'])

        # 4. Issue explicit approval (201)
        approval_payload = {
            'revision': item['revision'],
            'sns_attempt': item['sns_attempt'],
            'publish_asset_id': item['id'],
            'publish_asset_sha256': item['asset_sha256'],
            'source_png_sha256': item['source_png_sha256'],
            'caption_sha256': item['caption_sha256'],
        }
        approved = await self.client.post(
            self.base_path + '/approval',
            headers={**self.auth, 'Idempotency-Key': 'owner-approval-key-0001'},
            json=approval_payload,
        )
        self.assertEqual(approved.status_code, 201)
        self.assertEqual(approved.headers['cache-control'], 'no-store')
        approval_body = approved.json()
        self.assertFalse(approval_body['replayed'])
        approval_item = approval_body['item']
        self.assertEqual(approval_item['publish_asset_id'], item['id'])
        self.assertIsNone(approval_item['revoked_at'])

        # 5. Idempotent approval replay (200)
        approved_replay = await self.client.post(
            self.base_path + '/approval',
            headers={**self.auth, 'Idempotency-Key': 'owner-approval-key-0001'},
            json=approval_payload,
        )
        self.assertEqual(approved_replay.status_code, 200)
        self.assertTrue(approved_replay.json()['replayed'])
        self.assertEqual(approved_replay.json()['item']['approval_id'], approval_item['approval_id'])

        # 6. Verify approved_input() compatibility with newly issued approval row
        stored_row = self.fake_db.approvals[UUID(approval_item['approval_id'])]
        approved_src = approved_input(self.actor, self.store, self.job, ACCOUNT, self.view, stored_row, self.snapshot)
        self.assertEqual(approved_src.spec.items[0].asset_id, UUID(item['id']))
        self.assertEqual(approved_src.spec.items[0].asset_sha256, item['asset_sha256'])

        # 7. Revoke approval (204), then second revoke returns 404
        revoked = await self.client.delete(self.base_path + '/approval', headers=self.auth)
        self.assertEqual(revoked.status_code, 204)
        self.assertEqual(revoked.headers['cache-control'], 'no-store')
        revoked_again = await self.client.delete(self.base_path + '/approval', headers=self.auth)
        self.assertEqual(revoked_again.status_code, 404)

        # 8. Re-approve after revocation succeeds with a new approval_id (201)
        reapproved = await self.client.post(
            self.base_path + '/approval',
            headers=self.auth,
            json=approval_payload,
        )
        self.assertEqual(reapproved.status_code, 201)
        self.assertNotEqual(reapproved.json()['item']['approval_id'], approval_item['approval_id'])

        # 9. Existing GET /instagram contract untouched
        status_resp = await self.client.get(self.base_path, headers=self.auth)
        self.assertEqual(status_resp.status_code, 200)
        self.assertEqual(status_resp.json()['state'], 'prepared')

    async def test_six_field_binding_mismatch_and_extra_client_fields_rejected(self):
        created = (await self.client.post(self.base_path + '/publish-asset', headers=self.auth)).json()['item']
        valid_payload = {
            'revision': created['revision'],
            'sns_attempt': created['sns_attempt'],
            'publish_asset_id': created['id'],
            'publish_asset_sha256': created['asset_sha256'],
            'source_png_sha256': created['source_png_sha256'],
            'caption_sha256': created['caption_sha256'],
        }
        # Any tampered field among the 6 bindings must return 409 INPUT_CHANGED.
        tamper_cases = [
            {'revision': 2},
            {'sns_attempt': 2},
            {'publish_asset_id': str(uuid4())},
            {'publish_asset_sha256': '0' * 64},
            {'source_png_sha256': '1' * 64},
            {'caption_sha256': '2' * 64},
        ]
        for delta in tamper_cases:
            resp = await self.client.post(
                self.base_path + '/approval',
                headers=self.auth,
                json={**valid_payload, **delta},
            )
            self.assertEqual(resp.status_code, 409, delta)
            self.assertEqual(resp.json()['error']['code'], 'INPUT_CHANGED')

        # Extra server-owned fields must return 400 VALIDATION_ERROR.
        for forbidden in ('account_id', 'approved_by', 'valid_until', 'input_snapshot_sha256', 'object_key', 'url'):
            resp = await self.client.post(
                self.base_path + '/approval',
                headers=self.auth,
                json={**valid_payload, forbidden: 'injected'},
            )
            self.assertEqual(resp.status_code, 400, forbidden)
            self.assertEqual(resp.json()['error']['code'], 'VALIDATION_ERROR')

        # Invalid Idempotency-Key or non-empty body on /publish-asset returns 400.
        bad_key = await self.client.post(
            self.base_path + '/approval',
            headers={**self.auth, 'Idempotency-Key': 'short'},
            json=valid_payload,
        )
        self.assertEqual(bad_key.status_code, 400)
        bad_body = await self.client.post(
            self.base_path + '/publish-asset',
            headers=self.auth,
            content=b'{"unexpected":true}',
        )
        self.assertEqual(bad_body.status_code, 400)

    async def test_blocking_request_states_prevent_approval_and_revocation(self):
        created = (await self.client.post(self.base_path + '/publish-asset', headers=self.auth)).json()['item']
        payload = {
            'revision': created['revision'],
            'sns_attempt': created['sns_attempt'],
            'publish_asset_id': created['id'],
            'publish_asset_sha256': created['asset_sha256'],
            'source_png_sha256': created['source_png_sha256'],
            'caption_sha256': created['caption_sha256'],
        }
        self.assertEqual((await self.client.post(self.base_path + '/approval', headers=self.auth, json=payload)).status_code, 201)

        # During sending: issue -> 409 PUBLICATION_ALREADY_IN_PROGRESS, delete -> 409 PUBLICATION_CONFIRMATION_PENDING.
        self.fake_db.blocking_states = ['sending']
        r_issue = await self.client.post(self.base_path + '/approval', headers=self.auth, json=payload)
        self.assertEqual(r_issue.status_code, 409)
        self.assertEqual(r_issue.json()['error']['code'], 'PUBLICATION_ALREADY_IN_PROGRESS')
        r_del = await self.client.delete(self.base_path + '/approval', headers=self.auth)
        self.assertEqual(r_del.status_code, 409)
        self.assertEqual(r_del.json()['error']['code'], 'PUBLICATION_CONFIRMATION_PENDING')

        # During unknown / published_id_unknown / published: both blocked with PUBLICATION_CONFIRMATION_PENDING.
        for state in ('unknown', 'published_id_unknown', 'published'):
            self.fake_db.blocking_states = [state]
            r_issue = await self.client.post(self.base_path + '/approval', headers=self.auth, json=payload)
            self.assertEqual(r_issue.status_code, 409)
            self.assertEqual(r_issue.json()['error']['code'], 'PUBLICATION_CONFIRMATION_PENDING')
            r_del = await self.client.delete(self.base_path + '/approval', headers=self.auth)
            self.assertEqual(r_del.status_code, 409)
            self.assertEqual(r_del.json()['error']['code'], 'PUBLICATION_CONFIRMATION_PENDING')

    async def test_archive_unauthorized_and_mid_read_revocation_blocked(self):
        # Missing auth -> 401 on all 4 new endpoints.
        for method, suffix in (
            ('POST', '/publish-asset'),
            ('GET', '/publish-asset/content'),
            ('POST', '/approval'),
            ('DELETE', '/approval'),
        ):
            r = await self.client.request(method, self.base_path + suffix)
            self.assertEqual(r.status_code, 401, (method, suffix))

        # Archive or non-publish-eligible -> 404.
        self.view['mode'] = 'archive'
        self.view['publish_eligible'] = False
        r = await self.client.post(self.base_path + '/publish-asset', headers=self.auth)
        self.assertEqual(r.status_code, 404)
        self.view.pop('mode')
        self.view['publish_eligible'] = True

        # Unauthorized other actor -> 404.
        self.current_actor = self.other_actor
        self.assertEqual((await self.client.post(self.base_path + '/publish-asset', headers=self.auth)).status_code, 404)
        self.current_actor = self.actor

        # Create asset, then simulate membership revocation during R2 GET in /publish-asset/content.
        self.assertEqual((await self.client.post(self.base_path + '/publish-asset', headers=self.auth)).status_code, 201)
        calls = {'count': 0}

        async def revoke_on_second_call(actor, store_id, job_id, *, include_assets=False):
            calls['count'] += 1
            if calls['count'] >= 2:
                raise OwnerError('JOB_NOT_FOUND')
            return self.view

        self.results.owner_status = AsyncMock(side_effect=revoke_on_second_call)
        r_content = await self.client.get(self.base_path + '/publish-asset/content', headers=self.auth)
        self.assertEqual(r_content.status_code, 404)
        self.assertNotIn(b'\xff\xd8\xff', r_content.content)

    async def test_pending_recovery_after_db_complete_failure_reuses_r2_object(self):
        self.fake_db.fail_complete = True
        first = await self.client.post(self.base_path + '/publish-asset', headers=self.auth)
        self.assertEqual(first.status_code, 503)
        self.assertEqual(len(self.r2_puts), 1)
        # Pending row remains in DB.
        self.assertEqual(len(self.fake_db.publish_assets), 1)
        only_row = next(iter(self.fake_db.publish_assets.values()))
        self.assertIsNone(only_row['stored_at'])

        # Retry after DB recovers: R2 GET observes existing object, 0 extra PUTs, completes same row.
        self.fake_db.fail_complete = False
        second = await self.client.post(self.base_path + '/publish-asset', headers=self.auth)
        self.assertEqual(second.status_code, 201)
        self.assertEqual(second.json()['item']['id'], str(only_row['id']))
        self.assertEqual(len(self.r2_puts), 1)

    def test_artifact_key_and_payload_validator(self):
        store_id, asset_id = uuid4(), uuid4()
        sha = 'a' * 64
        artifact = PublishAssetArtifact(byte_length=10, sha256=sha)
        binding = PublishAssetBinding(store_id=store_id, asset_id=asset_id, asset_sha256=sha)
        self.assertEqual(
            artifact.object_key(binding),
            f'stores/{store_id}/publish-jpegs/{asset_id}/{sha}.jpg',
        )
        with self.assertRaises(PublicationError):
            validate_approval_payload({'revision': True})
        content, cap_sha, snap_sha, end_at = compute_publish_content(
            self.store, self.view['confirmed_result'], self.snapshot,
        )
        self.assertEqual(cap_sha, fingerprint(content))
        self.assertEqual(snap_sha, fingerprint(self.snapshot))
        self.assertGreater(end_at, self.now)
