"""Backfill is read-only by default; failed or skipped candidates remain traceable."""
from contextlib import asynccontextmanager
import hashlib
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from app.services.storage import R2PrivateStore
from app.services.store_thumbnails import RenderedThumbnail

spec = importlib.util.spec_from_file_location(
    'thumbnail_backfill', Path(__file__).resolve().parents[1] / 'scripts/backfill_store_public_thumbnails.py')
backfill = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backfill)


class BackfillTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.sid, self.source_id = uuid4(), uuid4()
        self.body = b'\xff\xd8synthetic-source\xff\xd9'
        digest = hashlib.sha256(self.body).hexdigest()
        self.candidate = dict(store_id=self.sid, store_name='Synthetic store', source_asset_id=self.source_id,
                              content_type='image/jpeg', byte_length=len(self.body), sha256=digest)
        self.conn = SimpleNamespace(
            fetch=AsyncMock(return_value=[self.candidate]),
            fetchrow=AsyncMock(return_value=dict(photo_asset_id=self.source_id, thumbnail_asset_id=None)),
            execute=AsyncMock(),
        )

        @asynccontextmanager
        async def transaction():
            yield

        @asynccontextmanager
        async def acquire(**kwargs):
            yield self.conn

        self.conn.transaction = transaction
        self.pool = SimpleNamespace(acquire=acquire)
        endpoint = 'https://' + '0' * 32 + '.r2.cloudflarestorage.com'
        self.source = R2PrivateStore(endpoint, 'quokka-dev-owner-sources', None, max_bytes=1048576)
        self.target = R2PrivateStore(endpoint, 'quokka-dev-store-thumbnails', None, max_bytes=1048576)
        self.source.fetch = AsyncMock(return_value=self.body)
        self.target.ensure = AsyncMock(return_value={})

        def factory(name):
            @asynccontextmanager
            async def storage():
                yield self.source if name == 'OWNER_SOURCE_STORAGE_FACTORY' else self.target
            return storage

        for target, replacement in (
            ('load_database_settings', lambda **kwargs: SimpleNamespace(connect_timeout=1)),
            ('open_database', AsyncMock(return_value=self.pool)),
            ('close_database', AsyncMock()),
            ('_load_factory', factory),
            ('render_public_thumbnail_jpeg', lambda *args, **kwargs: RenderedThumbnail(self.body, digest, len(self.body), 1, 1)),
        ):
            patcher = patch.object(backfill, target, replacement)
            patcher.start()
            self.addCleanup(patcher.stop)

    async def test_dry_run_never_reads_r2_or_writes_db(self):
        self.assertEqual(await backfill.run_backfill(apply=False, store_id=self.sid, timeout_seconds=5), 0)
        self.source.fetch.assert_not_awaited()
        self.target.ensure.assert_not_awaited()
        self.conn.execute.assert_not_awaited()

    async def test_success_marks_link_after_transaction_exit(self):
        with self.assertLogs('app.services.store_thumbnails', level='INFO') as logs:
            result = await backfill.run_backfill(apply=True, store_id=self.sid, timeout_seconds=5)
        self.assertEqual(result, 0)
        self.assertIn('event=linked', '\n'.join(logs.output))
        self.assertEqual(self.target.ensure.await_count, 1)
        self.assertTrue(any(call.args[0].startswith('UPDATE public.stores') for call in self.conn.execute.call_args_list))

    async def test_concurrent_change_keeps_candidate_trace_and_skips_link(self):
        self.conn.fetchrow.return_value = dict(photo_asset_id=uuid4(), thumbnail_asset_id=None)
        with self.assertLogs('app.services.store_thumbnails', level='WARNING') as logs:
            result = await backfill.run_backfill(apply=True, store_id=self.sid, timeout_seconds=5)
        self.assertEqual(result, 0)
        self.assertIn('event=link_skipped', '\n'.join(logs.output))
        self.assertEqual(self.conn.execute.await_count, 1)  # only the advisory lock

    async def test_failed_commit_is_uncertain_and_never_claimed_linked(self):
        @asynccontextmanager
        async def uncertain_transaction():
            yield
            raise RuntimeError('Synthetic lost commit response')

        self.conn.transaction = uncertain_transaction
        with self.assertLogs('app.services.store_thumbnails', level='WARNING') as logs:
            result = await backfill.run_backfill(apply=True, store_id=self.sid, timeout_seconds=5)
        self.assertEqual(result, 1)
        output = '\n'.join(logs.output)
        self.assertIn('event=link_uncertain', output)
        self.assertNotIn('event=linked ', output)
