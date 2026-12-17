"""Private owner selection responses; never reuse public catalog visibility."""
from datetime import datetime, timezone
from typing import Literal

from pydantic import field_validator

from app.schemas.ad_jobs import Model


class OwnerMenu(Model):
    id: str
    name: str
    price: int | None
    currency: Literal['KRW']
    is_selling: bool
    is_sold_out: bool
    ad_selectable: bool


class OwnerMenuPage(Model):
    items: list[OwnerMenu]
    next_after: str | None


class OwnerBusinessSession(Model):
    id: str
    start_at: datetime
    end_at: datetime
    early_end_at: datetime | None
    place_name: str | None
    status: str
    is_closed_all: bool
    ad_selectable: bool

    @field_validator('start_at', 'end_at', 'early_end_at')
    @classmethod
    def utc(cls, value):
        if value is None:
            return None
        if value.utcoffset() is None:
            raise ValueError('An explicit timezone is required.')
        return value.astimezone(timezone.utc)


class OwnerBusinessSessionPage(Model):
    items: list[OwnerBusinessSession]
    next_after: str | None
