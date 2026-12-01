"""Pure read calculations over synthetic snapshots; no database or service calls."""

import dataclasses
import unittest
from datetime import datetime, timedelta, timezone
from uuid import UUID

from app.core.cursor import CursorCodec, InvalidCursor
from app.services.public_read import (InvalidQuery, InvalidReadData, Location, Menu,
    ReadQuery, Region, RegionCatalog, Session, Store, distance_m, list_stores, read_state)

NOW = datetime(2026, 12, 1, 14, tzinfo=timezone(timedelta(hours=9)))
CATALOG = RegionCatalog("test-v1", (Region("parent-a", "sido"), Region("unrelated-child", "sigungu", "parent-a"),
    Region("parent-b", "sido"), Region("other-child", "sigungu", "parent-b")))
LOC_A = Location("unrelated-child", "Synthetic place A", 0.0, 0.0)
LOC_B = Location("other-child", "Synthetic place B", 1.0, 1.0)


def session(number=1, **changes):
    return dataclasses.replace(Session(UUID(int=number), NOW - timedelta(hours=1),
        NOW + timedelta(hours=1), LOC_A), **changes)


def store(number=1, **changes):
    return dataclasses.replace(Store(UUID(int=number), "Example truck", "snack", NOW,
        (session(),), (Menu("Item"),), "parent-b"), **changes)


