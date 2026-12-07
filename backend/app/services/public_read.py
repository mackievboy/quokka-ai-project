"""Pure public-read calculations over complete internal snapshots, not API DTOs.

Callers must supply all relevant public schedules, including cancelled/closed
ones, independently of a period-limited schedule page. No DB authorization is
provided by these helpers. All values and cursors remain internal candidates.
"""

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from app.core.cursor import CursorCodec, CursorScope, InvalidCursor, conditions_digest


class InvalidQuery(ValueError):
    pass


class InvalidReadData(ValueError):
    pass


def _aware(value: datetime):
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise InvalidReadData("Expected an aware datetime.")


def _coordinates(latitude, longitude):
    if latitude is None and longitude is None:
        return
    if (type(latitude) not in (int, float) or type(longitude) not in (int, float)
            or not -90 <= latitude <= 90 or not -180 <= longitude <= 180
            or not math.isfinite(latitude) or not math.isfinite(longitude)):
        raise ValueError("Invalid coordinate pair.")


@dataclass(frozen=True)
class Region:
    code: str
    level: str
    parent_code: str | None = None
    active: bool = True


@dataclass(frozen=True)
class RegionCatalog:
    version: str
    regions: tuple[Region, ...]

    def __post_init__(self):
        if not isinstance(self.regions, tuple) or not self.version:
            raise InvalidReadData("Invalid catalog.")
        by_code = {r.code: r for r in self.regions}
        if len(by_code) != len(self.regions):
            raise InvalidReadData("Duplicate region code.")
        for r in self.regions:
            parent = by_code.get(r.parent_code)
            if (not r.code or r.level not in {"sido", "sigungu"}
                    or (r.level == "sido" and r.parent_code is not None)
                    or (r.level == "sigungu" and (parent is None or parent.level != "sido"))):
                raise InvalidReadData("Invalid region hierarchy.")

    def get(self, code: str) -> Region:
        for region in self.regions:
            if region.code == code:
                return region
        raise InvalidReadData("Unknown stored region.")

    def enabled(self, code: str) -> bool:
        region = self.get(code)
        return region.active and (region.parent_code is None or self.get(region.parent_code).active)

    def matches(self, selected: str | None, requested: str | None) -> bool:
        if requested is not None:
            try:
                if not self.enabled(requested):
                    raise InvalidQuery("Inactive region filter.")
            except InvalidReadData:
                raise InvalidQuery("Unknown region filter.") from None
        if selected is None:
            return requested is None
        region = self.get(selected)
        if not self.enabled(selected):
            raise InvalidReadData("Inactive stored region.")
        return (requested is None or selected == requested
                or (self.get(requested).level == "sido" and region.parent_code == requested))


@dataclass(frozen=True)
class Location:
    region_code: str | None = None
    place_name: str | None = None
    latitude: float | None = None
    longitude: float | None = None

    def __post_init__(self):
        try:
            _coordinates(self.latitude, self.longitude)
        except ValueError:
            raise InvalidReadData("Invalid stored coordinate pair.") from None


@dataclass(frozen=True)
class Session:
    id: UUID
    start_at: datetime
    end_at: datetime
    location: Location
    status: str = "confirmed"
    public: bool = True
    deleted: bool = False
    closed_all: bool = False
    early_end_at: datetime | None = None

    def __post_init__(self):
        _aware(self.start_at)
        _aware(self.end_at)
        if self.early_end_at is not None:
            _aware(self.early_end_at)
        if (not isinstance(self.id, UUID) or self.status not in {"draft", "confirmed", "cancelled"}
                or self.end_at <= self.start_at
                or (self.early_end_at is not None
                    and not self.start_at < self.early_end_at <= self.end_at)):
            raise InvalidReadData("Invalid session.")

    @property
    def effective_end(self) -> datetime:
        return self.early_end_at or self.end_at


@dataclass(frozen=True)
class Menu:
    name: str
    public: bool = True
    selling: bool = True
    deleted: bool = False
    sold_out: bool = False
    id: UUID | None = None
    price: int | None = None
    display_order: int = 0


@dataclass(frozen=True)
class Store:
    id: UUID
    name: str
    category: str
    created_at: datetime
    sessions: tuple[Session, ...] = ()
    menus: tuple[Menu, ...] = ()
    base_region: str | None = None
    public: bool = True
    public_eligible: bool = True
    deleted: bool = False
    description: str | None = None
    thumbnail_asset_id: UUID | None = None

    def __post_init__(self):
        _aware(self.created_at)
        if self.thumbnail_asset_id is not None and not isinstance(self.thumbnail_asset_id, UUID):
            raise InvalidReadData("Invalid thumbnail reference.")
        if (not isinstance(self.id, UUID) or not isinstance(self.sessions, tuple)
                or not isinstance(self.menus, tuple)
                or len({s.id for s in self.sessions}) != len(self.sessions)):
            raise InvalidReadData("Invalid store snapshot.")


@dataclass(frozen=True)
class ReadState:
    is_open: bool | None
    current_session: Session | None
    next_session: Session | None
    source: str | None
    location: Location | None
    diagnostic: str | None = None


def read_state(store: Store, now: datetime) -> ReadState:
    """Derive state from the complete public schedule, not a period page."""
    _aware(now)
    known = [s for s in store.sessions if s.public and not s.deleted and s.status != "draft"]
    usable = sorted((s for s in known if s.status == "confirmed" and not s.closed_all),
                    key=lambda s: (s.start_at, s.id))
    # Check scheduled intervals: early closure does not legitimize double booking.
    for previous, following in zip(usable, usable[1:]):
        if following.start_at < previous.end_at:
            return ReadState(None, None, None, None, None, "overlapping_sessions")
    current = next((s for s in usable if s.start_at <= now < s.effective_end), None)
    upcoming = next((s for s in usable if now < s.start_at), None)
    selected = current or upcoming
    source = "current_session" if current else "next_session" if upcoming else "base_region"
    location = selected.location if selected else Location(region_code=store.base_region) if store.base_region else None
    if location == Location():
        location = None
    return ReadState(True if current else False if known else None, current, upcoming,
                     source if location is not None else None, location)


