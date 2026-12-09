"""Opt-in bounded SQL page source; no environment reads, keys or raw cursors.

The caller supplies a restricted pool. Each request uses one repeatable-read,
read-only transaction. SQL selects the global keyset page before loading complete
state schedules for those stores, then checks SQL state against existing Python.
"""

from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime
import json
from uuid import UUID

import asyncpg

from app.security.public_read_db import audit_public_reader
from app.services.public_read import (InvalidReadData, Location, Menu, Region, RegionCatalog,
    Session, Store, distance_m, read_state)
from app.services.public_read_source import PublicReadSnapshot, ReadSourceUnavailable

CATALOG_LIMIT = 5000
SESSION_LIMIT = 10000
STORE_COLUMNS = "id, name, description, category_code, base_region_code, created_at"
SESSION_COLUMNS = "id, store_id, start_at, end_at, early_end_at, status, is_closed_all, region_code, place_name, latitude, longitude"
MENU_COLUMNS = "id, store_id, name, price, currency, is_sold_out, display_order"

# Bound each input before aggregation. Retain inactive rows for hierarchy checks
# and up to two versions so a missing/duplicate singleton still fails closed.
# asyncpg's default JSONB codec returns text; no connection codec is changed.
CATALOG_SQL = """
SELECT
 COALESCE((SELECT jsonb_agg(to_jsonb(c) ORDER BY c.code) FROM (
   SELECT code,name,is_active FROM public.store_categories ORDER BY code LIMIT $1
 ) c), '[]'::jsonb) AS categories,
 COALESCE((SELECT jsonb_agg(to_jsonb(r) ORDER BY r.code) FROM (
   SELECT code,name,level,parent_code,is_active FROM public.regions ORDER BY code LIMIT $1
 ) r), '[]'::jsonb) AS regions,
 COALESCE((SELECT jsonb_agg(to_jsonb(v)) FROM (
   SELECT version FROM public.public_read_catalog LIMIT 2
 ) v), '[]'::jsonb) AS versions
"""

LIST_SQL = """
WITH states AS (
 SELECT s.id, s.name, s.category_code, s.base_region_code, s.created_at,
        hit.name AS matching_menu_name,
        CASE WHEN conflict.overlaps THEN NULL WHEN current_s.id IS NOT NULL THEN true
             WHEN EXISTS (SELECT 1 FROM public.business_sessions k WHERE k.store_id = s.id) THEN false
             ELSE NULL END AS is_open,
        CASE WHEN conflict.overlaps THEN NULL WHEN current_s.id IS NOT NULL THEN current_s.region_code
             WHEN next_s.id IS NOT NULL THEN next_s.region_code ELSE s.base_region_code END AS display_region,
        CASE WHEN conflict.overlaps THEN NULL WHEN current_s.id IS NOT NULL THEN current_s.latitude
             WHEN next_s.id IS NOT NULL THEN next_s.latitude ELSE NULL END AS display_latitude,
        CASE WHEN conflict.overlaps THEN NULL WHEN current_s.id IS NOT NULL THEN current_s.longitude
             WHEN next_s.id IS NOT NULL THEN next_s.longitude ELSE NULL END AS display_longitude
 FROM public.stores s
 LEFT JOIN LATERAL (
     SELECT b.id,b.region_code,b.latitude,b.longitude FROM public.business_sessions b
     WHERE b.store_id = s.id AND b.status = 'confirmed' AND NOT b.is_closed_all
       AND b.start_at <= $1::timestamptz AND $1 < COALESCE(b.early_end_at,b.end_at)
     ORDER BY b.start_at,b.id LIMIT 1
 ) current_s ON true
 LEFT JOIN LATERAL (
     SELECT b.id,b.region_code,b.latitude,b.longitude FROM public.business_sessions b
     WHERE b.store_id = s.id AND b.status = 'confirmed' AND NOT b.is_closed_all AND $1 < b.start_at
     ORDER BY b.start_at,b.id LIMIT 1
 ) next_s ON true
 CROSS JOIN LATERAL (
     SELECT EXISTS (
         SELECT 1 FROM (
             SELECT b.end_at,lead(b.start_at) OVER (ORDER BY b.start_at,b.id) AS next_start
             FROM public.business_sessions b
             WHERE b.store_id = s.id AND b.status = 'confirmed' AND NOT b.is_closed_all
         ) intervals WHERE intervals.next_start < intervals.end_at
     ) AS overlaps
 ) conflict
 LEFT JOIN LATERAL (
     SELECT m.name FROM public.menus m WHERE $2::text <> '' AND strpos(s.name,$2) = 0
       AND m.store_id = s.id AND strpos(m.name,$2) > 0
     ORDER BY m.id LIMIT 1
 ) hit ON true
 WHERE ($3::text IS NULL OR s.category_code = $3)
   AND (strpos(s.name,$2) > 0 OR hit.name IS NOT NULL)
), distances AS (
 SELECT id,name,category_code,base_region_code,created_at,matching_menu_name,is_open,
        display_region,display_latitude,display_longitude,
        CASE WHEN $6::double precision IS NULL OR display_latitude IS NULL THEN NULL ELSE
          floor(6371008.8::double precision * 2 * asin(sqrt(least(1::double precision,greatest(0::double precision,
            power(sin((radians(display_latitude)-radians($6))/2),2) +
            cos(radians($6))*cos(radians(display_latitude))*power(sin(radians(display_longitude-$7::double precision)/2),2)
          )))) + 0.5)::bigint END AS distance_m
 FROM states WHERE ($4::text[] IS NULL OR display_region = ANY($4)) AND (NOT $5::boolean OR is_open IS TRUE)
)
SELECT id,name,category_code,base_region_code,created_at,matching_menu_name,is_open,
       display_region,display_latitude,display_longitude,distance_m
FROM distances WHERE {continuation} ORDER BY {ordering} LIMIT $8::integer
"""

