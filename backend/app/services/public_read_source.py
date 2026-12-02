"""Injected snapshot boundary for public HTTP candidates, with no SQL or credentials.

Snapshots must include complete public state schedules, not a period-limited page.
A future SQL adapter needs reviewed schema/roles/RLS and bounded query planning;
this interface is not permission to load an entire production database.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Protocol
from uuid import UUID

from app.core.cursor import CursorCodec, CursorScope, InvalidCursor, conditions_digest
from app.services.public_read import InvalidReadData, Location, Menu, RegionCatalog, Session, Store


class ReadSourceUnavailable(RuntimeError):
    """A source must translate known availability failures to this safe category."""


class StoreNotFound(LookupError):
    pass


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
    async def snapshot(self) -> PublicReadSnapshot:
        """Read one consistent snapshot; no cross-request positive permission cache."""
        ...


@dataclass(frozen=True)
class PublicReadRuntime:
    source: PublicReadSource
    cursor_codec: CursorCodec
    source_timeout: float = 5.0

    def __post_init__(self):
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
    scope = CursorScope("/stores/{store_id}/menus", catalog_version,
                        conditions_digest({"limit": limit}), str(store.id))
    continuation = codec.decode(cursor, scope) if cursor is not None else None
    position = continuation.position if continuation else None
    if position is not None:
        try:
            if (len(position) != 2 or type(position[0]) is not int or position[0] < 0
                    or not isinstance(position[1], str) or str(UUID(position[1])) != position[1]):
                raise InvalidCursor()
        except (ValueError, TypeError, AttributeError):
            raise InvalidCursor() from None
    menus = [m for m in store.menus if m.public and m.selling and not m.deleted]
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
