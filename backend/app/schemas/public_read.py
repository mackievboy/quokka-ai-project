"""Backend-only DTO candidates following PR #20; explicit public projections.

No from_attributes/asdict serialization of internal snapshots is permitted.
URLs require explicit runtime activation after consumer readiness; default is null.
"""

import unicodedata
from urllib.parse import urlsplit
from datetime import datetime, timezone
from typing import Annotated, Generic, Literal, TypeVar
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator, model_validator

from app.services.public_read import InvalidReadData, Location, Menu, ReadItem, Session
from app.services.public_read_source import PublicReadSnapshot

Code = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[a-z0-9][a-z0-9_-]*$")]
Name = Annotated[str, Field(min_length=1, max_length=100)]
PlaceName = Annotated[str, Field(min_length=1, max_length=200)]


class PublicDTO(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True, allow_inf_nan=False)

    @field_validator("*", mode="before")
    @classmethod
    def normalize_text(cls, value, info):
        if info.field_name in {"name", "description", "place_name"} and isinstance(value, str):
            return unicodedata.normalize("NFC", value).strip()
        return value


class Category(PublicDTO):
    code: Code
    name: Name


class RegionRef(PublicDTO):
    code: Code
    name: Name


class Coordinates(PublicDTO):
    latitude: Annotated[float, Field(ge=-90, le=90)] | None
    longitude: Annotated[float, Field(ge=-180, le=180)] | None

    @field_validator("latitude", "longitude", mode="before")
    @classmethod
    def numeric_coordinate(cls, value):
        if value is not None and type(value) not in (int, float):
            raise ValueError("Expected a number.")
        return value

    @model_validator(mode="after")
    def paired_coordinates(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Coordinates must be supplied together.")
        return self


class DisplayLocation(Coordinates):
    source: Literal["current_session", "next_session", "base_region"]
    region: RegionRef | None
    place_name: PlaceName | None

    @model_validator(mode="after")
    def base_has_no_coordinates(self):
        if self.source == "base_region" and self.latitude is not None:
            raise ValueError("A base region has no inferred coordinates.")
        return self


class PublicSession(Coordinates):
    id: UUID
    store_id: UUID
    start_at: datetime
    end_at: datetime
    region: RegionRef | None
    place_name: PlaceName | None

    @model_validator(mode="after")
    def aware_interval(self):
        if (self.start_at.utcoffset() is None or self.end_at.utcoffset() is None
                or self.end_at <= self.start_at):
            raise ValueError("Expected an aware, increasing interval.")
        return self

    @field_serializer("start_at", "end_at")
    def utc_time(self, value: datetime):
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


class StoreSummary(PublicDTO):
    id: UUID
    name: Name
    category: Category
    # Only an explicitly enabled runtime projects an eligible immutable asset URL.
    thumbnail_url: Annotated[str, Field(max_length=2048)] | None

    @model_validator(mode="after")
    def safe_thumbnail_reference(self):
        if self.thumbnail_url is not None:
            url = urlsplit(self.thumbnail_url)
            prefix = f"/stores/{self.id}/thumbnails/"
            if (url.scheme != "https" or not url.hostname or url.username is not None or url.password is not None
                or "?" in self.thumbnail_url or "#" in self.thumbnail_url
                or not url.path.startswith(prefix)):
                raise ValueError("Invalid public thumbnail URL.")
            asset = url.path[len(prefix):]
            if str(UUID(asset)) != asset:
                raise ValueError("Invalid public thumbnail version.")
        return self
    is_open: bool | None
    display_location: DisplayLocation | None
    distance_m: Annotated[int, Field(ge=0)] | None


class StoreDetail(StoreSummary):
    description: Annotated[str, Field(min_length=1, max_length=2000)] | None
    current_session: PublicSession | None
    next_session: PublicSession | None


class PublicMenu(PublicDTO):
    id: UUID
    store_id: UUID
    name: Name
    price: Annotated[int, Field(ge=0, le=100_000_000)] | None
    currency: Literal["KRW"]
    is_sold_out: bool


T = TypeVar("T")


class Page(PublicDTO, Generic[T]):
    items: tuple[T, ...]
    next_cursor: str | None


class DetailResponse(PublicDTO):
    item: StoreDetail


class ErrorBody(PublicDTO):
    code: str
    message: str
    fields: tuple[str, ...]


class ErrorResponse(PublicDTO):
    error: ErrorBody


def region_ref(code: str | None, snapshot: PublicReadSnapshot) -> RegionRef | None:
    if code is None:
        return None
    if not snapshot.catalog.enabled(code):
        raise InvalidReadData("Inactive public region.")
    try:
        return RegionRef(code=code, name=snapshot.region_names[code])
    except KeyError:
        raise InvalidReadData("Missing public region name.") from None


def location_fields(location: Location, snapshot: PublicReadSnapshot) -> dict:
    return {"region": region_ref(location.region_code, snapshot), "place_name": location.place_name,
            "latitude": location.latitude, "longitude": location.longitude}


def session_dto(session: Session | None, store_id: UUID,
                snapshot: PublicReadSnapshot) -> PublicSession | None:
    if session is None:
        return None
    if not session.public or session.deleted or session.closed_all or session.status != "confirmed":
        raise InvalidReadData("Nonpublic session cannot be projected.")
    return PublicSession(id=session.id, store_id=store_id, start_at=session.start_at,
                         end_at=session.effective_end, **location_fields(session.location, snapshot))


def summary_fields(item: ReadItem, snapshot: PublicReadSnapshot, thumbnail_origin=None) -> dict:
    store, state = item.store, item.state
    if not store.public or not store.public_eligible or store.deleted:
        raise InvalidReadData("Nonpublic store cannot be projected.")
    try:
        category = Category(code=store.category, name=snapshot.category_names[store.category])
    except KeyError:
        raise InvalidReadData("Missing public category.") from None
    location = (DisplayLocation(source=state.source, **location_fields(state.location, snapshot))
                if state.location is not None else None)
    return {"id": store.id, "name": store.name, "category": category, "thumbnail_url": (
        f"{thumbnail_origin}/stores/{store.id}/thumbnails/{store.thumbnail_asset_id}"
        if thumbnail_origin is not None and store.thumbnail_asset_id is not None else None),
            "is_open": state.is_open, "display_location": location, "distance_m": item.distance_m}


def summary_dto(item: ReadItem, snapshot: PublicReadSnapshot, thumbnail_origin=None) -> StoreSummary:
    return StoreSummary(**summary_fields(item, snapshot, thumbnail_origin))


def detail_dto(item: ReadItem, snapshot: PublicReadSnapshot, thumbnail_origin=None) -> StoreDetail:
    return StoreDetail(**summary_fields(item, snapshot, thumbnail_origin), description=item.store.description,
                       current_session=session_dto(item.state.current_session, item.store.id, snapshot),
                       next_session=session_dto(item.state.next_session, item.store.id, snapshot))


def menu_dto(menu: Menu, store_id: UUID) -> PublicMenu:
    if not menu.public or not menu.selling or menu.deleted:
        raise InvalidReadData("Nonpublic menu cannot be projected.")
    return PublicMenu(id=menu.id, store_id=store_id, name=menu.name, price=menu.price,
                      currency="KRW", is_sold_out=menu.sold_out)
