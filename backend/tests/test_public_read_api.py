"""Synthetic HTTP/projection regressions; no .env, DB, R2, or external APIs."""

import asyncio
import dataclasses
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch
from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import main
from app.api.public_read import create_public_read_router, snapshot_at_request
from app.core.cursor import CursorCodec, CursorScope, conditions_digest
from app.schemas.public_read import PublicMenu, StoreSummary
from app.services.public_read import Location, Menu, ReadQuery, Region, RegionCatalog, Session, Store
from app.services.public_read_source import PublicReadRequest, PublicReadRuntime, PublicReadSnapshot, ReadSourceUnavailable

NOW = datetime(2026, 12, 2, 12, tzinfo=timezone(timedelta(hours=9)))
CATALOG = RegionCatalog("synthetic-v1", (
    Region("sido-a", "sido"), Region("district-a", "sigungu", "sido-a"),
    Region("sido-b", "sido"), Region("district-b", "sigungu", "sido-b"),
    Region("inactive", "sido", active=False)))
NAMES = {r.code: "가상 지역 " + r.code for r in CATALOG.regions}
LOC = Location("district-a", "가상 장소", 0.0, 0.0)


def menu(number=1, **changes):
    return dataclasses.replace(Menu("가상 메뉴", id=UUID(int=number), price=1000), **changes)


def session(number=1, **changes):
    return dataclasses.replace(Session(UUID(int=number), NOW - timedelta(hours=1),
        NOW + timedelta(hours=1), LOC), **changes)


def store(number=1, **changes):
    return dataclasses.replace(Store(UUID(int=number), "가상 매장", "snack", NOW,
        sessions=(session(),), menus=(menu(),), base_region="sido-b", description="가상 소개"), **changes)


def snapshot(stores=(), **changes):
    return PublicReadSnapshot(tuple(stores), changes.get("catalog", CATALOG),
        changes.get("category_names", {"snack": "분식", "dessert": "디저트"}),
        changes.get("region_names", NAMES))


class SyntheticSource:
    def __init__(self, data):
        self.data = data
        self.calls = 0
        self.requests = []

    async def snapshot(self, request):
        self.calls += 1
        self.requests.append(request)
        if isinstance(self.data, PublicReadSnapshot) and request.store_id is not None:
            return dataclasses.replace(self.data, stores=tuple(
                store for store in self.data.stores if store.id == request.store_id))
        return self.data


