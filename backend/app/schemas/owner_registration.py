"""Candidate Pydantic models for owner registration applications and review decisions.

Never expose raw business numbers, ciphertexts, HMAC digests, verification_ref values,
applicant/reviewer internal identifiers, or idempotency keys in public responses or errors.
"""

from __future__ import annotations

from datetime import datetime
import hashlib
import json
import re
from typing import Literal
import unicodedata
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.ad_jobs import canonical_id, idempotency_key

ApplicationType = Literal["new_business_store", "additional_store", "existing_store_access"]
ApplicationStatus = Literal["submitted", "under_review", "approved", "rejected", "withdrawn"]
ApplicationAction = Literal["submitted", "review_started", "approved", "rejected", "withdrawn", "membership_revoked"]
ActorType = Literal["applicant", "reviewer", "system"]

CATEGORY_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
REASON_CODE_PATTERN = re.compile(r"^[A-Z0-9_]{1,64}$")
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
APPLICATION_INPUT_FIELDS = (
    "verification_ref",
    "application_type",
    "store_name",
    "category_code",
    "operating_area",
    "description",
    "target_store_id",
    "idempotency_key",
)


def _clean_text(value: str, *, field_name: str, max_length: int, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise ValueError(f"Invalid {field_name}.")
    normalized = unicodedata.normalize("NFC", value).strip()
    if len(normalized) > max_length:
        raise ValueError(f"{field_name} exceeds maximum length.")
    if any(ord(ch) < 32 or ord(ch) == 127 or 0xD800 <= ord(ch) <= 0xDFFF for ch in normalized):
        raise ValueError(f"{field_name} contains forbidden characters.")
    if not normalized and not allow_empty:
        raise ValueError(f"{field_name} must not be empty.")
    return normalized


class OwnerApplicationCreate(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)

    verification_ref: str = Field(repr=False, min_length=32, max_length=128)
    application_type: ApplicationType = "new_business_store"
    store_name: str = Field(max_length=100)
    category_code: str = Field(max_length=64)
    operating_area: str = Field(max_length=200)
    description: str | None = Field(default=None, max_length=50)
    target_store_id: str | None = None

    @field_validator("verification_ref")
    @classmethod
    def check_ref(cls, value: str) -> str:
        if not value.isascii() or any(ord(ch) <= 32 or ord(ch) == 127 for ch in value):
            raise ValueError("Invalid verification reference.")
        return value

    @field_validator("store_name")
    @classmethod
    def check_store_name(cls, value: str) -> str:
        return _clean_text(value, field_name="store_name", max_length=100)

    @field_validator("category_code")
    @classmethod
    def check_category(cls, value: str) -> str:
        cleaned = value.strip()
        if CATEGORY_PATTERN.fullmatch(cleaned) is None:
            raise ValueError("Invalid category_code.")
        return cleaned

    @field_validator("operating_area")
    @classmethod
    def check_area(cls, value: str) -> str:
        return _clean_text(value, field_name="operating_area", max_length=200)

    @field_validator("description")
    @classmethod
    def check_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = _clean_text(value, field_name="description", max_length=50, allow_empty=True)
        return cleaned or None

    @field_validator("target_store_id")
    @classmethod
    def check_target_store_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return canonical_id(value)

    @model_validator(mode="after")
    def check_target_store_rule(self) -> OwnerApplicationCreate:
        if self.application_type == "existing_store_access" and self.target_store_id is None:
            raise ValueError("target_store_id is required for existing_store_access.")
        if self.application_type != "existing_store_access" and self.target_store_id is not None:
            raise ValueError("target_store_id is only allowed for existing_store_access.")
        return self

    def fingerprint(self) -> str:
        """Deterministic SHA-256 over canonical input (hashes verification_ref so raw ref is never stored)."""
        ref_digest = hashlib.sha256(b"quokka:verification_ref:" + self.verification_ref.encode("ascii")).hexdigest()
        canonical = json.dumps(
            {
                "application_type": self.application_type,
                "category_code": self.category_code,
                "description": self.description,
                "operating_area": self.operating_area,
                "store_name": self.store_name,
                "target_store_id": self.target_store_id,
                "verification_ref_sha256": ref_digest,
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class OwnerApplicationView(BaseModel):
    """Applicant-safe view: omits raw business number, ciphertext, HMAC, ref, and reviewer PII."""

    model_config = ConfigDict(extra="forbid")

    id: str
    application_type: ApplicationType
    status: ApplicationStatus
    version: int
    requested_store_name: str
    requested_category_code: str
    requested_operating_area: str
    requested_description: str | None
    masked_business_number: str
    safe_reason_code: str | None
    approved_store_id: str | None
    created_at: datetime
    updated_at: datetime


class OwnerApplicationEventView(BaseModel):
    """Applicant-safe audit event view: omits internal actor IDs and sensitive verification artifacts."""

    model_config = ConfigDict(extra="forbid")

    version: int
    previous_status: ApplicationStatus | None
    status: ApplicationStatus
    actor_type: ActorType
    action: ApplicationAction
    safe_reason_code: str | None
    happened_at: datetime


class OwnerApplicationCreateResponse(BaseModel):
    item: OwnerApplicationView
    replayed: bool


class OwnerApplicationListResponse(BaseModel):
    items: list[OwnerApplicationView]
    next_after: str | None


class OwnerApplicationDetailResponse(BaseModel):
    item: OwnerApplicationView
    events: list[OwnerApplicationEventView]


class OwnerReviewDecisionInput(BaseModel):
    """Internal reviewer decision input; HTTP exposure stays disabled until admin policy is finalized."""

    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)

    decision_idempotency_key: str
    owner_identity_verified: bool
    safe_reason_code: str | None = None
    request_id: str | None = None

    @field_validator("decision_idempotency_key")
    @classmethod
    def check_key(cls, value: str) -> str:
        return idempotency_key(value)

    @field_validator("safe_reason_code")
    @classmethod
    def check_reason_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if REASON_CODE_PATTERN.fullmatch(value) is None:
            raise ValueError("Invalid safe_reason_code.")
        return value

    @field_validator("request_id")
    @classmethod
    def check_request_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if REQUEST_ID_PATTERN.fullmatch(value) is None:
            raise ValueError("Invalid request_id.")
        return value


class OwnerReviewDecisionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    application: OwnerApplicationView
    business_id: str | None
    store_id: str | None
    membership_granted: bool
    membership_active: bool = False
    membership_revoked: bool = False
    replayed: bool
    duplicate_business_detected: bool


def validate_uuid(raw: str) -> UUID:
    return UUID(canonical_id(raw))
