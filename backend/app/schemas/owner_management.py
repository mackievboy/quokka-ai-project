"""Management projections, separate from the unchanged PR #113 selection DTOs."""
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from pydantic import Field, ValidationError, field_validator
from app.schemas.ad_jobs import Model
from app.security.store_access import OwnerUnavailable


class Times(Model):
    created_at: datetime
    updated_at: datetime

    @field_validator('created_at','updated_at','start_at','end_at','early_end_at',check_fields=False)
    @classmethod
    def utc(cls,value):
        if value is None: return None
        if value.utcoffset() is None: raise ValueError('Timezone required.')
        return value.astimezone(timezone.utc)


class ManagedStore(Times):
    id: str
    name: str
    description: str | None
    category_code: str
    base_region_code: str | None
    thumbnail_asset_id: str | None
    photo_asset_id: str | None
    is_public: bool
    is_public_eligible: bool


class ManagedMenu(Times):
    id: str
    store_id: str
    name: str
    price: int | None
    currency: Literal['KRW']
    is_selling: bool
    is_sold_out: bool
    is_public: bool
    display_order: int = Field(ge=0,le=9007199254740991)
    description: str | None
    is_featured: bool
    image_asset_id: str | None
    ad_selectable: bool


class ManagedSession(Times):
    id: str
    store_id: str
    start_at: datetime
    end_at: datetime
    early_end_at: datetime | None
    status: Literal['draft','confirmed','cancelled']
    is_closed_all: bool
    is_public: bool
    region_code: str | None
    place_name: str | None
    latitude: float | None
    longitude: float | None
    ad_selectable: bool


class SourceAsset(Times):
    id: str
    store_id: str
    state: Literal['pending','completed']
    content_type: Literal['image/jpeg']
    byte_length: int
    width: int
    height: int
    sha256: str


class ManagedMenuPage(Model):
    items: list[ManagedMenu]
    next_after: str | None


class ManagedSessionPage(Model):
    items: list[ManagedSession]
    next_after: str | None


def project(model,row):
    values={name:str(row[name]) if isinstance(row[name],UUID) else row[name]
            for name in model.model_fields if name in row}
    if model is ManagedMenu:
        values['ad_selectable']=row['is_selling'] and not row['is_sold_out'] and row['price'] is not None
    elif model is ManagedSession:
        values['ad_selectable']=(row['status']=='confirmed' and not row['is_closed_all']
            and row['early_end_at'] is None and row['end_at']>datetime.now(timezone.utc))
    try:
        return model.model_validate(values).model_dump(mode='json')
    except ValidationError:
        raise OwnerUnavailable() from None
