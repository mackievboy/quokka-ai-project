"""Combined catalog read bounds, semantics and cleanup; no real DB or API."""

import asyncio
import json
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

import httpx
from fastapi import FastAPI

from app.api.public_read import create_public_read_router, database_page
from app.core.cursor import CursorCodec
from app.security.public_read_db import RoleAudit
from app.services.public_read import InvalidReadData, ReadQuery
from app.services.public_read_source import PublicReadRequest, PublicReadRuntime, ReadSourceUnavailable
from app.services.public_read_sql import CATALOG_LIMIT, CATALOG_SQL, SQLPublicReadReader, SQLPublicReadSource
from test_database import fake_pool

NOW = datetime(2026, 12, 7, tzinfo=timezone.utc)
VERSION = str(UUID(int=100))
CATEGORIES = [dict(code="food", name="Food", is_active=True),
              dict(code="hidden", name="Hidden", is_active=False)]
REGIONS = [dict(code="city", name="City", level="sido", parent_code=None, is_active=False),
           dict(code="district", name="District", level="sigungu", parent_code="city", is_active=True)]


def catalog_record(*, categories=CATEGORIES, regions=REGIONS, versions=None):
    return {name: json.dumps(rows) for name, rows in dict(categories=categories, regions=regions,
        versions=[dict(version=VERSION)] if versions is None else versions).items()}


