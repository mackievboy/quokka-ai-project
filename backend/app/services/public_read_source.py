"""Injected snapshot boundary for public HTTP candidates, with no SQL or credentials.

Snapshots must include complete public state schedules, not a period-limited page.
A future SQL adapter needs reviewed schema/roles/RLS and bounded query planning;
this interface is not permission to load an entire production database.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import AsyncContextManager, Literal, Protocol, runtime_checkable
from uuid import UUID

from app.core.cursor import CursorCodec, CursorScope, InvalidCursor, conditions_digest
from app.services.public_read import InvalidReadData, Location, Menu, ReadQuery, RegionCatalog, Session, Store


class ReadSourceUnavailable(RuntimeError):
    """A source must translate known availability failures to this safe category."""


class StoreNotFound(LookupError):
    pass


@dataclass(frozen=True)
class PublicReadRequest:
    """Backend-internal fetch intent, not a completed SQL/keyset query plan.

    No raw cursor or key is sent to the source. Detail/menu fetches must be
    scoped to store_id. The source still must supply full state schedules when
    needed for list/detail. Physical SQL pagination is a separate review gate.
    """
    operation: Literal["list", "detail", "menus"]
    now: datetime
    store_id: UUID | None = None
    query: ReadQuery | None = field(default=None, repr=False)
    limit: int | None = None

    def __post_init__(self):
        if not isinstance(self.now, datetime) or self.now.utcoffset() is None:
            raise InvalidReadData("An aware source request time is required.")
        if self.operation == "list":
            valid = self.store_id is None and isinstance(self.query, ReadQuery) and self.limit is None
        elif self.operation in {"detail", "menus"}:
            valid = isinstance(self.store_id, UUID) and self.query is None
            valid = valid and (self.limit is None if self.operation == "detail" else
                              type(self.limit) is int and 1 <= self.limit <= 100)
        else:
            valid = False
        if not valid:
            raise InvalidReadData("Invalid public-read source scope.")


@dataclass(frozen=True)
class PublicReadSnapshot:
    stores: tuple[Store, ...]
    catalog: RegionCatalog
    category_names: Mapping[str, str]
    region_names: Mapping[str, str]

    def __post_init__(self):
        if (not isinstance(self.stores, tuple)
                or len({s.id for s in self.stores}) != len(self.stores)):
            raise InvalidReadData("Invalid public-read snapshot.")
        object.__setattr__(self, "category_names", MappingProxyType(dict(self.category_names)))
        object.__setattr__(self, "region_names", MappingProxyType(dict(self.region_names)))

    def validate(self) -> None:
        """Reject malformed source flags before truthiness can widen public access."""
        if not isinstance(self.catalog, RegionCatalog):
            raise InvalidReadData("Invalid source catalog.")
        for store in self.stores:
            if (not isinstance(store, Store) or not isinstance(store.name, str)
                    or not isinstance(store.category, str)
                    or any(type(value) is not bool for value in (
                        store.public, store.public_eligible, store.deleted))):
                raise InvalidReadData("Invalid source store.")
            for menu in store.menus:
                if (not isinstance(menu, Menu) or not isinstance(menu.name, str)
                        or any(type(value) is not bool for value in (
                            menu.public, menu.selling, menu.deleted, menu.sold_out))):
                    raise InvalidReadData("Invalid source menu.")
            for session in store.sessions:
                if (not isinstance(session, Session) or not isinstance(session.location, Location)
                        or any(type(value) is not bool for value in (
                            session.public, session.deleted, session.closed_all))):
                    raise InvalidReadData("Invalid source session.")
        if any(type(region.active) is not bool for region in self.catalog.regions):
            raise InvalidReadData("Invalid catalog activation flag.")


class PublicReadSource(Protocol):
    async def snapshot(self, request: PublicReadRequest) -> PublicReadSnapshot:
        """Read one consistent snapshot; no cross-request positive permission cache."""
        ...


class PublicReadPageReader(Protocol):
    metadata: PublicReadSnapshot
    parent_exists: bool

    async def snapshot(self, position: tuple | None) -> PublicReadSnapshot: ...
    async def menus(self, position: tuple | None) -> tuple[Menu, ...]: ...


@runtime_checkable
class PublicReadPageSource(Protocol):
    def open(self, request: PublicReadRequest) -> AsyncContextManager[PublicReadPageReader]:
        """One bounded page in one transaction; only verified positions cross in."""
        ...


@dataclass(frozen=True)
class PublicReadRuntime:
    source: PublicReadSource | PublicReadPageSource
    cursor_codec: CursorCodec
    source_timeout: float = 5.0
    thumbnail_origin: str | None = None

    def __post_init__(self):
        if self.thumbnail_origin is not None:
            from app.core.thumbnails import public_origin
            object.__setattr__(self, "thumbnail_origin", public_origin(self.thumbnail_origin))
        if (type(self.source_timeout) not in (int, float)
                or not math.isfinite(self.source_timeout) or self.source_timeout <= 0):
            raise ValueError("A finite positive source timeout is required.")


def public_store(snapshot: PublicReadSnapshot, store_id: UUID) -> Store:
    for store in snapshot.stores:
        if store.id == store_id and store.public and store.public_eligible and not store.deleted:
            return store
    raise StoreNotFound()


def menu_page(store: Store, catalog_version: str, limit: int, codec: CursorCodec,
              cursor: str | None) -> tuple[tuple[Menu, ...], str | None]:
    """Caller checks the public parent before attempting cursor validation."""
    return menu_page_for_store(store.id, store.menus, catalog_version, limit, codec, cursor)


def menu_cursor(store_id: UUID, catalog_version: str, limit: int, codec: CursorCodec, cursor: str | None):
    scope = CursorScope("/stores/{store_id}/menus", catalog_version,
                        conditions_digest({"limit": limit}), str(store_id))
    continuation = codec.decode(cursor, scope) if cursor is not None else None
    position = continuation.position if continuation else None
    if position is not None:
        try:
            if (len(position) != 2 or type(position[0]) is not int or position[0] < 0
                    or not isinstance(position[1], str) or str(UUID(position[1])) != position[1]):
                raise InvalidCursor()
        except (ValueError, TypeError, AttributeError):
            raise InvalidCursor() from None
    return scope, continuation


def menu_page_for_store(store_id: UUID, supplied: tuple[Menu, ...], catalog_version: str,
                        limit: int, codec: CursorCodec, cursor: str | None):
    scope, continuation = menu_cursor(store_id, catalog_version, limit, codec, cursor)
    position = continuation.position if continuation else None
    menus = [m for m in supplied if m.public and m.selling and not m.deleted]
    if (any(not isinstance(m.id, UUID) or type(m.display_order) is not int
            or not 0 <= m.display_order <= 10**16 for m in menus)
            or len({m.id for m in menus}) != len(menus)):
        raise InvalidReadData("Invalid menu identity or ordering.")
    menus.sort(key=lambda m: (m.display_order, str(m.id)))
    if position is not None:
        menus = [m for m in menus if (m.display_order, str(m.id)) > position]
    selected = tuple(menus[:limit])
    next_cursor = (codec.encode(scope, (selected[-1].display_order, str(selected[-1].id)),
                               continuation=continuation) if len(menus) > limit else None)
    return selected, next_cursor
