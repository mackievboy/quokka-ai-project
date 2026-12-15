"""Backend HTTP models for PR #44; never retain input in representations."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_serializer

from app.services.nts import (normalize_business_number, normalize_opening_date,
                              normalize_representative)

INPUT_FIELDS = ("business_number", "opening_date", "representative_name")


class VerificationInput(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)

    business_number: str = Field(repr=False, max_length=32)
    opening_date: str = Field(repr=False, max_length=16)
    representative_name: str = Field(repr=False, max_length=100)

    @field_validator("business_number")
    @classmethod
    def number(cls, value):
        return normalize_business_number(value)

    @field_validator("opening_date")
    @classmethod
    def opening(cls, value):
        return normalize_opening_date(value)

    @field_validator("representative_name")
    @classmethod
    def representative(cls, value):
        return normalize_representative(value)


class VerificationResult(BaseModel):
    matched: bool
    business_state: Literal["active", "suspended", "closed"] | None
    verification_ref: str | None = Field(default=None, repr=False)
    expires_at: datetime | None = None

    @model_serializer(mode="plain")
    def serialize_backward_compatible(self) -> dict[str, object]:
        """Keep exact 2-key payload unless a server proof reference was explicitly issued."""
        payload: dict[str, object] = {
            "matched": self.matched,
            "business_state": self.business_state,
        }
        if self.verification_ref is not None:
            payload["verification_ref"] = self.verification_ref
            payload["expires_at"] = self.expires_at.isoformat() if self.expires_at is not None else None
        return payload


class VerificationResponse(BaseModel):
    item: VerificationResult


class VerificationErrorDetail(BaseModel):
    code: str
    message: str
    fields: list[Literal["business_number", "opening_date", "representative_name"]]


class VerificationErrorResponse(BaseModel):
    error: VerificationErrorDetail
