"""Real SQL source contexts with fake connections: no database or external APIs."""

import asyncio
import unittest
from dataclasses import replace
from unittest.mock import AsyncMock, patch

import asyncpg

from app.api.public_read import database_page
from app.core.cursor import CursorCodec
from app.security.public_read_db import RoleAudit
from app.services.public_read import ReadQuery
from app.services.public_read_source import PublicReadRequest, PublicReadRuntime, ReadSourceUnavailable
from app.services.public_read_sql import SQLPublicReadReader, SQLPublicReadSource
from test_database import fake_pool
from test_public_read_api import NOW, snapshot


class SQLPublicReadLifecycleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.pool, self.connection, self.lease, self.transaction = fake_pool()
        self.source = SQLPublicReadSource(self.pool, acquire_timeout=0.1)
        self.query = ReadQuery(limit=1)
        self.intent = PublicReadRequest("list", NOW, query=self.query)
        self.metadata = snapshot()
        self.audit_patch = patch("app.services.public_read_sql.audit_public_reader",
            AsyncMock(return_value=RoleAudit(())))
        self.audit = self.audit_patch.start()
        self.addCleanup(self.audit_patch.stop)

    async def test_normal_request_releases_transaction_and_pool_lease(self):
        with patch.object(SQLPublicReadReader, "prepare", AsyncMock()):
            async with self.source.open(self.intent) as reader:
                self.assertIs(reader.connection, self.connection)
        self.pool.acquire.assert_called_once_with(timeout=0.1)
        self.connection.transaction.assert_called_once_with(isolation="repeatable_read", readonly=True)
        self.transaction.__aexit__.assert_awaited_once_with(None, None, None)
        self.lease.__aexit__.assert_awaited_once_with(None, None, None)
        self.pool.close.assert_not_awaited()  # The application owns the pool lifetime.

    async def test_acquire_timeout_is_safe_unavailable_and_does_not_enter_transaction(self):
        self.lease.__aenter__.side_effect = TimeoutError("synthetic-private-host")
        with self.assertRaises(ReadSourceUnavailable) as caught:
            async with self.source.open(self.intent):
                self.fail("Acquisition must fail.")
        self.assertNotIn("synthetic-private-host", str(caught.exception))
        self.connection.transaction.assert_not_called()

    async def test_driver_failure_rolls_back_returns_lease_and_allows_next_request(self):
        with patch.object(SQLPublicReadReader, "prepare", AsyncMock(side_effect=asyncpg.PostgresError("synthetic-private-sql"))):
            with self.assertRaises(ReadSourceUnavailable) as caught:
                async with self.source.open(self.intent):
                    pass
        self.assertNotIn("synthetic-private-sql", str(caught.exception))
        self.assertIs(self.transaction.__aexit__.call_args.args[0], asyncpg.PostgresError)
        self.lease.__aexit__.assert_awaited_once()
        with patch.object(SQLPublicReadReader, "prepare", AsyncMock()):
            async with self.source.open(self.intent):
                pass
        self.assertEqual(self.lease.__aexit__.await_count, 2)

    async def test_preflight_rejection_returns_lease_without_business_reads(self):
        self.audit.return_value = RoleAudit(("RESTRICTED_LOGIN_REQUIRED",))
        with patch.object(SQLPublicReadReader, "prepare", AsyncMock()) as prepared:
            with self.assertRaises(ReadSourceUnavailable):
                async with self.source.open(self.intent):
                    pass
        prepared.assert_not_awaited()
        self.transaction.__aexit__.assert_awaited_once()
        self.lease.__aexit__.assert_awaited_once()

    async def test_source_deadline_cancels_sql_and_returns_lease_before_unavailable(self):
        cancelled = asyncio.Event()
        async def prepare(reader):
            reader.metadata = self.metadata
        async def blocked_snapshot(reader, position):
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()
        runtime = PublicReadRuntime(self.source, CursorCodec(b"synthetic-lifecycle-key" * 2, "test", "v1", lambda: NOW), 0.02)
        with (patch.object(SQLPublicReadReader, "prepare", prepare),
              patch.object(SQLPublicReadReader, "snapshot", blocked_snapshot)):
            with self.assertRaises(ReadSourceUnavailable):
                await database_page(runtime, "list", query=self.query, values={})
        self.assertTrue(cancelled.is_set())
        self.assertIs(self.transaction.__aexit__.call_args.args[0], asyncio.CancelledError)
        self.lease.__aexit__.assert_awaited_once()
        # The same fake pool remains reusable after cancellation.
        with (patch.object(SQLPublicReadReader, "prepare", prepare),
              patch.object(SQLPublicReadReader, "snapshot", AsyncMock(return_value=self.metadata))):
            data, now = await database_page(replace(runtime, source_timeout=1), "list", query=self.query, values={})
        self.assertIs(data, self.metadata)
        self.assertEqual(now, NOW)
        self.assertEqual(self.lease.__aenter__.await_count, self.lease.__aexit__.await_count)

    async def test_caller_cancellation_propagates_after_returning_transaction_and_lease(self):
        entered = asyncio.Event()
        async def blocked_prepare():
            entered.set()
            await asyncio.Event().wait()
        async def request():
            async with self.source.open(self.intent):
                self.fail("The request must be cancelled.")
        with patch.object(SQLPublicReadReader, "prepare", AsyncMock(side_effect=blocked_prepare)):
            task = asyncio.create_task(request())
            await asyncio.wait_for(entered.wait(), 1)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertIs(self.transaction.__aexit__.call_args.args[0], asyncio.CancelledError)
        self.lease.__aexit__.assert_awaited_once()
        self.pool.close.assert_not_awaited()