class PublicReadTests(unittest.TestCase):
    def setUp(self):
        self.codec = CursorCodec(b"fake-read-cursor-key" * 2, "test", "key-1", lambda: NOW)

    def page(self, stores=(), query=None, cursor=None, catalog=CATALOG):
        return list_stores(tuple(stores), query or ReadQuery(), catalog, frozenset({"snack", "dessert"}),
                           NOW, self.codec, cursor)

    def test_region_hierarchy_uses_parent_not_prefix(self):
        self.assertTrue(CATALOG.matches("unrelated-child", "parent-a"))
        self.assertFalse(CATALOG.matches("other-child", "parent-a"))
        self.assertFalse(CATALOG.matches("parent-a", "unrelated-child"))
        self.assertTrue(CATALOG.matches("unrelated-child", "unrelated-child"))
        self.assertFalse(CATALOG.matches(None, "parent-a"))
        self.assertTrue(CATALOG.matches(None, None))

    def test_catalog_invalid_hierarchy_and_duplicates(self):
        for regions in ((Region("x", "sido", "x"),), (Region("x", "sigungu", "missing"),),
                        (Region("x", "sido"), Region("x", "sido")),
                        (Region("x", "sigungu", "y"), Region("y", "sigungu", "x"))):
            with self.assertRaises(InvalidReadData):
                RegionCatalog("v", regions)

    def test_inactive_parent_disables_child(self):
        catalog = RegionCatalog("v", (Region("p", "sido", active=False), Region("c", "sigungu", "p")))
        self.assertFalse(catalog.enabled("c"))
        with self.assertRaises(InvalidQuery):
            catalog.matches(None, "c")
        with self.assertRaises(InvalidReadData):
            catalog.matches("c", None)

    def test_current_location_dominates_next_and_base(self):
        truck = store(sessions=(session(), session(2, start_at=NOW + timedelta(hours=2),
                      end_at=NOW + timedelta(hours=3), location=LOC_B)))
        state = read_state(truck, NOW)
        self.assertTrue(state.is_open)
        self.assertEqual(state.source, "current_session")
        self.assertEqual(state.location, LOC_A)
        self.assertEqual(len(self.page([truck], ReadQuery(region="parent-a")).items), 1)
        self.assertEqual(len(self.page([truck], ReadQuery(region="parent-b")).items), 0)
        later = read_state(truck, NOW + timedelta(hours=1))
        self.assertEqual(later.source, "next_session")
        self.assertEqual(later.location, LOC_B)

    def test_missing_selected_location_never_falls_back(self):
        truck = store(sessions=(session(location=Location()), session(2,
            start_at=NOW + timedelta(hours=2), end_at=NOW + timedelta(hours=3), location=LOC_B)))
        state = read_state(truck, NOW)
        self.assertTrue(state.is_open)
        self.assertIsNone(state.location)
        self.assertIsNone(self.page([truck], ReadQuery(latitude=0, longitude=0)).items[0].distance_m)
        self.assertFalse(self.page([truck], ReadQuery(region="parent-b")).items)

    def test_region_without_coordinates_does_not_borrow_next_coordinates(self):
        state = read_state(store(sessions=(session(location=Location("unrelated-child")),)), NOW)
        self.assertEqual(state.location.region_code, "unrelated-child")
        self.assertIsNone(distance_m((0, 0), state.location))

    def test_start_and_end_exclusive_with_timezone_conversion(self):
        truck = store()
        self.assertTrue(read_state(truck, truck.sessions[0].start_at.astimezone(timezone.utc)).is_open)
        self.assertFalse(read_state(truck, truck.sessions[0].end_at).is_open)
        self.assertFalse(read_state(truck, truck.sessions[0].start_at - timedelta(microseconds=1)).is_open)

    def test_overnight_session(self):
        start = NOW.replace(hour=23)
        truck = store(sessions=(session(start_at=start, end_at=start + timedelta(hours=3)),))
        self.assertTrue(read_state(truck, start + timedelta(hours=2)).is_open)

    def test_cancelled_closed_draft_and_deleted(self):
        for changes, expected in (({"status": "cancelled"}, False), ({"closed_all": True}, False),
                                 ({"status": "draft"}, None), ({"public": False}, None), ({"deleted": True}, None)):
            state = read_state(store(sessions=(session(**changes),)), NOW)
            self.assertIs(state.is_open, expected)
            self.assertIsNone(state.current_session)
            self.assertIsNone(state.next_session)
            self.assertEqual(state.source, "base_region")

    def test_no_schedule_and_future_schedule_are_distinct(self):
        self.assertIsNone(read_state(store(sessions=()), NOW).is_open)
        upcoming = session(start_at=NOW + timedelta(days=40), end_at=NOW + timedelta(days=41))
        state = read_state(store(sessions=(upcoming,)), NOW)
        self.assertFalse(state.is_open)
        self.assertEqual(state.next_session, upcoming)  # Not limited by a schedule page period.

    def test_early_end_boundary_and_validation(self):
        truck = store(sessions=(session(early_end_at=NOW),))
        self.assertFalse(read_state(truck, NOW).is_open)
        self.assertTrue(read_state(truck, NOW - timedelta(microseconds=1)).is_open)
        for value in (NOW - timedelta(hours=2), NOW + timedelta(hours=2)):
            with self.assertRaises(InvalidReadData):
                session(early_end_at=value)

    def test_overlap_is_unconfirmed_not_arbitrary(self):
        truck = store(sessions=(session(), session(2)))
        state = read_state(truck, NOW)
        self.assertIsNone(state.is_open)
        self.assertIsNone(state.location)
        self.assertEqual(state.diagnostic, "overlapping_sessions")
        self.assertIsNone(state.current_session)
        self.assertIsNone(state.next_session)
        self.assertIsNone(self.page([truck], ReadQuery(latitude=0, longitude=0)).items[0].distance_m)

    def test_adjacent_intervals_are_valid_but_early_end_does_not_resolve_overlap(self):
        first = session(end_at=NOW)
        second = session(2, start_at=NOW)
        self.assertEqual(read_state(store(sessions=(first, second)), NOW).current_session, second)
        first = session(early_end_at=NOW)
        self.assertEqual(read_state(store(sessions=(first, second)), NOW).diagnostic, "overlapping_sessions")

    def test_base_region_has_no_distance_and_district_is_not_inferred(self):
        truck = store(sessions=(), base_region="parent-a")
        self.assertEqual(len(self.page([truck], ReadQuery(region="parent-a")).items), 1)
        self.assertFalse(self.page([truck], ReadQuery(region="unrelated-child")).items)
        self.assertIsNone(self.page([truck], ReadQuery(latitude=0, longitude=0)).items[0].distance_m)

    def test_query_validation_even_for_empty_results(self):
        for changes in ({"q": "x" * 101}, {"open_now": 1}, {"limit": True}, {"limit": 101},
                        {"limit": 0}, {"sort": "other"}, {"sort": "distance"}, {"latitude": 0},
                        {"latitude": float("nan"), "longitude": 0}, {"latitude": 91, "longitude": 0},
                        {"latitude": 10**1000, "longitude": 0},
                        {"latitude": True, "longitude": 0}):
            with self.assertRaises(InvalidQuery):
                ReadQuery(**changes)
        for query in (ReadQuery(category="unknown"), ReadQuery(region="unknown")):
            with self.assertRaises(InvalidQuery):
                self.page(query=query)
        self.assertEqual(ReadQuery(q="  example  ").q, "example")
        self.assertEqual(len(ReadQuery(q="가" * 100).q), 100)

    def test_search_menu_visibility_sold_out_and_and_filters(self):
        truck = store(menus=(Menu("literal_%", sold_out=True), Menu("secret", public=False),
                            Menu("stopped", selling=False), Menu("removed", deleted=True)))
        self.assertEqual(len(self.page([truck], ReadQuery(q="_%", category="snack", region="parent-a", open_now=True)).items), 1)
        for phrase in ("secret", "stopped", "removed"):
            self.assertFalse(self.page([truck], ReadQuery(q=phrase)).items)
        self.assertFalse(self.page([truck], ReadQuery(q="_%", category="dessert")).items)
        self.assertEqual(len(self.page([truck], ReadQuery(q="Example")).items), 1)

    def test_nonpublic_stores_are_never_returned(self):
        for changes in ({"public": False}, {"public_eligible": False}, {"deleted": True}):
            self.assertFalse(self.page([store(**changes)]).items)

    def test_distance_known_zero_and_antipodal(self):
        self.assertEqual(distance_m((0, 0), LOC_A), 0)
        self.assertEqual(distance_m((0, 0), Location(latitude=0, longitude=1)), 111195)
        self.assertEqual(distance_m((0, 0), Location(latitude=0, longitude=180)), 20015114)
        self.assertIsNone(distance_m(None, LOC_A))

    def test_keyset_newest_ties_last_page_and_no_mutation(self):
        trucks = tuple(store(n) for n in range(1, 6))
        query = ReadQuery(limit=2)
        first = self.page(trucks, query)
        second = self.page(trucks, query, first.next_cursor)
        third = self.page(trucks, query, second.next_cursor)
        self.assertEqual([i.store.id.int for p in (first, second, third) for i in p.items], [5, 4, 3, 2, 1])
        self.assertIsNone(third.next_cursor)
        self.assertEqual(trucks[0].id.int, 1)
        self.assertIsNone(self.page(trucks[:2], query).next_cursor)

    def test_distance_pages_cross_null_group_and_id_ties(self):
        trucks = (store(4, sessions=()), store(2), store(3, sessions=()), store(1))
        query = ReadQuery(sort="distance", latitude=0, longitude=0, limit=1)
        ids, token = [], None
        while True:
            page = self.page(trucks, query, token)
            ids.extend(i.store.id.int for i in page.items)
            token = page.next_cursor
            if token is None:
                break
        self.assertEqual(ids, [1, 2, 3, 4])

    def test_distance_order_uses_meters_before_id(self):
        trucks = (store(1, sessions=(session(location=LOC_B),)), store(2), store(3, sessions=()))
        page = self.page(trucks, ReadQuery(sort="distance", latitude=0, longitude=0))
        self.assertEqual([item.store.id.int for item in page.items], [2, 1, 3])
        self.assertGreater(page.items[1].distance_m, 0)

    def test_newest_normalizes_offsets_and_orders_subseconds(self):
        trucks = (store(1, created_at=NOW.astimezone(timezone.utc)),
                  store(2, created_at=NOW + timedelta(microseconds=1)),
                  store(3, created_at=NOW - timedelta(days=1)))
        self.assertEqual([i.store.id.int for i in self.page(trucks).items], [2, 1, 3])

    def test_next_session_skips_cancelled_and_closed(self):
        start = NOW + timedelta(hours=1)
        upcoming = (session(1, start_at=start, end_at=start + timedelta(hours=1), status="cancelled"),
                    session(2, start_at=start, end_at=start + timedelta(hours=1), closed_all=True),
                    session(3, start_at=start + timedelta(hours=2), end_at=start + timedelta(hours=3), location=LOC_B))
        state = read_state(store(sessions=upcoming), NOW)
        self.assertEqual(state.next_session.id.int, 3)
        self.assertEqual(state.location, LOC_B)
        self.assertFalse(state.is_open)

    def test_cursor_binds_all_normalized_conditions(self):
        trucks = (store(1), store(2))
        query = ReadQuery(limit=1)
        token = self.page(trucks, query).next_cursor
        for changes in ({"limit": 2}, {"q": "Example"}, {"category": "snack"},
                        {"region": "parent-a"}, {"open_now": True}, {"latitude": 0, "longitude": 0}):
            with self.assertRaises(InvalidCursor):
                self.page(trucks, dataclasses.replace(query, **changes), token)
        with self.assertRaises(InvalidCursor):
            self.page(trucks, query, token, dataclasses.replace(CATALOG, version="new"))
        self.assertEqual(self.page(trucks, dataclasses.replace(query, q="  "), token).items[0].store.id.int, 1)

    def test_signed_but_invalid_sort_positions_rejected(self):
        query = ReadQuery(limit=1)
        for position in (("not-a-time", str(UUID(int=1))), ("2026-12-01T00:00:00", str(UUID(int=1))),
                         (NOW.astimezone(timezone.utc).isoformat(), "not-a-uuid")):
            token = self.codec.encode(query.scope(CATALOG.version), position)
            with self.assertRaises(InvalidCursor):
                self.page(query=query, cursor=token)

    def test_live_page_rechecks_publication(self):
        trucks = (store(1), store(2), store(3))
        query = ReadQuery(limit=1)
        token = self.page(trucks, query).next_cursor
        changed = (trucks[0], dataclasses.replace(trucks[1], public=False), trucks[2])
        self.assertEqual(self.page(changed, query, token).items[0].store.id.int, 1)

    def test_bad_data_is_not_empty_result(self):
        with self.assertRaises(InvalidReadData):
            self.page([store(), store()])
        with self.assertRaises(InvalidReadData):
            self.page([store(category="unknown")])
        with self.assertRaises(InvalidReadData):
            read_state(store(), NOW.replace(tzinfo=None))
        with self.assertRaises(InvalidReadData):
            Location(latitude=0)
        with self.assertRaises(InvalidReadData):
            session(end_at=NOW - timedelta(hours=2))
