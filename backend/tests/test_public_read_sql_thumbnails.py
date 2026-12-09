"""Thumbnail projection, request bounds and audit cleanup without external DB I/O."""

import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

from app.api.public_read import database_page
from app.core.cursor import CursorCodec
from app.security.public_read_db import IDENTITY_SQL, ROLES_METADATA_SQL
from app.services.public_read import ReadQuery
from app.services.public_read_source import PublicReadRequest, PublicReadRuntime, ReadSourceUnavailable
from app.services.public_read_sql import SQLPublicReadReader, SQLPublicReadSource
from test_database import fake_pool
from test_public_read_db import MetadataConnection
from test_public_read_sql_catalog import NOW, catalog_record

SID, AID = UUID(int=1), UUID(int=801)


def store_row(identity=SID, asset=AID):
    return dict(id=identity, name="Food truck", description=None, category_code="food",
                base_region_code=None, created_at=NOW, matching_menu_name=None,
                is_open=None, distance_m=None, display_region=None,
                thumbnail_asset_id=asset)


class SQLThumbnailProjectionTests(unittest.IsolatedAsyncioTestCase):
    async def reader(self, operation, *, thumbnails=True, rows=None, sort="newest"):
        connection = MagicMock()
        connection.fetchrow = AsyncMock(side_effect=[catalog_record(), store_row() if rows is None else rows])
        connection.fetch = AsyncMock(side_effect=[rows if rows is not None else [store_row()], []]
                                     if operation == "list" else [[]])
        connection.fetchval = AsyncMock(return_value=True)
        request = PublicReadRequest(operation, NOW,
            store_id=SID if operation != "list" else None,
            query=ReadQuery(limit=2, sort=sort, latitude=37, longitude=127) if operation == "list" else None,
            limit=2 if operation == "menus" else None)
        reader = SQLPublicReadReader(connection, request, thumbnails=thumbnails)
        await reader.prepare()
        return reader

    async def test_list_combines_asset_projection_with_bounded_page_for_both_sorts(self):
        rows = [store_row(), store_row(UUID(int=2), None), store_row(UUID(int=3), UUID(int=803))]
        for sort, order in (("newest", "created_at DESC,id DESC"),
                            ("distance", "CASE WHEN distance_m IS NULL THEN 1 ELSE 0 END,COALESCE(distance_m,0),id")):
            reader = await self.reader("list", rows=rows, sort=sort)
            result = await reader.snapshot(None)
            self.assertEqual([s.thumbnail_asset_id for s in result.stores], [AID, None, UUID(int=803)])
            self.assertEqual(reader.connection.fetch.await_count, 2)  # page and complete schedules
            page, sessions = reader.connection.fetch.await_args_list
            self.assertEqual(page.args[8], 3)  # limit + 1 still bounds the inner page
            self.assertIn("FROM public.image_assets a WHERE a.store_id = page.id", page.args[0])
            self.assertTrue(page.args[0].rstrip().endswith("ORDER BY " + order))
            self.assertIn("FROM public.business_sessions", sessions.args[0])
            self.assertEqual(sessions.args[1], [r["id"] for r in rows])

    async def test_detail_uses_rls_filtered_asset_in_parent_query_without_an_extra_trip(self):
        for asset in (AID, None):
            reader = await self.reader("detail", rows=store_row(asset=asset))
            result = await reader.snapshot(None)
            self.assertEqual(result.stores[0].thumbnail_asset_id, asset)
            self.assertEqual(reader.connection.fetchrow.await_count, 2)  # catalog and parent
            self.assertIn("FROM public.image_assets", reader.connection.fetchrow.await_args.args[0])
            reader.connection.fetch.assert_awaited_once()
            self.assertIn("FROM public.business_sessions", reader.connection.fetch.await_args.args[0])

    async def test_missing_parent_and_empty_page_do_not_load_schedules(self):
        reader = await self.reader("detail")
        reader.parent, reader.parent_exists = None, False
        self.assertEqual((await reader.snapshot(None)).stores, ())
        reader.connection.fetch.assert_not_awaited()
        reader = await self.reader("list", rows=[])
        self.assertEqual((await reader.snapshot(None)).stores, ())
        reader.connection.fetch.assert_awaited_once()

    async def test_disabled_thumbnails_never_query_image_table_or_expose_projection(self):
        for operation in ("list", "detail"):
            reader = await self.reader(operation, thumbnails=False)
            result = await reader.snapshot(None)
            self.assertIsNone(result.stores[0].thumbnail_asset_id)
            for call in reader.connection.fetchrow.await_args_list + reader.connection.fetch.await_args_list:
                self.assertNotIn("image_assets", call.args[0])

    async def test_menus_only_checks_parent_and_does_not_load_thumbnail_projection(self):
        reader = await self.reader("menus")
        self.assertTrue(reader.parent_exists)
        reader.connection.fetchrow.assert_awaited_once()
        reader.connection.fetchval.assert_awaited_once()
        reader.connection.fetch.assert_not_awaited()

    async def test_combined_audit_timeout_returns_transaction_and_lease_then_rechecks(self):
        pool, connection, lease, transaction = fake_pool()
        metadata = MetadataConnection(thumbnails=True)
        cancelled = asyncio.Event()

        async def blocked(query, *args):
            if query == IDENTITY_SQL:
                return await metadata.fetchrow(query, *args)
            self.assertEqual(query, ROLES_METADATA_SQL)
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        connection.fetchrow = AsyncMock(side_effect=blocked)
        runtime = PublicReadRuntime(SQLPublicReadSource(pool, thumbnails=True),
            CursorCodec(b"synthetic-audit-timeout-key" * 2, "test", "v1", lambda: NOW), 0.02)
        with self.assertRaises(ReadSourceUnavailable):
            await database_page(runtime, "list", query=ReadQuery(), values={})
        self.assertTrue(cancelled.is_set())
        self.assertIs(transaction.__aexit__.call_args.args[0], asyncio.CancelledError)
        lease.__aexit__.assert_awaited_once()

        async def recovered(query, *args):
            if query in (IDENTITY_SQL, ROLES_METADATA_SQL):
                return await metadata.fetchrow(query, *args)
            return catalog_record()

        connection.fetchrow.side_effect = recovered
        async with runtime.source.open(PublicReadRequest("list", NOW, query=ReadQuery())):
            pass
        self.assertEqual(metadata.calls, [IDENTITY_SQL, IDENTITY_SQL, ROLES_METADATA_SQL])
        self.assertEqual(lease.__aenter__.await_count, lease.__aexit__.await_count)