# The scalar subquery returns only the current asset visible through asset RLS,
# never stores.thumbnail_asset_id alone. No visible asset means NULL; multiple
# visible assets fail with a cardinality error instead of picking one silently.
# The input is an already bounded store page (or one detail row). Its explicit
# outer ordering preserves the existing keyset order, including the extra row.
THUMBNAIL_PAGE_SQL = """
SELECT page.*, (SELECT a.id FROM public.image_assets a WHERE a.store_id = page.id) AS thumbnail_asset_id
FROM ({query}) page ORDER BY {ordering}
"""


class SQLPublicReadSource:
    def __init__(self, pool, *, acquire_timeout=5.0, thumbnails=False):
        self.pool = pool
        self.acquire_timeout = acquire_timeout
        self.thumbnails = thumbnails

    @asynccontextmanager
    async def open(self, request):
        try:
            async with self.pool.acquire(timeout=self.acquire_timeout) as connection:
                async with connection.transaction(isolation="repeatable_read", readonly=True):
                    audit = (await audit_public_reader(connection, thumbnails=True) if self.thumbnails
                             else await audit_public_reader(connection))
                    if not audit.passed:
                        raise ReadSourceUnavailable()
                    reader = SQLPublicReadReader(connection, request, thumbnails=self.thumbnails)
                    await reader.prepare()
                    yield reader
        except (asyncpg.PostgresError, asyncpg.InterfaceError, OSError, TimeoutError):
            raise ReadSourceUnavailable() from None


