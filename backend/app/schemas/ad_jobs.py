"""Candidate owner-admission v1 models. No LLM/Image wire schema duplication."""
from datetime import datetime
import hashlib
import json
import re
from typing import Literal
import unicodedata
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

JobState = Literal['accepted', 'processing', 'failed', 'needs_reconciliation']


def canonical_id(value):
    if not isinstance(value, str) or str(UUID(value)) != value:
        raise ValueError('Canonical UUID required.')
    return value


def idempotency_key(value):
    if not isinstance(value, str) or re.fullmatch(r'[A-Za-z0-9._:-]{16,128}', value) is None:
        raise ValueError('Invalid idempotency key.')
    return value


class Model(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid', hide_input_in_errors=True, allow_inf_nan=False)


class JobCreate(Model):
    menu_ids: list[str] = Field(min_length=1, max_length=10, repr=False)
    featured_menu_id: str = Field(repr=False)
    session_id: str = Field(repr=False)
    source_asset_id: str | None = Field(default=None, repr=False)
    mood: str | None = Field(default=None, max_length=20, repr=False)
    promotion: str | None = Field(default=None, max_length=100, repr=False)

    @field_validator('featured_menu_id', 'session_id')
    @classmethod
    def identifier(cls, value):
        return canonical_id(value)

    @field_validator('source_asset_id')
    @classmethod
    def optional_identifier(cls,value):
        return canonical_id(value) if value is not None else None

    @field_validator('menu_ids')
    @classmethod
    def identifiers(cls, values):
        for value in values:
            canonical_id(value)
        if len(set(values)) != len(values):
            raise ValueError('Duplicate menu selection.')
        return values

    @field_validator('mood', 'promotion')
    @classmethod
    def text(cls, value):
        if value is None:
            return value
        value = unicodedata.normalize('NFC', value).strip()
        if any(ord(c) < 32 or 127 <= ord(c) <= 159 or 0xD800 <= ord(c) <= 0xDFFF for c in value):
            raise ValueError('Control character rejected.')
        return value or None

    @model_validator(mode='after')
    def featured_selection(self):
        if self.featured_menu_id not in self.menu_ids:
            raise ValueError('Featured menu must be selected.')
        return self

    def fingerprint(self):
        # Keep historical hashes exactly unchanged for omitted/null source IDs.
        values=self.model_dump(exclude={'source_asset_id'} if self.source_asset_id is None else set())
        data = json.dumps(values, ensure_ascii=False, sort_keys=True,
                          separators=(',', ':'), allow_nan=False).encode('utf-8')
        return hashlib.sha256(data).hexdigest()


class StoreView(Model):
    id: str
    name: str
    category_code: str


class StoreSnapshot(StoreView):
    category_name: str


class MenuSnapshot(Model):
    id: str
    name: str
    price: int | None
    currency: Literal['KRW']
    is_sold_out: bool


class SessionSnapshot(Model):
    id: str
    start_at: datetime
    end_at: datetime
    region_code: str | None
    place_name: str | None
    latitude: float | None
    longitude: float | None

    @model_validator(mode='after')
    def interval(self):
        if self.start_at.tzinfo is None or self.end_at.tzinfo is None or self.end_at <= self.start_at:
            raise ValueError('Invalid session interval.')
        return self


class InputSnapshot(Model):
    schema_version: Literal[1] = 1
    store: StoreSnapshot
    menus: list[MenuSnapshot] = Field(min_length=1, max_length=10)
    session: SessionSnapshot
    featured_menu_id: str
    mood: str | None
    promotion: str | None


class JobView(Model):
    id: str
    store_id: str
    state: JobState
    version: int = Field(ge=0)
    input_snapshot: InputSnapshot = Field(repr=False)
    created_at: datetime
    updated_at: datetime


class JobEvent(Model):
    version: int = Field(ge=0)
    previous_state: JobState | None
    state: JobState
    happened_at: datetime


class JobResponse(Model):
    item: JobView


class AdmissionResponse(JobResponse):
    replayed: bool


class JobPage(Model):
    items: list[JobView]
    next_after: str | None


class StorePage(Model):
    items: list[StoreView]
    next_after: str | None


class EventPage(Model):
    items: list[JobEvent]
    next_after_version: int | None


class ErrorDetail(Model):
    code: str
    message: str
    fields: list[str]


class OwnerErrorResponse(Model):
    error: ErrorDetail