def distance_m(origin: tuple[float, float] | None, location: Location | None) -> int | None:
    if origin is None or location is None or location.latitude is None:
        return None
    _coordinates(*origin)
    lat1, lat2 = math.radians(origin[0]), math.radians(location.latitude)
    dlat = lat2 - lat1
    dlon = math.radians(location.longitude - origin[1])
    a = math.sin(dlat / 2)**2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2)**2
    return math.floor(6371008.8 * 2 * math.asin(math.sqrt(min(1.0, max(0.0, a)))) + 0.5)


@dataclass(frozen=True)
class ReadQuery:
    q: str = ""
    category: str | None = None
    region: str | None = None
    open_now: bool = False
    sort: str = "newest"
    latitude: float | None = None
    longitude: float | None = None
    limit: int = 20

    def __post_init__(self):
        if not isinstance(self.q, str):
            raise InvalidQuery("Invalid search text.")
        object.__setattr__(self, "q", self.q.strip())
        if (len(self.q) > 100 or type(self.open_now) is not bool
                or type(self.limit) is not int or not 1 <= self.limit <= 100
                or self.sort not in {"newest", "distance"}
                or any(v is not None and (not isinstance(v, str) or not v) for v in (self.category, self.region))):
            raise InvalidQuery("Invalid read query.")
        try:
            _coordinates(self.latitude, self.longitude)
        except ValueError:
            raise InvalidQuery("Invalid coordinate pair.") from None
        if self.sort == "distance" and self.latitude is None:
            raise InvalidQuery("Distance sort requires coordinates.")
        if self.latitude is not None:
            object.__setattr__(self, "latitude", float(self.latitude) or 0.0)
            object.__setattr__(self, "longitude", float(self.longitude) or 0.0)

    def scope(self, catalog_version: str) -> CursorScope:
        return CursorScope("/stores", catalog_version, conditions_digest(vars(self)))


@dataclass(frozen=True)
class ReadItem:
    store: Store
    state: ReadState
    distance_m: int | None


@dataclass(frozen=True)
class ReadPage:
    items: tuple[ReadItem, ...]
    next_cursor: str | None


def _key(item: ReadItem, sort: str) -> tuple:
    if sort == "newest":
        return (item.store.created_at.astimezone(timezone.utc).isoformat(), str(item.store.id))
    return (1 if item.distance_m is None else 0, item.distance_m or 0, str(item.store.id))


def _validate_key(key: tuple, sort: str):
    try:
        if sort == "newest":
            if len(key) != 2 or not isinstance(key[0], str):
                raise InvalidCursor()
            moment = datetime.fromisoformat(key[0])
            _aware(moment)
            if moment.astimezone(timezone.utc).isoformat() != key[0]:
                raise InvalidCursor()
        elif (len(key) != 3 or type(key[0]) is not int or key[0] not in (0, 1)
              or type(key[1]) is not int or not 0 <= key[1] <= 20015115
              or (key[0] == 1 and key[1] != 0)):
            raise InvalidCursor()
        if not isinstance(key[-1], str) or str(UUID(key[-1])) != key[-1]:
            raise InvalidCursor()
    except (ValueError, TypeError, AttributeError):
        raise InvalidCursor() from None


def list_stores(stores: tuple[Store, ...], query: ReadQuery, catalog: RegionCatalog,
                categories: frozenset[str], now: datetime, codec: CursorCodec,
                cursor: str | None = None) -> ReadPage:
    """Return a live keyset page; the codec clock and now use the same request clock.

    ReadItem contains internal records and must never be serialized as an API
    response directly. A future HTTP/DB adapter must project public fields and
    obtain the snapshot under its own authorization/transaction boundary.
    """
    _aware(now)
    if len({s.id for s in stores}) != len(stores):
        raise InvalidReadData("Duplicate store.")
    if query.category is not None and query.category not in categories:
        raise InvalidQuery("Unknown category filter.")
    catalog.matches(None, query.region)  # Validate even for empty results.
    scope = query.scope(catalog.version)
    continuation = codec.decode(cursor, scope) if cursor is not None else None
    if continuation is not None:
        _validate_key(continuation.position, query.sort)
    items = []
    origin = (query.latitude, query.longitude) if query.latitude is not None else None
    for store in stores:
        if not store.public or not store.public_eligible or store.deleted:
            continue
        if store.category not in categories:
            raise InvalidReadData("Unknown stored category.")
        state = read_state(store, now)
        region = state.location.region_code if state.location else None
        region_match = catalog.matches(region, query.region)
        if (not region_match or (query.category is not None and query.category != store.category)
                or (query.open_now and state.is_open is not True)):
            continue
        if query.q not in store.name and not any(
                query.q in m.name for m in store.menus if m.public and m.selling and not m.deleted):
            continue
        items.append(ReadItem(store, state, distance_m(origin, state.location)))
    reverse = query.sort == "newest"
    items.sort(key=lambda item: _key(item, query.sort), reverse=reverse)
    if continuation is not None:
        items = [item for item in items if (_key(item, query.sort) < continuation.position
                 if reverse else _key(item, query.sort) > continuation.position)]
    selected = tuple(items[:query.limit])
    next_cursor = (codec.encode(scope, _key(selected[-1], query.sort), continuation=continuation)
                   if len(items) > query.limit else None)
    return ReadPage(selected, next_cursor)