class SQLPublicReadReader:
    def __init__(self, connection, request, *, thumbnails=False):
        self.connection, self.request = connection, request
        self.thumbnails = thumbnails
        self.parent_exists = False
        self.parent = None

    async def prepare(self):
        connection, request = self.connection, self.request
        record = await connection.fetchrow(CATALOG_SQL, CATALOG_LIMIT + 1)
        try:
            categories, regions, versions = (json.loads(record[name]) for name in ("categories", "regions", "versions"))
        except (KeyError, TypeError, ValueError):
            raise InvalidReadData("Invalid SQL catalog encoding.") from None
        if any(not isinstance(rows, list) for rows in (categories, regions, versions)):
            raise InvalidReadData("Invalid SQL catalog shape.")
        if len(categories) > CATALOG_LIMIT or len(regions) > CATALOG_LIMIT or len(versions) != 1:
            raise InvalidReadData("Invalid or oversized SQL catalog.")
        catalog = RegionCatalog(str(versions[0]["version"]), tuple(
            Region(r["code"], r["level"], r["parent_code"], r["is_active"]) for r in regions))
        self.metadata = PublicReadSnapshot((), catalog,
            {r["code"]: r["name"] for r in categories if r["is_active"]},
            {r["code"]: r["name"] for r in regions})
        if request.operation == "menus":
            self.parent_exists = await connection.fetchval("SELECT EXISTS(SELECT 1 FROM public.stores WHERE id = $1)", request.store_id)
        elif request.operation == "detail":
            query = f"SELECT {STORE_COLUMNS} FROM public.stores WHERE id = $1"
            if self.thumbnails:
                query = THUMBNAIL_PAGE_SQL.format(query=query, ordering="id")
            self.parent = await connection.fetchrow(query, request.store_id)
            self.parent_exists = self.parent is not None

    async def snapshot(self, position):
        request = self.request
        if request.operation == "detail":
            rows = [self.parent] if self.parent_exists else []
        elif request.operation == "list":
            query = request.query
            enabled = None if query.region is None else [r.code for r in self.metadata.catalog.regions
                if self.metadata.catalog.enabled(r.code) and self.metadata.catalog.matches(r.code, query.region)]
            # SQL fragments are constants selected by the already validated enum.
            if query.sort == "newest":
                continuation = "($9::timestamptz IS NULL OR (created_at,id) < ($9,$10::uuid))"
                ordering = "created_at DESC,id DESC"
                timestamp = datetime.fromisoformat(position[0]) if position else None
                identity = position[1] if position else None
                arguments = (timestamp, UUID(identity) if identity else None)
            else:
                continuation = "($9::integer IS NULL OR (CASE WHEN distance_m IS NULL THEN 1 ELSE 0 END,COALESCE(distance_m,0),id) > ($9,$10::bigint,$11::uuid))"
                ordering = "CASE WHEN distance_m IS NULL THEN 1 ELSE 0 END,COALESCE(distance_m,0),id"
                timestamp, identity = None, position[2] if position else None
                null_order, distance = position[:2] if position else (None, None)
                arguments = (null_order, distance, UUID(identity) if identity else None)
            sql = LIST_SQL.format(continuation=continuation, ordering=ordering)
            if self.thumbnails:
                sql = THUMBNAIL_PAGE_SQL.format(query=sql, ordering=ordering)
            rows = await self.connection.fetch(sql,
                request.now, query.q, query.category, enabled, query.open_now, query.latitude, query.longitude,
                query.limit + 1, *arguments)
        else:
            raise InvalidReadData("Invalid SQL snapshot operation.")
        if not rows:
            return self.metadata
        identities = [r["id"] for r in rows]
        sessions = await self.connection.fetch(f"SELECT {SESSION_COLUMNS} FROM public.business_sessions WHERE store_id = ANY($1::uuid[]) ORDER BY store_id,start_at,id LIMIT $2",
            identities, SESSION_LIMIT + 1)
        if len(sessions) > SESSION_LIMIT:
            raise InvalidReadData("Complete state schedule exceeds the reviewed SQL bound.")
        grouped = {identity: [] for identity in identities}
        for s in sessions:
            grouped[s["store_id"]].append(Session(s["id"], s["start_at"], s["end_at"],
                Location(s["region_code"], s["place_name"], s["latitude"], s["longitude"]),
                status=s["status"], closed_all=s["is_closed_all"], early_end_at=s["early_end_at"]))
        stores = []
        for row in rows:
            menus = (Menu(row["matching_menu_name"]),) if request.operation == "list" and row["matching_menu_name"] is not None else ()
            store = Store(row["id"], row["name"], row["category_code"], row["created_at"],
                tuple(grouped[row["id"]]), menus, row["base_region_code"],
                description=row["description"] if request.operation == "detail" else None,
                thumbnail_asset_id=row["thumbnail_asset_id"] if self.thumbnails else None)
            if request.operation == "list":
                state = read_state(store, request.now)
                location = state.location
                origin = (query.latitude, query.longitude) if query.latitude is not None else None
                if (state.is_open != row["is_open"] or distance_m(origin, location) != row["distance_m"]
                    or (location.region_code if location else None) != row["display_region"]):
                    raise InvalidReadData("SQL state differs from the canonical calculation.")
            stores.append(store)
        return replace(self.metadata, stores=tuple(stores))

    async def menus(self, position):
        if self.request.operation != "menus" or not self.parent_exists:
            raise InvalidReadData("Invalid SQL menu scope.")
        rows = await self.connection.fetch(f"SELECT {MENU_COLUMNS} FROM public.menus WHERE store_id = $1 AND ($2::bigint IS NULL OR (display_order,id) > ($2,$3::uuid)) ORDER BY display_order,id LIMIT $4",
            self.request.store_id, position[0] if position else None,
            UUID(position[1]) if position else None, self.request.limit + 1)
        if any(r["currency"] != "KRW" for r in rows):
            raise InvalidReadData("Unsupported SQL menu currency.")
        return tuple(Menu(r["name"], id=r["id"], price=r["price"], sold_out=r["is_sold_out"],
                          display_order=r["display_order"]) for r in rows)
