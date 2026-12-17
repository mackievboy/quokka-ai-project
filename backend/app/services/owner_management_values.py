"""Internal values matching existing DB constraints, not a finalized HTTP DTO.

Validate complete values after merging a PATCH with the current row. This module
does not grant authority, check active catalogs, choose public/selling defaults,
write data, or change frozen advertisement snapshots.
"""
from datetime import datetime, timezone
from typing import Literal
import unicodedata

from pydantic import Field, field_validator, model_validator

from app.schemas.ad_jobs import Model, canonical_id


def clean_text(value, *, multiline=False):
    if value is None or type(value) is not str:
        return value
    value = unicodedata.normalize('NFC', value).strip()
    if any((ord(char) < 32 and not (multiline and char == '\n'))
           or 127 <= ord(char) <= 159 or 0xD800 <= ord(char) <= 0xDFFF for char in value):
        raise ValueError('Control characters are not allowed.')
    return value or None


class StoreValues(Model):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=2000)
    category_code: str = Field(min_length=1, max_length=64, pattern=r'^[a-z0-9][a-z0-9_-]*$')
    base_region_code: str | None = Field(default=None, min_length=1, max_length=64,
                                         pattern=r'^[a-z0-9][a-z0-9_-]*$')
    photo_asset_id: str | None = None
    is_public: bool

    @field_validator('name', mode='before')
    @classmethod
    def name_text(cls, value):
        return clean_text(value)

    @field_validator('description', mode='before')
    @classmethod
    def description_text(cls, value):
        return clean_text(value, multiline=True)

    @field_validator('photo_asset_id')
    @classmethod
    def thumbnail_id(cls, value):
        return canonical_id(value) if value is not None else None


class MenuValues(Model):
    name: str = Field(min_length=1, max_length=100)
    price: int | None = Field(default=None, ge=0, le=100000000)
    currency: Literal['KRW']
    is_selling: bool
    is_sold_out: bool
    is_public: bool
    display_order: int = Field(ge=0, le=9007199254740991)
    description: str | None = Field(default=None, max_length=200)
    is_featured: bool = False
    image_asset_id: str | None = None

    @field_validator('name', mode='before')
    @classmethod
    def name_text(cls, value):
        return clean_text(value)

    @field_validator('description', mode='before')
    @classmethod
    def description_text(cls,value):
        return clean_text(value,multiline=True)

    @field_validator('image_asset_id')
    @classmethod
    def photo_id(cls,value):
        return canonical_id(value) if value is not None else None


class BusinessSessionValues(Model):
    start_at: datetime
    end_at: datetime
    early_end_at: datetime | None = None
    status: Literal['draft', 'confirmed', 'cancelled']
    is_closed_all: bool
    is_public: bool
    region_code: str | None = Field(default=None, min_length=1, max_length=64,
                                    pattern=r'^[a-z0-9][a-z0-9_-]*$')
    place_name: str | None = Field(default=None, max_length=200)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)

    @field_validator('place_name', mode='before')
    @classmethod
    def place_text(cls, value):
        return clean_text(value)

    @field_validator('start_at', 'end_at', 'early_end_at')
    @classmethod
    def instant(cls, value):
        if value is None:
            return None
        if value.utcoffset() is None:
            raise ValueError('An explicit timezone is required.')
        return value.astimezone(timezone.utc)

    @model_validator(mode='after')
    def interval_and_coordinates(self):
        if self.end_at <= self.start_at:
            raise ValueError('End must be after start.')
        if self.early_end_at is not None and not self.start_at < self.early_end_at <= self.end_at:
            raise ValueError('Early end must be within the business interval.')
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError('Coordinates must be present or absent together.')
        return self


def merge_management_values(current, changes):
    """Keep omitted fields, allow explicit nullable clears, recheck cross-fields.

    A repository must independently authorize, lock/CAS the current row, validate
    active catalog and asset ownership, and persist just the allowed columns.
    The caller must not use this as a generic setattr/SQL-column mapping helper.
    """
    if type(current) not in (StoreValues, MenuValues, BusinessSessionValues):
        raise ValueError('Current management values are required.')
    if type(changes) is not dict or not changes:
        raise ValueError('At least one editable field is required.')
    return type(current).model_validate({**current.model_dump(), **changes})