class SQLCatalogTests(unittest.IsolatedAsyncioTestCase):
    def reader(self, record, *, operation="list"):
        connection = MagicMock()
        connection.fetch = AsyncMock()
        connection.fetchrow = AsyncMock(return_value=record)
        connection.fetchval = AsyncMock(return_value=True)
        return SQLPublicReadReader(connection, PublicReadRequest(operation, NOW,
            store_id=UUID(int=1) if operation != "list" else None,
            query=ReadQuery() if operation == "list" else None,
            limit=1 if operation == "menus" else None))

    async def test_one_roundtrip_preserves_names_version_and_inactive_hierarchy(self):
        reader = self.reader(catalog_record())
        await reader.prepare()
        reader.connection.fetchrow.assert_awaited_once_with(CATALOG_SQL, CATALOG_LIMIT + 1)
        reader.connection.fetch.assert_not_awaited()
        reader.connection.fetchval.assert_not_awaited()
        self.assertEqual(reader.metadata.category_names, {"food": "Food"})
        self.assertEqual(reader.metadata.region_names, {"city": "City", "district": "District"})
        self.assertEqual(reader.metadata.catalog.version, VERSION)
        self.assertEqual(len(reader.metadata.catalog.regions), 2)
        self.assertFalse(reader.metadata.catalog.enabled("district"))

    async def test_empty_categories_and_regions_remain_valid_with_one_version(self):
        reader = self.reader(catalog_record(categories=[], regions=[]))
        await reader.prepare()
        self.assertEqual(reader.metadata.category_names, {})
        self.assertEqual(reader.metadata.region_names, {})
        self.assertEqual(reader.metadata.catalog.regions, ())

    async def test_each_catalog_limit_accepts_boundary_and_rejects_one_more(self):
        categories = [dict(code=f"food{i}", name="Food", is_active=True) for i in range(CATALOG_LIMIT)]
        regions = [dict(code=f"city{i}", name="City", level="sido", parent_code=None, is_active=True)
                   for i in range(CATALOG_LIMIT)]
        reader = self.reader(catalog_record(categories=categories, regions=regions))
        await reader.prepare()
        self.assertEqual(len(reader.metadata.category_names), CATALOG_LIMIT)
        self.assertEqual(len(reader.metadata.catalog.regions), CATALOG_LIMIT)
        for oversized in (dict(categories=categories + [categories[0]]),
                          dict(regions=regions + [regions[0]])):
            with self.subTest(kind=next(iter(oversized))):
                reader = self.reader(catalog_record(**oversized), operation="menus")
                with self.assertRaises(InvalidReadData):
                    await reader.prepare()
                reader.connection.fetchval.assert_not_awaited()

    async def test_missing_or_duplicate_version_fails_before_parent_lookup(self):
        for versions in ([], [dict(version=VERSION)] * 2):
            reader = self.reader(catalog_record(versions=versions), operation="detail")
            with self.assertRaises(InvalidReadData):
                await reader.prepare()
            self.assertEqual(reader.connection.fetchrow.await_count, 1)

    async def test_inactive_invalid_hierarchy_is_still_rejected(self):
        orphan = dict(code="orphan", name="Orphan", level="sigungu", parent_code="missing", is_active=False)
        reader = self.reader(catalog_record(regions=[orphan]))
        with self.assertRaises(InvalidReadData):
            await reader.prepare()

    async def test_invalid_json_or_nonarray_is_safe_invalid_data(self):
        for invalid in (None, "synthetic-invalid-json", "null", "{}"):
            record = catalog_record()
            record["categories"] = invalid
            with self.subTest(value=invalid), self.assertRaises(InvalidReadData) as caught:
                await self.reader(record).prepare()
            self.assertNotIn("synthetic-invalid-json", str(caught.exception))

    async def test_catalog_follows_audit_and_is_read_again_on_each_request(self):
        pool, connection, lease, transaction = fake_pool()
        connection.fetchrow = AsyncMock(return_value=catalog_record())
        source = SQLPublicReadSource(pool)
        request = PublicReadRequest("list", NOW, query=ReadQuery())

        async def allowed(current):
            self.assertIs(current, connection)
            transaction.__aenter__.assert_awaited()
            connection.fetchrow.assert_not_awaited()
            return RoleAudit(())

        with patch("app.services.public_read_sql.audit_public_reader", side_effect=allowed):
            async with source.open(request) as first:
                self.assertEqual(first.metadata.catalog.version, VERSION)
        changed = str(UUID(int=101))
        connection.fetchrow.return_value = catalog_record(versions=[dict(version=changed)])
        with patch("app.services.public_read_sql.audit_public_reader", AsyncMock(return_value=RoleAudit(()))):
            async with source.open(request) as second:
                self.assertEqual(second.metadata.catalog.version, changed)
        self.assertEqual(connection.fetchrow.await_count, 2)
        self.assertEqual(first.metadata.catalog.version, VERSION)
        connection.transaction.assert_called_with(isolation="repeatable_read", readonly=True)
        connection.fetchrow.reset_mock()
        with patch("app.services.public_read_sql.audit_public_reader",
                   AsyncMock(return_value=RoleAudit(("PRIVILEGED_ROLE",)))):
            with self.assertRaises(ReadSourceUnavailable):
                async with source.open(request):
                    self.fail("Privilege gate must reject the request.")
        connection.fetchrow.assert_not_awaited()
        self.assertEqual(lease.__aenter__.await_count, lease.__aexit__.await_count)

    async def test_catalog_timeout_releases_transaction_and_pool_can_be_reused(self):
        pool, connection, lease, transaction = fake_pool()
        cancelled = asyncio.Event()

        async def blocked(*args):
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        connection.fetchrow = AsyncMock(side_effect=blocked)
        runtime = PublicReadRuntime(SQLPublicReadSource(pool),
            CursorCodec(b"synthetic-catalog-key" * 2, "test", "v1", lambda: NOW), 0.02)
        with patch("app.services.public_read_sql.audit_public_reader", AsyncMock(return_value=RoleAudit(()))):
            with self.assertRaises(ReadSourceUnavailable):
                await database_page(runtime, "list", query=ReadQuery(), values={})
            self.assertTrue(cancelled.is_set())
            self.assertIs(transaction.__aexit__.call_args.args[0], asyncio.CancelledError)
            lease.__aexit__.assert_awaited_once()
            connection.fetchrow.side_effect = None
            connection.fetchrow.return_value = catalog_record()
            async with runtime.source.open(PublicReadRequest("list", NOW, query=ReadQuery())) as reader:
                self.assertEqual(reader.metadata.catalog.version, VERSION)
        self.assertEqual(lease.__aenter__.await_count, lease.__aexit__.await_count)

    async def test_missing_catalog_version_returns_existing_503_no_store(self):
        pool, connection, lease, transaction = fake_pool()
        connection.fetchrow = AsyncMock(return_value=catalog_record(versions=[]))
        runtime = PublicReadRuntime(SQLPublicReadSource(pool),
            CursorCodec(b"synthetic-catalog-key" * 2, "test", "v1", lambda: NOW))
        app = FastAPI()
        app.include_router(create_public_read_router(runtime))
        with patch("app.services.public_read_sql.audit_public_reader", AsyncMock(return_value=RoleAudit(()))):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="https://test.invalid") as client:
                response = await client.get("/stores")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "SERVICE_UNAVAILABLE")
        self.assertEqual(response.headers["cache-control"], "no-store")
        lease.__aexit__.assert_awaited_once()
        self.assertIs(transaction.__aexit__.call_args.args[0], InvalidReadData)
