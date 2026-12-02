"""Transaction/page source HTTP regressions, no environment or actual DB."""

import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace
import unittest
from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.public_read import create_public_read_router
from app.core.cursor import CursorCodec
from app.services.public_read_source import PublicReadRuntime
from test_public_read_api import NOW, menu, snapshot, store


class PageSource:
    def __init__(self, data):
        self.data = data
        self.intents, self.positions = [], []
        self.closed = 0
        self.slow = False

    @asynccontextmanager
    async def open(self, intent):
        self.intents.append(intent)
        parent = next((s for s in self.data.stores if s.id == intent.store_id
            and s.public and s.public_eligible and not s.deleted), None)
        source = self

        class Reader:
            metadata = replace(source.data, stores=())
            parent_exists = parent is not None

            async def snapshot(self, position):
                source.positions.append(position)
                if source.slow:
                    await asyncio.sleep(10)
                if intent.operation == "detail":
                    return replace(source.data, stores=(parent,) if parent else ())
                return source.data

            async def menus(self, position):
                source.positions.append(position)
                return parent.menus

        try:
            yield Reader()
        finally:
            self.closed += 1


class PublicReadPageAPITests(unittest.TestCase):
    def setUp(self):
        self.source = PageSource(snapshot([store(1), store(2)]))
        self.clock_reads = 0

        def clock():
            self.clock_reads += 1
            return NOW

        runtime = PublicReadRuntime(self.source, CursorCodec(b"synthetic-page-source-key"*2,"test","v1",clock),source_timeout=0.03)
        app = FastAPI()
        app.include_router(create_public_read_router(runtime))
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.path = f"/stores/{UUID(int=1)}"

    def test_verified_positions_only_and_request_clock_once(self):
        first = self.client.get("/stores?limit=1")
        self.assertEqual(first.status_code, 200)
        self.assertEqual(self.source.positions, [None])
        second = self.client.get("/stores", params={"limit":1,"cursor":first.json()["next_cursor"]})
        self.assertEqual(second.status_code, 200)
        self.assertIsInstance(self.source.positions[1], tuple)
        self.assertEqual(self.clock_reads, 2)
        self.assertEqual(self.source.closed, 2)
        self.assertFalse(hasattr(self.source.intents[0], "cursor"))
        self.assertFalse(hasattr(self.source.intents[0], "secret"))

    def test_invalid_cursor_never_loads_business_page(self):
        response = self.client.get("/stores?cursor=synthetic-invalid")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "INVALID_CURSOR")
        self.assertEqual(self.source.positions, [])
        self.assertEqual(self.source.closed, 1)

    def test_hidden_menu_parent_precedes_all_cursor_checks(self):
        self.source.data = snapshot([store(public=False)])
        for cursor in ("", "x"*2049):
            response = self.client.get(self.path+"/menus", params={"cursor":cursor})
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json()["error"]["code"], "STORE_NOT_FOUND")
        self.assertEqual(self.source.positions, [])
        self.assertEqual(self.source.closed, 2)

    def test_menu_cursor_is_verified_before_page_fetch(self):
        response = self.client.get(self.path+"/menus?cursor=invalid")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.source.positions, [])

    def test_menu_continuation_and_nullable_price(self):
        self.source.data = snapshot([store(menus=(menu(1,price=0),menu(2,price=None)))])
        first = self.client.get(self.path+"/menus?limit=1")
        self.assertEqual(first.json()["items"][0]["price"], 0)
        second = self.client.get(self.path+"/menus",params={"limit":1,"cursor":first.json()["next_cursor"]})
        self.assertIsNone(second.json()["items"][0]["price"])
        self.assertIsNone(second.json()["next_cursor"])
        self.assertIsInstance(self.source.positions[1],tuple)

    def test_timeout_cancels_page_and_releases_context(self):
        self.source.slow = True
        response = self.client.get("/stores")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "SERVICE_UNAVAILABLE")
        self.assertEqual(self.source.closed, 1)
        self.assertEqual(response.headers["cache-control"], "no-store")

    def test_bad_query_rejected_before_opening_transaction(self):
        for query in ("limit=101", "latitude=0", "unexpected=private", "q=x&q=y"):
            self.assertEqual(self.client.get("/stores?"+query).status_code,400)
        self.assertEqual(self.source.intents, [])

    def test_detail_is_target_scoped_and_has_no_cursor_input(self):
        response = self.client.get(self.path)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()["item"]["id"],str(UUID(int=1)))
        self.assertEqual(self.source.intents[0].store_id,UUID(int=1))
        self.assertEqual(self.clock_reads,1)
