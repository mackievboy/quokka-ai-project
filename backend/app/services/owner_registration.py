"""Owner registration, verification proof issuance, deduplication, and review boundary.

- Separates authentication, NTS verification, real-owner review, approval, and store membership.
- Never activates admin approval automatically; admin_policy_enabled defaults to False.
- Never leaks raw business numbers, ciphertexts, HMACs, verification_refs, or other users' PII.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import copy
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import math
from typing import Any, Protocol
from uuid import UUID, uuid4

from app.schemas.ad_jobs import idempotency_key as validate_idempotency_key
from app.schemas.owner_registration import (
    ApplicationAction,
    ApplicationStatus,
    ApplicationType,
    OwnerApplicationCreate,
    OwnerApplicationEventView,
    OwnerApplicationView,
    OwnerReviewDecisionInput,
    OwnerReviewDecisionResult,
    validate_uuid,
)
from app.security.business_crypto import (
    BusinessCryptoBundle,
    BusinessNumberHmacDigest,
    BusinessNumberLookupSet,
    EncryptedBusinessNumber,
    generate_verification_ref,
    hash_verification_ref,
    validate_key_version,
)


def normalize_hmac_key_policy(
    active_hmac_key_version: str | None,
    transition_hmac_key_versions: tuple[str, ...] | frozenset[str] | set[str] | list[str] = (),
    *,
    required: bool = False,
) -> tuple[str | None, frozenset[str]]:
    """Validate active & optional transition HMAC key versions (Fail-Closed on invalid config)."""
    if isinstance(transition_hmac_key_versions, (str, bytes, bytearray)):
        raise ValueError("transition_hmac_key_versions must be a collection of key version strings.")
    if active_hmac_key_version is None:
        if required:
            raise ValueError("active_hmac_key_version is required.")
        if tuple(transition_hmac_key_versions):
            raise ValueError("transition_hmac_key_versions requires active_hmac_key_version.")
        return None, frozenset()
    active = validate_key_version(active_hmac_key_version)
    transitions = frozenset(validate_key_version(v) for v in transition_hmac_key_versions)
    return active, frozenset({active, *transitions})
from app.security.jwt import JwtVerifier

DEFAULT_PROOF_TTL_SECONDS = 900  # Candidate default: 15 minutes (subject to team/ops confirmation).


class OwnerRegistrationError(Exception):
    """Safe domain error with fixed code and optional public field names."""

    def __init__(self, code: str, fields: tuple[str, ...] = ()):
        self.code = code
        self.fields = tuple(fields)
        super().__init__(code)


@dataclass(frozen=True)
class ReviewerPrincipal:
    """Server-verified reviewer identity (never constructed from request body or user_metadata)."""

    reviewer_id: UUID
    role: str = "owner_reviewer"


class ReviewerAuthorizer(Protocol):
    """Server-side verifier that confirms a caller holds explicit reviewer authority."""

    async def verify_reviewer(self, principal: ReviewerPrincipal) -> bool: ...


class StaticAllowlistReviewerAuthorizer:
    """Test/CLI authorizer backed by an explicit server-side set of approved reviewer UUIDs."""

    def __init__(self, allowed_reviewer_ids: set[UUID]):
        self._allowed = frozenset(allowed_reviewer_ids)

    async def verify_reviewer(self, principal: ReviewerPrincipal) -> bool:
        return isinstance(principal, ReviewerPrincipal) and principal.reviewer_id in self._allowed


@dataclass
class VerificationProofRecord:
    id: UUID
    ref_hash: bytes = field(repr=False)
    user_id: UUID
    purpose: str
    idempotency_key: str | None
    request_hash: str | None
    ciphertext: bytes = field(repr=False)
    enc_key_version: str
    primary_hmac: BusinessNumberHmacDigest = field(repr=False)
    secondary_hmac: BusinessNumberHmacDigest | None = field(default=None, repr=False)
    masked_business_number: str = ""
    verified_state: str = "active"
    verified_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    expires_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    consumed_at: datetime | None = None
    consumed_by_application_id: UUID | None = None


@dataclass
class BusinessRecord:
    id: UUID
    ciphertext: bytes = field(repr=False)
    enc_key_version: str
    masked_business_number: str
    verified_state: str
    verified_at: datetime
    created_at: datetime
    updated_at: datetime


@dataclass
class StoreRecord:
    id: UUID
    name: str
    category_code: str
    description: str | None
    is_public: bool = False
    is_public_eligible: bool = False
    deleted_at: datetime | None = None


@dataclass
class StoreMembershipRecord:
    store_id: UUID
    user_id: UUID
    granted_at: datetime
    revoked_at: datetime | None = None


@dataclass
class BusinessMembershipRecord:
    business_id: UUID
    user_id: UUID
    role: str
    granted_at: datetime
    revoked_at: datetime | None = None


@dataclass
class ApplicationRecord:
    id: UUID
    applicant_user_id: UUID
    verification_proof_id: UUID
    idempotency_key: str
    request_hash: str
    application_type: ApplicationType
    target_store_id: UUID | None
    business_id: UUID | None
    duplicate_business_detected: bool
    requested_store_name: str
    requested_category_code: str
    requested_operating_area: str
    requested_description: str | None
    masked_business_number: str
    status: ApplicationStatus
    version: int
    safe_reason_code: str | None
    approved_store_id: UUID | None
    reviewed_by: UUID | None
    reviewed_at: datetime | None
    review_idempotency_key: str | None
    created_at: datetime
    updated_at: datetime


@dataclass
class ApplicationEventRecord:
    application_id: UUID
    version: int
    previous_status: ApplicationStatus | None
    status: ApplicationStatus
    actor_type: str
    actor_id: UUID | None
    action: ApplicationAction
    safe_reason_code: str | None
    request_id: str | None
    happened_at: datetime


def to_application_view(record: ApplicationRecord) -> OwnerApplicationView:
    return OwnerApplicationView(
        id=str(record.id),
        application_type=record.application_type,
        status=record.status,
        version=record.version,
        requested_store_name=record.requested_store_name,
        requested_category_code=record.requested_category_code,
        requested_operating_area=record.requested_operating_area,
        requested_description=record.requested_description,
        masked_business_number=record.masked_business_number,
        safe_reason_code=record.safe_reason_code,
        approved_store_id=str(record.approved_store_id) if record.approved_store_id is not None else None,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def to_event_view(record: ApplicationEventRecord) -> OwnerApplicationEventView:
    return OwnerApplicationEventView(
        version=record.version,
        previous_status=record.previous_status,
        status=record.status,
        actor_type=record.actor_type,  # type: ignore[arg-type]
        action=record.action,
        safe_reason_code=record.safe_reason_code,
        happened_at=record.happened_at,
    )


class VerificationProofIssuer:
    """Issues server-persisted, actor-bound, expiring one-time verification references."""

    def __init__(
        self,
        crypto: BusinessCryptoBundle,
        store: Any,
        *,
        ttl_seconds: int = DEFAULT_PROOF_TTL_SECONDS,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ):
        if type(ttl_seconds) is not int or not 60 <= ttl_seconds <= 3600:
            raise ValueError("Proof TTL must be between 60 and 3600 seconds.")
        self.crypto = crypto
        self.store = store
        self.ttl_seconds = ttl_seconds
        self.clock = clock

    async def issue(
        self,
        user_id: UUID,
        business_number: str,
        verified_state: str,
        idempotency_key: str | None = None,
    ) -> tuple[str, datetime]:
        if verified_state not in {"active", "suspended", "closed"}:
            raise OwnerRegistrationError("VALIDATION_ERROR")
        if idempotency_key is not None:
            try:
                validate_idempotency_key(idempotency_key)
            except ValueError:
                raise OwnerRegistrationError("VALIDATION_ERROR", ("idempotency_key",)) from None
        sealed, lookup_set, masked = self.crypto.seal(business_number)
        raw_ref = generate_verification_ref()
        ref_hash = hash_verification_ref(raw_ref)
        now = self.clock()
        expires_at = now + timedelta(seconds=self.ttl_seconds)
        # Persistence MUST succeed before returning verification_ref to caller.
        await self.store.persist_verification_proof(
            proof_id=uuid4(),
            ref_hash=ref_hash,
            user_id=user_id,
            purpose="owner_registration",
            idempotency_key=idempotency_key,
            request_hash=lookup_set.primary.digest.hex(),
            sealed=sealed,
            lookup_set=lookup_set,
            masked_business_number=masked,
            verified_state=verified_state,
            verified_at=now,
            expires_at=expires_at,
        )
        return raw_ref, expires_at


class InMemoryOwnerRegistrationStore:
    """Atomic, lock-serialized transactional store mirroring PostgreSQL UNIQUE/FK/RLS semantics.

    Used for isolated unit, concurrency, rotation, rollback, and HTTP contract tests without a shared DB.
    """

    def __init__(
        self,
        *,
        active_categories: set[str] | None = None,
        active_hmac_key_version: str | None = None,
        transition_hmac_key_versions: tuple[str, ...] | frozenset[str] = (),
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ):
        active_ver, allowed_vers = normalize_hmac_key_policy(
            active_hmac_key_version,
            transition_hmac_key_versions,
            required=False,
        )
        self.clock = clock
        self._lock = asyncio.Lock()
        self.active_categories: set[str] = set(active_categories or {"snack", "korean", "dessert", "beverage"})
        self.active_hmac_key_version: str | None = active_ver
        self.transition_hmac_key_versions: frozenset[str] = allowed_vers - ({active_ver} if active_ver else set())
        self.businesses: dict[UUID, BusinessRecord] = {}
        # Mirrors PRIMARY KEY (hmac_key_version, hmac_digest) on public.business_number_hmacs
        self.business_hmacs: dict[tuple[str, bytes], UUID] = {}
        self.proofs_by_id: dict[UUID, VerificationProofRecord] = {}
        self.proof_id_by_ref_hash: dict[bytes, UUID] = {}
        self.proof_id_by_user_idem: dict[tuple[UUID, str], UUID] = {}
        self.stores: dict[UUID, StoreRecord] = {}
        # Mirrors UNIQUE(store_id) WHERE unlinked_at IS NULL on public.business_stores
        self.store_to_business: dict[UUID, UUID] = {}
        self.business_memberships: dict[tuple[UUID, UUID], BusinessMembershipRecord] = {}
        self.store_memberships: dict[tuple[UUID, UUID], StoreMembershipRecord] = {}
        self.applications: dict[UUID, ApplicationRecord] = {}
        self.application_id_by_idem: dict[tuple[UUID, str], UUID] = {}
        self.application_events: dict[UUID, list[ApplicationEventRecord]] = {}
        # Test fault-injection hook to verify true transaction rollback on failure.
        self._fail_after_business_upsert: bool = False

    def _snapshot(self) -> dict[str, Any]:
        return copy.deepcopy(
            {
                "businesses": self.businesses,
                "business_hmacs": self.business_hmacs,
                "proofs_by_id": self.proofs_by_id,
                "proof_id_by_ref_hash": self.proof_id_by_ref_hash,
                "proof_id_by_user_idem": self.proof_id_by_user_idem,
                "stores": self.stores,
                "store_to_business": self.store_to_business,
                "business_memberships": self.business_memberships,
                "store_memberships": self.store_memberships,
                "applications": self.applications,
                "application_id_by_idem": self.application_id_by_idem,
                "application_events": self.application_events,
            }
        )

    def _restore(self, snap: dict[str, Any]) -> None:
        self.businesses = snap["businesses"]
        self.business_hmacs = snap["business_hmacs"]
        self.proofs_by_id = snap["proofs_by_id"]
        self.proof_id_by_ref_hash = snap["proof_id_by_ref_hash"]
        self.proof_id_by_user_idem = snap["proof_id_by_user_idem"]
        self.stores = snap["stores"]
        self.store_to_business = snap["store_to_business"]
        self.business_memberships = snap["business_memberships"]
        self.store_memberships = snap["store_memberships"]
        self.applications = snap["applications"]
        self.application_id_by_idem = snap["application_id_by_idem"]
        self.application_events = snap["application_events"]

    async def persist_verification_proof(
        self,
        *,
        proof_id: UUID,
        ref_hash: bytes,
        user_id: UUID,
        purpose: str,
        idempotency_key: str | None,
        request_hash: str | None,
        sealed: EncryptedBusinessNumber,
        lookup_set: BusinessNumberLookupSet,
        masked_business_number: str,
        verified_state: str,
        verified_at: datetime,
        expires_at: datetime,
    ) -> UUID:
        async with self._lock:
            if idempotency_key is not None and (user_id, idempotency_key) in self.proof_id_by_user_idem:
                raise OwnerRegistrationError("IDEMPOTENCY_CONFLICT")
            record = VerificationProofRecord(
                id=proof_id,
                ref_hash=ref_hash,
                user_id=user_id,
                purpose=purpose,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                ciphertext=sealed.ciphertext,
                enc_key_version=sealed.key_version,
                primary_hmac=lookup_set.primary,
                secondary_hmac=lookup_set.secondary,
                masked_business_number=masked_business_number,
                verified_state=verified_state,
                verified_at=verified_at,
                expires_at=expires_at,
            )
            self.proofs_by_id[proof_id] = record
            self.proof_id_by_ref_hash[ref_hash] = proof_id
            if idempotency_key is not None:
                self.proof_id_by_user_idem[(user_id, idempotency_key)] = proof_id
            return proof_id

    async def backfill_proof_secondary_hmac(
        self,
        proof_id: UUID,
        secondary: BusinessNumberHmacDigest,
    ) -> None:
        async with self._lock:
            proof = self.proofs_by_id.get(proof_id)
            if proof is None:
                raise OwnerRegistrationError("VERIFICATION_REF_INVALID")
            if proof.secondary_hmac is not None or secondary.key_version == proof.primary_hmac.key_version:
                raise OwnerRegistrationError("VALIDATION_ERROR")
            proof.secondary_hmac = secondary

    def _find_existing_business_id(self, proof: VerificationProofRecord) -> UUID | None:
        candidates = [proof.primary_hmac]
        if proof.secondary_hmac is not None:
            candidates.append(proof.secondary_hmac)
        for item in sorted(candidates, key=lambda d: d.key_version):
            found = self.business_hmacs.get((item.key_version, item.digest))
            if found is not None:
                return found
        return None

    async def submit_application(
        self,
        actor: UUID,
        idempotency_key: str,
        payload: OwnerApplicationCreate,
        *,
        request_id: str | None = None,
    ) -> tuple[OwnerApplicationView, bool]:
        try:
            key = validate_idempotency_key(idempotency_key)
        except ValueError:
            raise OwnerRegistrationError("VALIDATION_ERROR", ("idempotency_key",)) from None

        fingerprint = payload.fingerprint()
        ref_hash = hash_verification_ref(payload.verification_ref)
        target_store_id = validate_uuid(payload.target_store_id) if payload.target_store_id else None

        async with self._lock:
            snap = self._snapshot()
            try:
                # 1. Check idempotency FIRST (before proof expiry/consumption) so lost commit responses replay safely.
                existing_id = self.application_id_by_idem.get((actor, key))
                if existing_id is not None:
                    existing = self.applications[existing_id]
                    if existing.request_hash != fingerprint:
                        raise OwnerRegistrationError("IDEMPOTENCY_CONFLICT")
                    return to_application_view(existing), True

                if payload.category_code not in self.active_categories:
                    raise OwnerRegistrationError("VALIDATION_ERROR", ("category_code",))

                # 2. Validate server-side verification proof (never trust client flags).
                proof_id = self.proof_id_by_ref_hash.get(ref_hash)
                if proof_id is None:
                    raise OwnerRegistrationError("VERIFICATION_REF_INVALID")
                proof = self.proofs_by_id[proof_id]
                if proof.user_id != actor or proof.purpose != "owner_registration":
                    raise OwnerRegistrationError("VERIFICATION_REF_INVALID")
                if proof.verified_state != "active":
                    raise OwnerRegistrationError("VERIFICATION_REF_INVALID")
                if proof.consumed_at is not None:
                    raise OwnerRegistrationError("VERIFICATION_REF_USED")
                now = self.clock()
                if proof.expires_at <= now:
                    raise OwnerRegistrationError("VERIFICATION_REF_EXPIRED")
                _, accepted_versions = normalize_hmac_key_policy(
                    self.active_hmac_key_version, self.transition_hmac_key_versions
                )
                proof_versions = (proof.primary_hmac.key_version,
                                  proof.secondary_hmac.key_version if proof.secondary_hmac else None)
                if accepted_versions and accepted_versions.isdisjoint(proof_versions):
                    raise OwnerRegistrationError("VERIFICATION_REF_INVALID")

                # 3. Registration runtime does NOT query businesses/HMACs; duplicate detection
                #    happens exclusively inside the isolated reviewer role during review/approval.
                app_id = uuid4()
                proof.consumed_at = now
                proof.consumed_by_application_id = app_id

                record = ApplicationRecord(
                    id=app_id,
                    applicant_user_id=actor,
                    verification_proof_id=proof.id,
                    idempotency_key=key,
                    request_hash=fingerprint,
                    application_type=payload.application_type,
                    target_store_id=target_store_id,
                    business_id=None,
                    duplicate_business_detected=False,
                    requested_store_name=payload.store_name,
                    requested_category_code=payload.category_code,
                    requested_operating_area=payload.operating_area,
                    requested_description=payload.description,
                    masked_business_number=proof.masked_business_number,
                    status="submitted",
                    version=0,
                    safe_reason_code=None,
                    approved_store_id=None,
                    reviewed_by=None,
                    reviewed_at=None,
                    review_idempotency_key=None,
                    created_at=now,
                    updated_at=now,
                )
                self.applications[app_id] = record
                self.application_id_by_idem[(actor, key)] = app_id
                self.application_events[app_id] = [
                    ApplicationEventRecord(
                        application_id=app_id,
                        version=0,
                        previous_status=None,
                        status="submitted",
                        actor_type="applicant",
                        actor_id=actor,
                        action="submitted",
                        safe_reason_code=None,
                        request_id=request_id,
                        happened_at=now,
                    )
                ]
                return to_application_view(record), False
            except Exception:
                self._restore(snap)
                raise

    async def list_applications(
        self,
        actor: UUID,
        *,
        limit: int = 20,
        after: UUID | None = None,
    ) -> tuple[list[OwnerApplicationView], str | None]:
        if type(limit) is not int or not 1 <= limit <= 100:
            raise OwnerRegistrationError("INVALID_QUERY", ("limit",))
        async with self._lock:
            own = [
                rec for rec in self.applications.values()
                if rec.applicant_user_id == actor
            ]
            own.sort(key=lambda r: (r.created_at, str(r.id)), reverse=True)
            if after is not None:
                ids = [r.id for r in own]
                if after in ids:
                    own = own[ids.index(after) + 1:]
                else:
                    own = []
            page = own[:limit]
            next_after = str(page[-1].id) if len(own) > limit else None
            return [to_application_view(r) for r in page], next_after

    async def get_application_detail(
        self,
        actor: UUID,
        application_id: UUID,
    ) -> tuple[OwnerApplicationView, list[OwnerApplicationEventView]]:
        async with self._lock:
            record = self.applications.get(application_id)
            if record is None or record.applicant_user_id != actor:
                raise OwnerRegistrationError("APPLICATION_NOT_FOUND")
            events = [to_event_view(ev) for ev in self.application_events.get(application_id, [])]
            return to_application_view(record), events

    async def approve_application(
        self,
        reviewer_id: UUID,
        application_id: UUID,
        decision: OwnerReviewDecisionInput,
    ) -> OwnerReviewDecisionResult:
        if not decision.owner_identity_verified:
            raise OwnerRegistrationError("VALIDATION_ERROR")

        async with self._lock:
            snap = self._snapshot()
            try:
                app = self.applications.get(application_id)
                if app is None:
                    raise OwnerRegistrationError("APPLICATION_NOT_FOUND")
                if app.applicant_user_id == reviewer_id:
                    raise OwnerRegistrationError("REVIEWER_FORBIDDEN")

                # Idempotent replay check for lost reviewer response (same reviewer only).
                # Query live membership state so revoked memberships are NEVER reported as active or resurrected.
                if (
                    app.review_idempotency_key == decision.decision_idempotency_key
                    and app.reviewed_by == reviewer_id
                    and app.status == "approved"
                ):
                    sm = (
                        self.store_memberships.get((app.approved_store_id, app.applicant_user_id))
                        if app.approved_store_id is not None
                        else None
                    )
                    is_active = sm is not None and sm.revoked_at is None
                    is_revoked = sm is not None and sm.revoked_at is not None
                    return OwnerReviewDecisionResult(
                        application=to_application_view(app),
                        business_id=str(app.business_id) if app.business_id else None,
                        store_id=str(app.approved_store_id) if app.approved_store_id else None,
                        membership_granted=is_active,
                        membership_active=is_active,
                        membership_revoked=is_revoked,
                        replayed=True,
                        duplicate_business_detected=app.duplicate_business_detected,
                    )

                if app.status not in {"submitted", "under_review"}:
                    raise OwnerRegistrationError("INVALID_STATE_TRANSITION")

                proof = self.proofs_by_id[app.verification_proof_id]
                now = self.clock()

                # 1. Deduplicate or create canonical business record (supports dual-HMAC rotation
                #    while NEVER re-persisting retired HMAC key versions after cutover).
                hmac_candidates = [proof.primary_hmac]
                if proof.secondary_hmac is not None:
                    hmac_candidates.append(proof.secondary_hmac)
                try:
                    active_ver, allowed_vers = normalize_hmac_key_policy(
                        self.active_hmac_key_version,
                        self.transition_hmac_key_versions,
                        required=False,
                    )
                except ValueError:
                    raise OwnerRegistrationError("SERVICE_UNAVAILABLE") from None

                if active_ver is not None:
                    eligible = [d for d in hmac_candidates if d.key_version in allowed_vers]
                    if not eligible or (
                        not self.transition_hmac_key_versions
                        and all(d.key_version != active_ver for d in eligible)
                    ):
                        # Fail closed if an unbackfilled retired-version proof arrives after key rotation cutover.
                        raise OwnerRegistrationError("HMAC_KEY_VERSION_STALE")
                    ordered_hmacs = sorted(eligible, key=lambda d: d.key_version)
                else:
                    ordered_hmacs = sorted(hmac_candidates, key=lambda d: d.key_version)

                existing_business_id: UUID | None = None
                for entry in ordered_hmacs:
                    found = self.business_hmacs.get((entry.key_version, entry.digest))
                    if found is not None:
                        existing_business_id = found
                        break

                if existing_business_id is None:
                    business_id = uuid4()
                    self.businesses[business_id] = BusinessRecord(
                        id=business_id,
                        ciphertext=proof.ciphertext,
                        enc_key_version=proof.enc_key_version,
                        masked_business_number=proof.masked_business_number,
                        verified_state=proof.verified_state,
                        verified_at=proof.verified_at,
                        created_at=now,
                        updated_at=now,
                    )
                    duplicate_detected = False
                else:
                    business_id = existing_business_id
                    biz = self.businesses[business_id]
                    biz.verified_state = proof.verified_state
                    biz.verified_at = max(biz.verified_at, proof.verified_at)
                    biz.updated_at = now
                    duplicate_detected = True

                # Register all available HMAC key versions for this canonical business_id.
                for entry in ordered_hmacs:
                    key = (entry.key_version, entry.digest)
                    owner_biz = self.business_hmacs.get(key)
                    if owner_biz is not None and owner_biz != business_id:
                        raise OwnerRegistrationError("BUSINESS_DUPLICATE_CONFLICT")
                    self.business_hmacs[key] = business_id

                if self._fail_after_business_upsert:
                    raise RuntimeError("Injected mid-transaction approval failure.")

                # 2. Link or create store according to application_type.
                if app.application_type == "existing_store_access":
                    if app.target_store_id is None or app.target_store_id not in self.stores:
                        raise OwnerRegistrationError("STORE_NOT_FOUND")
                    linked_biz = self.store_to_business.get(app.target_store_id)
                    if linked_biz != business_id:
                        # Cross-business store takeover blocked!
                        raise OwnerRegistrationError("STORE_NOT_FOUND")
                    store_id = app.target_store_id
                else:
                    # new_business_store or additional_store: always create a private (non-public) store.
                    store_id = uuid4()
                    self.stores[store_id] = StoreRecord(
                        id=store_id,
                        name=app.requested_store_name,
                        category_code=app.requested_category_code,
                        description=app.requested_description,
                        is_public=False,
                        is_public_eligible=False,
                    )
                    self.store_to_business[store_id] = business_id

                # 3. Grant explicit business & store memberships without resurrecting revoked rows.
                biz_role = "manager" if app.application_type == "existing_store_access" else "owner"
                bm_key = (business_id, app.applicant_user_id)
                if bm_key not in self.business_memberships:
                    self.business_memberships[bm_key] = BusinessMembershipRecord(
                        business_id=business_id,
                        user_id=app.applicant_user_id,
                        role=biz_role,
                        granted_at=now,
                        revoked_at=None,
                    )
                sm_key = (store_id, app.applicant_user_id)
                if sm_key not in self.store_memberships:
                    self.store_memberships[sm_key] = StoreMembershipRecord(
                        store_id=store_id,
                        user_id=app.applicant_user_id,
                        granted_at=now,
                        revoked_at=None,
                    )
                sm_live = self.store_memberships[sm_key]
                is_active = sm_live.revoked_at is None
                is_revoked = sm_live.revoked_at is not None

                # 4. Update application status/version & append audit event.
                prev_status = app.status
                app.status = "approved"
                app.version += 1
                app.business_id = business_id
                app.duplicate_business_detected = duplicate_detected
                app.approved_store_id = store_id
                app.safe_reason_code = decision.safe_reason_code
                app.reviewed_by = reviewer_id
                app.reviewed_at = now
                app.review_idempotency_key = decision.decision_idempotency_key
                app.updated_at = now

                self.application_events[app.id].append(
                    ApplicationEventRecord(
                        application_id=app.id,
                        version=app.version,
                        previous_status=prev_status,
                        status="approved",
                        actor_type="reviewer",
                        actor_id=reviewer_id,
                        action="approved",
                        safe_reason_code=decision.safe_reason_code,
                        request_id=decision.request_id,
                        happened_at=now,
                    )
                )
                return OwnerReviewDecisionResult(
                    application=to_application_view(app),
                    business_id=str(business_id),
                    store_id=str(store_id),
                    membership_granted=is_active,
                    membership_active=is_active,
                    membership_revoked=is_revoked,
                    replayed=False,
                    duplicate_business_detected=duplicate_detected,
                )
            except Exception:
                self._restore(snap)
                raise

    async def reject_application(
        self,
        reviewer_id: UUID,
        application_id: UUID,
        decision: OwnerReviewDecisionInput,
    ) -> OwnerReviewDecisionResult:
        async with self._lock:
            snap = self._snapshot()
            try:
                app = self.applications.get(application_id)
                if app is None:
                    raise OwnerRegistrationError("APPLICATION_NOT_FOUND")
                if app.applicant_user_id == reviewer_id:
                    raise OwnerRegistrationError("REVIEWER_FORBIDDEN")
                if (
                    app.review_idempotency_key == decision.decision_idempotency_key
                    and app.reviewed_by == reviewer_id
                    and app.status == "rejected"
                ):
                    return OwnerReviewDecisionResult(
                        application=to_application_view(app),
                        business_id=str(app.business_id) if app.business_id else None,
                        store_id=None,
                        membership_granted=False,
                        replayed=True,
                        duplicate_business_detected=app.duplicate_business_detected,
                    )
                if app.status not in {"submitted", "under_review"}:
                    raise OwnerRegistrationError("INVALID_STATE_TRANSITION")
                now = self.clock()
                prev_status = app.status
                app.status = "rejected"
                app.version += 1
                app.safe_reason_code = decision.safe_reason_code or "REVIEW_REJECTED"
                app.reviewed_by = reviewer_id
                app.reviewed_at = now
                app.review_idempotency_key = decision.decision_idempotency_key
                app.updated_at = now
                self.application_events[app.id].append(
                    ApplicationEventRecord(
                        application_id=app.id,
                        version=app.version,
                        previous_status=prev_status,
                        status="rejected",
                        actor_type="reviewer",
                        actor_id=reviewer_id,
                        action="rejected",
                        safe_reason_code=app.safe_reason_code,
                        request_id=decision.request_id,
                        happened_at=now,
                    )
                )
                return OwnerReviewDecisionResult(
                    application=to_application_view(app),
                    business_id=str(app.business_id) if app.business_id else None,
                    store_id=None,
                    membership_granted=False,
                    replayed=False,
                    duplicate_business_detected=app.duplicate_business_detected,
                )
            except Exception:
                self._restore(snap)
                raise

    async def revoke_store_membership(
        self,
        reviewer_id: UUID,
        store_id: UUID,
        target_user_id: UUID,
        *,
        safe_reason_code: str = "ACCESS_REVOKED",
        request_id: str | None = None,
    ) -> bool:
        async with self._lock:
            sm = self.store_memberships.get((store_id, target_user_id))
            if sm is None or sm.revoked_at is not None:
                return False
            now = self.clock()
            sm.revoked_at = now
            # Append audit record to any approved application matching this store & user.
            for app in self.applications.values():
                if app.approved_store_id == store_id and app.applicant_user_id == target_user_id:
                    next_ver = len(self.application_events[app.id])
                    self.application_events[app.id].append(
                        ApplicationEventRecord(
                            application_id=app.id,
                            version=next_ver,
                            previous_status=app.status,
                            status=app.status,
                            actor_type="reviewer",
                            actor_id=reviewer_id,
                            action="membership_revoked",
                            safe_reason_code=safe_reason_code,
                            request_id=request_id,
                            happened_at=now,
                        )
                    )
            return True

    def has_active_store_membership(self, user_id: UUID, store_id: UUID) -> bool:
        sm = self.store_memberships.get((store_id, user_id))
        store = self.stores.get(store_id)
        return sm is not None and sm.revoked_at is None and store is not None and store.deleted_at is None


@dataclass(repr=False)
class OwnerRegistrationRuntime:
    verifier: JwtVerifier
    repository: Any
    deadline_seconds: float = 10.0

    def __post_init__(self) -> None:
        if (type(self.deadline_seconds) not in (int, float)
                or not math.isfinite(self.deadline_seconds)
                or not 0 < self.deadline_seconds <= 12):
            raise ValueError("Owner registration deadline must be positive and at most 12 seconds.")


class OwnerReviewService:
    """Server-side review/approval boundary.

    Disabled by default (`admin_policy_enabled=False`) until operational admin authentication
    and real-owner verification policies are formally approved.
    """

    def __init__(
        self,
        repository: Any,
        authorizer: ReviewerAuthorizer,
        *,
        admin_policy_enabled: bool = False,
        active_hmac_key_version: str | None = None,
    ):
        repo_active = getattr(repository, "active_hmac_key_version", None)
        if active_hmac_key_version is not None:
            active_hmac_key_version = validate_key_version(active_hmac_key_version)
            if repo_active is not None and repo_active != active_hmac_key_version:
                raise ValueError("active_hmac_key_version does not match repository configuration.")
        if admin_policy_enabled:
            effective = active_hmac_key_version if active_hmac_key_version is not None else repo_active
            if effective is None:
                raise ValueError("active_hmac_key_version is required when admin_policy_enabled=True.")
            validate_key_version(effective)
        self.repository = repository
        self.authorizer = authorizer
        self.admin_policy_enabled = admin_policy_enabled
        self.active_hmac_key_version = active_hmac_key_version

    def _require_valid_hmac_key_version(self) -> None:
        repo_active = getattr(self.repository, "active_hmac_key_version", None)
        effective = self.active_hmac_key_version if self.active_hmac_key_version is not None else repo_active
        try:
            if effective is None:
                raise ValueError("Missing active_hmac_key_version.")
            validate_key_version(effective)
            if (
                self.active_hmac_key_version is not None
                and repo_active is not None
                and repo_active != self.active_hmac_key_version
            ):
                raise ValueError("Mismatched active_hmac_key_version.")
        except ValueError:
            raise OwnerRegistrationError("SERVICE_UNAVAILABLE") from None

    async def _require_authorized_reviewer(self, principal: ReviewerPrincipal) -> UUID:
        if not self.admin_policy_enabled:
            raise OwnerRegistrationError("ADMIN_POLICY_NOT_ENABLED")
        if not isinstance(principal, ReviewerPrincipal) or not await self.authorizer.verify_reviewer(principal):
            raise OwnerRegistrationError("REVIEWER_FORBIDDEN")
        return principal.reviewer_id

    async def approve(
        self,
        principal: ReviewerPrincipal,
        application_id: UUID,
        decision: OwnerReviewDecisionInput,
    ) -> OwnerReviewDecisionResult:
        reviewer_id = await self._require_authorized_reviewer(principal)
        self._require_valid_hmac_key_version()
        return await self.repository.approve_application(reviewer_id, application_id, decision)

    async def reject(
        self,
        principal: ReviewerPrincipal,
        application_id: UUID,
        decision: OwnerReviewDecisionInput,
    ) -> OwnerReviewDecisionResult:
        reviewer_id = await self._require_authorized_reviewer(principal)
        return await self.repository.reject_application(reviewer_id, application_id, decision)

    async def revoke_store_membership(
        self,
        principal: ReviewerPrincipal,
        store_id: UUID,
        target_user_id: UUID,
        *,
        safe_reason_code: str = "ACCESS_REVOKED",
        request_id: str | None = None,
    ) -> bool:
        reviewer_id = await self._require_authorized_reviewer(principal)
        return await self.repository.revoke_store_membership(
            reviewer_id,
            store_id,
            target_user_id,
            safe_reason_code=safe_reason_code,
            request_id=request_id,
        )