class PublicReadAPITests(unittest.TestCase):
    def setUp(self):
        self.now = NOW
        self.source = SyntheticSource(snapshot([store()]))
        self.runtime = PublicReadRuntime(self.source,
            CursorCodec(b"synthetic-public-http-key" * 2, "test", "test-1", lambda: self.now))
        app = FastAPI()
        app.include_router(create_public_read_router(self.runtime))
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.path = f"/stores/{UUID(int=1)}"

    def assert_error(self, response, status, code, fields=None):
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(set(response.json()), {"error"})
        error = response.json()["error"]
        self.assertEqual(set(error), {"code", "message", "fields"})
        self.assertEqual(error["code"], code)
        if fields is not None:
            self.assertEqual(error["fields"], fields)
        return error

    def test_default_app_opt_in_and_no_environment_or_database_during_construction(self):
        with (patch.object(main, "load_database_settings") as settings,
              patch.object(main, "open_database", AsyncMock()) as database):
            default = main.create_app()
            injected = main.create_app(public_read_runtime=self.runtime)
        self.assertNotIn("/stores", default.openapi()["paths"])
        self.assertIn("/stores", injected.openapi()["paths"])
        settings.assert_not_called()
        database.assert_not_awaited()
        self.assertEqual(self.source.calls, 0)

    def test_public_summary_exact_allowlist_and_no_internal_fields(self):
        truck = store()
        # Adversarial extra fields must never be serialized by vars/asdict.
        object.__setattr__(truck, "business_number", "synthetic-private-number")
        object.__setattr__(truck, "owner_id", "synthetic-owner")
        object.__setattr__(truck, "object_key", "private/synthetic-object")
        self.source.data = snapshot([truck])
        response = self.client.get("/stores")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(set(response.json()), {"items", "next_cursor"})
        item = response.json()["items"][0]
        self.assertEqual(set(item), {"id", "name", "category", "thumbnail_url", "is_open",
                                     "display_location", "distance_m"})
        self.assertEqual(item["category"], {"code": "snack", "name": "분식"})
        self.assertIsNone(item["thumbnail_url"])
        self.assertIsNone(item["distance_m"])
        self.assertNotIn("synthetic-private", response.text)
        self.assertNotIn("private/synthetic", response.text)
        self.assertNotIn("sessions", item)
        self.assertNotIn("menus", item)

    def test_unknown_closed_and_open_states_remain_distinct(self):
        self.source.data = snapshot([store(1, sessions=(), base_region=None),
            store(2, sessions=(session(status="cancelled"),)), store(3)])
        items = {i["id"]: i for i in self.client.get("/stores").json()["items"]}
        self.assertIsNone(items[str(UUID(int=1))]["is_open"])
        self.assertIsNone(items[str(UUID(int=1))]["display_location"])
        self.assertIs(items[str(UUID(int=2))]["is_open"], False)
        self.assertIs(items[str(UUID(int=3))]["is_open"], True)
        response = self.client.get("/stores?open_now=true")
        self.assertEqual([i["id"] for i in response.json()["items"]], [str(UUID(int=3))])
        self.assertEqual(len(self.client.get("/stores?open_now=false").json()["items"]), 3)

    def test_current_location_never_borrows_future_or_base(self):
        future = session(2, start_at=NOW + timedelta(hours=2), end_at=NOW + timedelta(hours=3),
                         location=Location("district-b", "가상 다음 장소", 1.0, 1.0))
        self.source.data = snapshot([store(sessions=(session(location=Location()), future))])
        item = self.client.get("/stores?latitude=0&longitude=0").json()["items"][0]
        self.assertIs(item["is_open"], True)
        self.assertIsNone(item["display_location"])
        self.assertIsNone(item["distance_m"])
        self.assertEqual(self.client.get("/stores?region=sido-b").json()["items"], [])
        detail = self.client.get(self.path).json()["item"]
        self.assertIsNone(detail["current_session"]["region"])
        self.assertEqual(detail["next_session"]["region"]["code"], "district-b")

    def test_parent_and_district_filters_use_selected_location(self):
        for region in ("sido-a", "district-a"):
            self.assertEqual(len(self.client.get("/stores", params={"region": region}).json()["items"]), 1)
        for region in ("sido-b", "district-b"):
            self.assertEqual(self.client.get("/stores", params={"region": region}).json()["items"], [])
        self.source.data = snapshot([store(sessions=(), base_region="sido-a")])
        self.assertEqual(len(self.client.get("/stores?region=sido-a").json()["items"]), 1)
        self.assertEqual(self.client.get("/stores?region=district-a").json()["items"], [])

    def test_literal_menu_search_publication_and_and_conditions(self):
        self.source.data = snapshot([store(menus=(menu(1, name="가상_%", sold_out=True),
            menu(2, name="synthetic-secret", public=False), menu(3, name="synthetic-stopped", selling=False),
            menu(4, name="synthetic-deleted", deleted=True)))])
        response = self.client.get("/stores", params={"q": "  _%  ", "category": "snack",
            "region": "sido-a", "open_now": "true"})
        self.assertEqual(len(response.json()["items"]), 1)
        for q in ("synthetic-secret", "synthetic-stopped", "synthetic-deleted"):
            self.assertEqual(self.client.get("/stores", params={"q": q}).json()["items"], [])
        self.assertEqual(self.client.get("/stores", params={"q": "_%", "category": "dessert"}).json()["items"], [])

    def test_unicode_search_boundary_and_whitespace_normalization(self):
        for q in ("", "   ", "가" * 100, "😀" * 100):
            self.assertEqual(self.client.get("/stores", params={"q": q}).status_code, 200)
        for q in ("가" * 101, "😀" * 101):
            self.assert_error(self.client.get("/stores", params={"q": q}), 400, "INVALID_QUERY", ["q"])

    def test_invalid_inputs_are_400_without_source_calls_or_raw_values(self):
        cases = [("open_now", v) for v in ("", "1", "0", "TRUE", "False", "yes")]
        cases += [("limit", v) for v in ("", "0", "101", "-1", "+1", "1.0", "true", "١", "9" * 5000)]
        cases += [("sort", "unsafe-sort"), ("category", ""), ("region", "")]
        for key, value in cases:
            with self.subTest(key=key, value_length=len(value)):
                self.assert_error(self.client.get("/stores", params={key: value}), 400, "INVALID_QUERY", [key])
        self.assertEqual(self.source.calls, 0)
        self.assertEqual(self.client.get("/stores?limit=0001").status_code, 200)

    def test_duplicate_and_unknown_parameters_do_not_echo_unknown_names(self):
        self.assert_error(self.client.get("/stores?q=a&q=b"), 400, "INVALID_QUERY", ["q"])
        response = self.client.get("/stores?synthetic-secret-key=synthetic-secret-value")
        self.assert_error(response, 400, "INVALID_QUERY", [])
        self.assertNotIn("synthetic-secret", response.text)
        self.assert_error(self.client.get(self.path + "?q=unsupported"), 400, "INVALID_QUERY", [])
        self.assert_error(self.client.get(self.path + "/menus?limit=1&limit=2"), 400, "INVALID_QUERY", ["limit"])

    def test_coordinates_must_be_paired_finite_and_within_range(self):
        cases = ({"latitude": "0"}, {"longitude": "0"}, {"latitude": "NaN", "longitude": "0"},
            {"latitude": "0", "longitude": "Infinity"}, {"latitude": "1e999", "longitude": "0"},
            {"latitude": "91", "longitude": "0"}, {"latitude": "0", "longitude": "-181"},
            {"latitude": "true", "longitude": "0"}, {"latitude": "", "longitude": "0"},
            {"sort": "distance"})
        for values in cases:
            with self.subTest(values=values):
                self.assert_error(self.client.get("/stores", params=values), 400, "INVALID_QUERY")
        item = self.client.get("/stores?sort=distance&latitude=-0&longitude=0e0").json()["items"][0]
        self.assertEqual(item["distance_m"], 0)
        self.assertEqual(self.client.get("/stores?latitude=90&longitude=180").status_code, 200)

    def test_unknown_and_inactive_catalog_codes_are_errors_even_when_empty(self):
        self.source.data = snapshot()
        for values, field in (({"category": "unknown"}, "category"), ({"region": "unknown"}, "region"),
                              ({"region": "inactive"}, "region")):
            self.assert_error(self.client.get("/stores", params=values), 400, "INVALID_QUERY", [field])
        self.assertEqual(self.client.get("/stores").json(), {"items": [], "next_cursor": None})

    def test_newest_pages_and_nullable_final_cursor(self):
        self.source.data = snapshot([store(n) for n in range(1, 6)])
        first = self.client.get("/stores?limit=2").json()
        second = self.client.get("/stores", params={"limit": "2", "cursor": first["next_cursor"]}).json()
        third = self.client.get("/stores", params={"limit": "2", "cursor": second["next_cursor"]}).json()
        self.assertEqual([i["id"] for p in (first, second, third) for i in p["items"]],
                         [str(UUID(int=n)) for n in (5, 4, 3, 2, 1)])
        self.assertIsNone(third["next_cursor"])

    def test_distance_pages_include_null_group_without_fabricating_distance(self):
        self.source.data = snapshot([store(4, sessions=()), store(2), store(3, sessions=()), store(1)])
        values = {"limit": "1", "sort": "distance", "latitude": "0", "longitude": "0"}
        items = []
        for _ in range(5):
            page = self.client.get("/stores", params=values).json()
            items.extend(page["items"])
            if page["next_cursor"] is None:
                break
            values["cursor"] = page["next_cursor"]
        self.assertEqual([i["id"] for i in items], [str(UUID(int=n)) for n in (1, 2, 3, 4)])
        self.assertEqual([i["distance_m"] for i in items], [0, 0, None, None])

    def test_cursor_bad_shape_tampering_conditions_expiry_and_rotation(self):
        self.source.data = snapshot([store(1), store(2), store(3)])
        token = self.client.get("/stores?limit=1").json()["next_cursor"]
        for value in ("", "x" * 2049, token[:-1], "!" + token[1:], "synthetic-secret-cursor"):
            response = self.client.get("/stores", params={"limit": "1", "cursor": value})
            self.assert_error(response, 400, "INVALID_CURSOR", ["cursor"])
            self.assertNotIn("synthetic-secret-cursor", response.text)
        for changes in ({"limit": "2"}, {"q": "가상"}, {"category": "snack"}, {"region": "sido-a"},
                        {"open_now": "true"}, {"latitude": "0", "longitude": "0"}):
            self.assert_error(self.client.get("/stores", params={"limit": "1", "cursor": token, **changes}),
                              400, "INVALID_CURSOR")
        self.now += timedelta(seconds=599)
        page = self.client.get("/stores", params={"limit": "1", "cursor": token}).json()
        self.now += timedelta(seconds=1)
        self.assert_error(self.client.get("/stores", params={"limit": "1", "cursor": page["next_cursor"]}),
                          400, "INVALID_CURSOR")
        self.now = NOW
        self.source.data = snapshot([store(1), store(2)], catalog=dataclasses.replace(CATALOG, version="new"))
        self.assert_error(self.client.get("/stores", params={"limit": "1", "cursor": token}), 400, "INVALID_CURSOR")
        self.source.data = snapshot([store(1), store(2)])
        app = FastAPI()
        rotated = dataclasses.replace(self.runtime,
            cursor_codec=dataclasses.replace(self.runtime.cursor_codec, key_version="test-2"))
        app.include_router(create_public_read_router(rotated))
        with TestClient(app) as client:
            self.assert_error(client.get("/stores", params={"limit": "1", "cursor": token}), 400, "INVALID_CURSOR")

    def test_live_pages_recheck_publication_and_no_positive_source_cache(self):
        self.source.data = snapshot([store(1), store(2), store(3)])
        token = self.client.get("/stores?limit=1").json()["next_cursor"]
        self.source.data = snapshot([store(1), store(2, public=False), store(3)])
        response = self.client.get("/stores", params={"limit": "1", "cursor": token})
        self.assertEqual([i["id"] for i in response.json()["items"]], [str(UUID(int=1))])
        self.assertEqual(self.source.calls, 2)

    def test_detail_projects_only_public_sessions_and_utc_effective_end(self):
        early_end = NOW + timedelta(minutes=10)
        self.source.data = snapshot([store(sessions=(session(early_end_at=early_end),))])
        item = self.client.get(self.path).json()["item"]
        self.assertEqual(item["description"], "가상 소개")
        self.assertIsNone(item["next_session"])
        current = item["current_session"]
        self.assertEqual(set(current), {"id", "store_id", "start_at", "end_at", "region", "place_name",
                                        "latitude", "longitude"})
        self.assertEqual(current["end_at"], early_end.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"))
        self.assertTrue(current["start_at"].endswith("Z"))

    def test_overlap_diagnostic_is_not_exposed_or_guessed(self):
        self.source.data = snapshot([store(sessions=(session(), session(2)))])
        item = self.client.get(self.path).json()["item"]
        for field in ("is_open", "current_session", "next_session", "display_location", "distance_m"):
            self.assertIsNone(item[field])
        self.assertNotIn("overlapping_sessions", json.dumps(item))

    def test_uuid_errors_and_hidden_parent_404_before_any_cursor_validation(self):
        self.assert_error(self.client.get("/stores/not-a-uuid"), 400, "INVALID_QUERY", ["store_id"])
        self.assert_error(self.client.get(f"/stores/{UUID(int=1).hex}"), 400, "INVALID_QUERY", ["store_id"])
        self.assert_error(self.client.get(f"/stores/{UUID(int=999)}"), 404, "STORE_NOT_FOUND")
        for changes in ({"public": False}, {"public_eligible": False}, {"deleted": True}):
            self.source.data = snapshot([store(**changes)])
            self.assertEqual(self.client.get("/stores").json()["items"], [])
            self.assert_error(self.client.get(self.path), 404, "STORE_NOT_FOUND")
            for value in ("", "broken", "x" * 2049):
                self.assert_error(self.client.get(self.path + "/menus", params={"cursor": value}),
                                  404, "STORE_NOT_FOUND", [])

    def test_menu_allowlist_zero_null_prices_soldout_and_hidden_menus(self):
        self.source.data = snapshot([store(menus=(menu(1, price=0, sold_out=True), menu(2, price=None),
            menu(3, public=False), menu(4, selling=False), menu(5, deleted=True)))])
        response = self.client.get(self.path + "/menus")
        self.assertEqual(response.status_code, 200)
        items = response.json()["items"]
        self.assertEqual(len(items), 2)
        self.assertEqual(set(items[0]), {"id", "store_id", "name", "price", "currency", "is_sold_out"})
        self.assertEqual(items[0]["price"], 0)
        self.assertIs(items[0]["is_sold_out"], True)
        self.assertIsNone(items[1]["price"])
        self.assertEqual(items[0]["currency"], "KRW")

    def test_menu_pagination_scope_parent_and_visibility_are_checked_each_page(self):
        menus = (menu(3, display_order=1), menu(2), menu(1))
        self.source.data = snapshot([store(1, menus=menus), store(2, menus=menus)])
        first = self.client.get(self.path + "/menus?limit=1").json()
        token = first["next_cursor"]
        self.assertEqual(first["items"][0]["id"], str(UUID(int=1)))
        second = self.client.get(self.path + "/menus", params={"limit": "1", "cursor": token}).json()
        self.assertEqual(second["items"][0]["id"], str(UUID(int=2)))
        self.assert_error(self.client.get(f"/stores/{UUID(int=2)}/menus", params={"limit": "1", "cursor": token}),
                          400, "INVALID_CURSOR")
        self.assert_error(self.client.get("/stores", params={"limit": "1", "cursor": token}), 400, "INVALID_CURSOR")
        self.source.data = snapshot([store(1, menus=(menus[0], dataclasses.replace(menus[1], public=False), menus[2]))])
        page = self.client.get(self.path + "/menus", params={"limit": "1", "cursor": token}).json()
        self.assertEqual(page["items"][0]["id"], str(UUID(int=3)))
        self.assertIsNone(page["next_cursor"])
        self.source.data = snapshot([store(1, public=False, menus=menus)])
        self.assert_error(self.client.get(self.path + "/menus", params={"limit": "1", "cursor": token}),
                          404, "STORE_NOT_FOUND")

    def test_signed_but_invalid_menu_sort_key_is_invalid_cursor(self):
        scope = CursorScope("/stores/{store_id}/menus", CATALOG.version,
                            conditions_digest({"limit": 20}), str(UUID(int=1)))
        for position in ((-1, str(UUID(int=1))), ("0", str(UUID(int=1))), (0, "bad-uuid"), (0,)):
            token = self.runtime.cursor_codec.encode(scope, position)
            self.assert_error(self.client.get(self.path + "/menus", params={"cursor": token}), 400, "INVALID_CURSOR")

    def test_bad_stored_dto_values_are_503_and_never_silent_truncation(self):
        for changes in ({"name": "가" * 101}, {"name": " "}, {"description": "가" * 2001}):
            self.source.data = snapshot([store(**changes)])
            self.assert_error(self.client.get(self.path), 503, "SERVICE_UNAVAILABLE", [])
        for value in (True, 1.5, "1000", -1, 100_000_001):
            self.source.data = snapshot([store(menus=(menu(price=value),))])
            self.assert_error(self.client.get(self.path + "/menus"), 503, "SERVICE_UNAVAILABLE", [])
        for value in (None, UUID(int=1)):
            menus = (menu(id=value),) if value is None else (menu(), menu())
            self.source.data = snapshot([store(menus=menus)])
            self.assert_error(self.client.get(self.path + "/menus"), 503, "SERVICE_UNAVAILABLE")

    def test_names_normalize_nfc_and_missing_catalog_labels_fail_closed(self):
        self.source.data = snapshot([store(name="  가  ")])
        self.assertEqual(self.client.get("/stores").json()["items"][0]["name"], "가")
        self.source.data = snapshot([store()], region_names={})
        self.assert_error(self.client.get("/stores"), 503, "SERVICE_UNAVAILABLE")
        self.source.data = snapshot([store()], category_names={})
        self.assert_error(self.client.get("/stores"), 503, "SERVICE_UNAVAILABLE")

    def test_source_unavailability_and_unexpected_errors_are_distinct_and_sanitized(self):
        for exception, status, code in ((ReadSourceUnavailable("synthetic-db-secret"), 503, "SERVICE_UNAVAILABLE"),
            (RuntimeError("synthetic-unexpected-secret"), 500, "INTERNAL_ERROR")):
            with (patch.object(self.source, "snapshot", AsyncMock(side_effect=exception)),
                  self.assertLogs("app.api.public_read", level="WARNING") as logs):
                response = self.client.get("/stores?q=synthetic-query&latitude=0&longitude=0")
            self.assert_error(response, status, code, [])
            self.assertNotIn("synthetic-", response.text)
            self.assertNotIn("Traceback", response.text)
            self.assertNotIn("synthetic-", "".join(logs.output))
            self.assertNotIn("latitude", "".join(logs.output))

    def test_invalid_source_response_is_not_successful_empty_data(self):
        self.source.data = None
        self.assert_error(self.client.get("/stores"), 503, "SERVICE_UNAVAILABLE")

    def test_dto_rejects_unknown_fields_instead_of_implicitly_copying_records(self):
        values = {"id": UUID(int=1), "store_id": UUID(int=1), "name": "가상 메뉴", "price": 0,
                  "currency": "KRW", "is_sold_out": False}
        for changes in ({"price": True}, {"price": 1.0}, {"owner_id": "synthetic-private"}):
            with self.assertRaises(ValidationError):
                PublicMenu(**{**values, **changes})
        values = {"id": UUID(int=1), "name": "가상 매장", "category": {"code": "snack", "name": "분식"},
                  "thumbnail_url": None, "is_open": False, "display_location": None, "distance_m": None}
        for changes in ({"is_open": 0}, {"distance_m": True}, {"thumbnail_url": "https://example.invalid/private"}):
            with self.assertRaises(ValidationError):
                StoreSummary(**{**values, **changes})

    def test_error_policy_is_local_to_candidate_routes(self):
        self.assertEqual(self.client.get("/missing").json(), {"detail": "Not Found"})
        self.assertEqual(self.client.post("/stores").status_code, 405)

    def test_openapi_matches_query_inputs_nullable_fields_and_400_validation(self):
        document = self.client.get("/openapi.json").json()
        operations = document["paths"]
        for path in ("/stores", "/stores/{store_id}", "/stores/{store_id}/menus"):
            self.assertNotIn("422", operations[path]["get"]["responses"])
            self.assertIn("400", operations[path]["get"]["responses"])
        params = {p["name"]: p for p in operations["/stores"]["get"]["parameters"]}
        self.assertEqual(set(params), {"q", "category", "region", "open_now", "sort",
                                       "latitude", "longitude", "limit", "cursor"})
        self.assertEqual(params["open_now"]["schema"]["enum"], ["true", "false"])
        self.assertEqual(params["cursor"]["schema"]["maxLength"], 2048)
        summary = document["components"]["schemas"]["StoreSummary"]
        self.assertIn("is_open", summary["required"])
        self.assertIn({"type": "null"}, summary["properties"]["is_open"]["anyOf"])

    def test_malformed_source_visibility_flags_are_503_instead_of_truthy_access(self):
        for changes in ({"public": "false"}, {"public_eligible": 1}, {"deleted": None}):
            self.source.data = snapshot([store(**changes)])
            self.assert_error(self.client.get("/stores"), 503, "SERVICE_UNAVAILABLE")
        self.source.data = snapshot([store(menus=(menu(public="false"),))])
        self.assert_error(self.client.get(self.path + "/menus"), 503, "SERVICE_UNAVAILABLE")
        self.source.data = snapshot([store(sessions=(session(public="false"),))])
        self.assert_error(self.client.get(self.path), 503, "SERVICE_UNAVAILABLE")

    def test_catalog_mismatch_is_503_even_with_no_matching_stores(self):
        self.source.data = snapshot(region_names={})
        self.assert_error(self.client.get("/stores"), 503, "SERVICE_UNAVAILABLE")
        self.source.data = snapshot(category_names={"snack": " "})
        self.assert_error(self.client.get("/stores"), 503, "SERVICE_UNAVAILABLE")

    def test_maximum_public_text_price_and_strict_order_boundaries(self):
        self.source.data = snapshot([store(name="가" * 100, description="나" * 2000,
            menus=(menu(name="다" * 100, price=100_000_000),))])
        self.assertEqual(self.client.get(self.path).status_code, 200)
        self.assertEqual(self.client.get(self.path + "/menus").json()["items"][0]["price"], 100_000_000)
        self.source.data = snapshot([store(menus=(menu(display_order=True),))])
        self.assert_error(self.client.get(self.path + "/menus"), 503, "SERVICE_UNAVAILABLE")

    def test_timeout_maps_to_safe_503_and_cancels_source(self):
        closed = []

        async def slow_snapshot(request):
            try:
                await asyncio.Event().wait()
            finally:
                closed.append(True)

        app = FastAPI()
        app.include_router(create_public_read_router(dataclasses.replace(self.runtime, source_timeout=0.01)))
        with patch.object(self.source, "snapshot", slow_snapshot), TestClient(app) as client:
            self.assert_error(client.get("/stores"), 503, "SERVICE_UNAVAILABLE")
        self.assertEqual(closed, [True])

    def test_source_receives_operation_normalized_filters_and_target_store(self):
        self.client.get("/stores", params={"q": "  가상  ", "region": "sido-a", "limit": "2"})
        intent = self.source.requests[-1]
        self.assertEqual(intent.operation, "list")
        self.assertIsNone(intent.store_id)
        self.assertEqual(intent.query.q, "가상")
        self.assertEqual(intent.query.region, "sido-a")
        self.assertEqual(intent.query.limit, 2)
        self.assertEqual(intent.now, NOW)
        self.assertNotIn("가상", repr(intent))
        self.client.get(self.path)
        intent = self.source.requests[-1]
        self.assertEqual(intent.operation, "detail")
        self.assertEqual(intent.store_id, UUID(int=1))
        self.assertIsNone(intent.query)
        self.client.get(self.path + "/menus?limit=3")
        intent = self.source.requests[-1]
        self.assertEqual(intent.operation, "menus")
        self.assertEqual(intent.store_id, UUID(int=1))
        self.assertEqual(intent.limit, 3)
        self.assertFalse(hasattr(intent, "cursor"))

    def test_detail_and_menu_reject_source_returning_other_stores(self):
        with patch.object(self.source, "snapshot", AsyncMock(return_value=snapshot([store(1), store(2)]))):
            self.assert_error(self.client.get(self.path), 503, "SERVICE_UNAVAILABLE")
            self.assert_error(self.client.get(self.path + "/menus"), 503, "SERVICE_UNAVAILABLE")

    def test_invalid_source_intents_do_not_silently_broaden_fetch(self):
        for operation, changes in (("list", {}), ("list", {"query": ReadQuery(), "store_id": UUID(int=1)}),
            ("detail", {}), ("menus", {"store_id": UUID(int=1), "limit": 101}), ("unknown", {})):
            with self.subTest(operation=operation), self.assertRaises(ValueError):
                PublicReadRequest(operation, NOW, **changes)


class PublicReadSourceAsyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_timeout_cancels_source_and_does_not_return_empty_success(self):
        cancelled = asyncio.Event()

        class SlowSource:
            async def snapshot(self, request):
                try:
                    await asyncio.Event().wait()
                finally:
                    cancelled.set()

        runtime = PublicReadRuntime(SlowSource(),
            CursorCodec(b"synthetic-source-key" * 2, "test", "key-1", lambda: NOW), source_timeout=0.01)
        with self.assertRaises(ReadSourceUnavailable):
            await snapshot_at_request(runtime, "list", query=ReadQuery())
        self.assertTrue(cancelled.is_set())

    async def test_request_cancellation_propagates_and_releases_source(self):
        started, released = asyncio.Event(), asyncio.Event()

        class WaitingSource:
            async def snapshot(self, request):
                started.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    released.set()

        runtime = PublicReadRuntime(WaitingSource(),
            CursorCodec(b"synthetic-source-key" * 2, "test", "key-1", lambda: NOW))
        task = asyncio.create_task(snapshot_at_request(runtime, "list", query=ReadQuery()))
        await started.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertTrue(released.is_set())

    async def test_request_reads_clock_once_for_state_and_cursor(self):
        source = SyntheticSource(snapshot())
        calls = []

        def clock():
            calls.append(1)
            return NOW

        runtime = PublicReadRuntime(source, CursorCodec(b"synthetic-source-key" * 2, "test", "key-1", clock))
        data, now = await snapshot_at_request(runtime, "list", query=ReadQuery())
        self.assertIs(data, source.data)
        self.assertEqual(now, NOW)
        self.assertEqual(len(calls), 1)
