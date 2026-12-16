"""Parameterized asyncpg SQL repositories for owner registration, proofs, and atomic review.

Operates strictly through dedicated least-privilege roles with transaction-local `quokka.user_id`
and FORCE RLS:
- quokka_verification_api_login: persists verification proofs only
- quokka_owner_registration_api_login: consumes own proof & manages own applications (NO ciphertext/HMAC access)
- quokka_owner_reviewer_login: atomic business deduplication, store creation, membership grant/revocation
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime
import math
from typing import Any
from uuid import UUID, uuid4

import asyncpg

from app.schemas.ad_jobs import idempotency_key as validate_idempotency_key
from app.schemas.owner_registration import (
    OwnerApplicationCreate,
    OwnerApplicationEventView,
    OwnerApplicationView,
    OwnerReviewDecisionInput,
    OwnerReviewDecisionResult,
    validate_uuid,
)
from app.security.business_crypto import (
    BusinessNumberLookupSet,
    EncryptedBusinessNumber,
    hash_verification_ref,
)
from app.services.owner_registration import OwnerRegistrationError, normalize_hmac_key_policy

APP_COLUMNS = (
    "id,application_type,status,version,requested_store_name,requested_category_code,"
    "requested_operating_area,requested_description,masked_business_number,safe_reason_code,"
    "approved_store_id,created_at,updated_at"
)


class ScopedRoleDatabase:
    """Transaction-local actor-scoped connection wrapper for a restricted PostgreSQL login role."""

    def __init__(self, pool: Any, expected_role: str, *, timeout: float = 5.0, require_actor: bool = True):
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or not 0 < timeout <= 10:
            raise ValueError("A finite database timeout between 0 and 10 seconds is required.")
        self.pool = pool
        self.expected_role = expected_role
        self.timeout = timeout
        self.require_actor = require_actor

    @asynccontextmanager
    async def transaction(
        self, actor: UUID | None = None, *, write: bool = False, repeatable_read: bool = False
    ):
        if self.require_actor and not isinstance(actor, UUID):
            raise OwnerRegistrationError("SERVICE_UNAVAILABLE")
        try:
            async with asyncio.timeout(self.timeout):
                async with self.pool.acquire(timeout=self.timeout) as connection:
                    isolation = "repeatable_read" if repeatable_read else "read_committed"
                    async with connection.transaction(isolation=isolation, readonly=not write):
                        if write:
                            await connection.execute("SET TRANSACTION READ WRITE")
                        role_row = await connection.fetchrow(
                            "SELECT current_user AS usr, rolsuper, rolbypassrls, "
                            "current_setting('transaction_read_only') AS tx_ro "
                            "FROM pg_roles WHERE rolname = current_user"
                        )
                        expected_ro = "off" if write else "on"
                        if (
                            role_row is None
                            or role_row["usr"] != self.expected_role
                            or role_row["rolsuper"]
                            or role_row["rolbypassrls"]
                            or role_row.get("tx_ro", expected_ro) != expected_ro
                        ):
                            raise OwnerRegistrationError("SERVICE_UNAVAILABLE")
                        await connection.fetchval(
                            "SELECT set_config('quokka.user_id', $1, true)",
                            "" if actor is None else str(actor),
                        )
                        yield connection
        except OwnerRegistrationError:
            raise
        except Exception:
            raise OwnerRegistrationError("SERVICE_UNAVAILABLE") from None


def _row_to_app_view(row) -> OwnerApplicationView:
    return OwnerApplicationView(
        id=str(row["id"]),
        application_type=row["application_type"],
        status=row["status"],
        version=row["version"],
        requested_store_name=row["requested_store_name"],
        requested_category_code=row["requested_category_code"],
        requested_operating_area=row["requested_operating_area"],
        requested_description=row["requested_description"],
        masked_business_number=row["masked_business_number"],
        safe_reason_code=row["safe_reason_code"],
        approved_store_id=str(row["approved_store_id"]) if row["approved_store_id"] is not None else None,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_event_view(row) -> OwnerApplicationEventView:
    return OwnerApplicationEventView(
        version=row["version"],
        previous_status=row["previous_status"],
        status=row["status"],
        actor_type=row["actor_type"],
        action=row["action"],
        safe_reason_code=row["safe_reason_code"],
        happened_at=row["happened_at"],
    )


class SQLVerificationProofStore:
    """Writes server-side verification proofs using quokka_verification_api_login."""

    def __init__(self, database: ScopedRoleDatabase):
        self.database = database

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
        sec_digest = lookup_set.secondary.digest if lookup_set.secondary else None
        sec_version = lookup_set.secondary.key_version if lookup_set.secondary else None
        async with self.database.transaction(user_id, write=True) as conn:
            try:
                await conn.execute(
                    """
                    INSERT INTO public.business_verification_proofs (
                        id, ref_hash, user_id, purpose, idempotency_key, request_hash,
                        business_number_ciphertext, enc_key_version,
                        business_number_hmac, hmac_key_version,
                        secondary_business_number_hmac, secondary_hmac_key_version,
                        masked_business_number, verified_state, verified_at, expires_at
                    )
                    VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16)
                    """,
                    proof_id,
                    ref_hash,
                    user_id,
                    purpose,
                    idempotency_key,
                    request_hash,
                    sealed.ciphertext,
                    sealed.key_version,
                    lookup_set.primary.digest,
                    lookup_set.primary.key_version,
                    sec_digest,
                    sec_version,
                    masked_business_number,
                    verified_state,
                    verified_at,
                    expires_at,
                )
            except asyncpg.UniqueViolationError:
                raise OwnerRegistrationError("IDEMPOTENCY_CONFLICT") from None
        return proof_id


class SQLOwnerRegistrationRepository:
    """Applicant-scoped registration repository using quokka_owner_registration_api_login.

    Operates with ZERO access to business_number_ciphertext, business_number_hmac,
    public.businesses, or public.business_number_hmacs.
    """

    def __init__(
        self,
        database: ScopedRoleDatabase,
        *,
        active_hmac_key_version: str,
        transition_hmac_key_versions: tuple[str, ...] | frozenset[str] = (),
    ):
        _, self._accepted_hmac_key_versions = normalize_hmac_key_policy(
            active_hmac_key_version,
            transition_hmac_key_versions,
            required=True,
        )
        self.database = database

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

        async with self.database.transaction(actor, write=True) as conn:
            # 0. Serialize concurrent requests sharing the same (actor, idempotency_key) so identical
            #    concurrent retries replay cleanly (200) and differing inputs consistently yield 409,
            #    without colliding prematurely on UNIQUE(verification_proof_id).
            await conn.fetchval(
                "SELECT pg_advisory_xact_lock(hashtextextended('app_idem:' || $1 || ':' || $2, 0))",
                str(actor),
                key,
            )

            # 1. Check idempotency FIRST (before proof expiry/consumption) for lost-response recovery.
            existing = await conn.fetchrow(
                f"SELECT {APP_COLUMNS}, request_hash FROM public.owner_applications "
                "WHERE applicant_user_id = $1 AND idempotency_key = $2",
                actor,
                key,
            )
            if existing is not None:
                if existing["request_hash"] != fingerprint:
                    raise OwnerRegistrationError("IDEMPOTENCY_CONFLICT")
                return _row_to_app_view(existing), True

            if not await conn.fetchval(
                "SELECT code FROM public.store_categories WHERE code = $1 AND is_active",
                payload.category_code,
            ):
                raise OwnerRegistrationError("VALIDATION_ERROR", ("category_code",))

            # 2. Plain SELECT (not FOR UPDATE) so consumed rows are still visible via SELECT RLS
            #    and accurately yield VERIFICATION_REF_USED rather than being filtered by UPDATE RLS.
            proof = await conn.fetchrow(
                """
                SELECT id, purpose, masked_business_number, verified_state, expires_at, consumed_at,
                       hmac_key_version, secondary_hmac_key_version
                FROM public.business_verification_proofs
                WHERE ref_hash = $1 AND user_id = $2
                """,
                ref_hash,
                actor,
            )
            if proof is None or proof["purpose"] != "owner_registration" or proof["verified_state"] != "active":
                raise OwnerRegistrationError("VERIFICATION_REF_INVALID")
            if proof["consumed_at"] is not None:
                raise OwnerRegistrationError("VERIFICATION_REF_USED")
            now = await conn.fetchval("SELECT CURRENT_TIMESTAMP")
            if proof["expires_at"] <= now:
                raise OwnerRegistrationError("VERIFICATION_REF_EXPIRED")
            if self._accepted_hmac_key_versions.isdisjoint(
                (proof["hmac_key_version"], proof["secondary_hmac_key_version"])
            ):
                raise OwnerRegistrationError("VERIFICATION_REF_INVALID")

            # 3. Atomically insert application (inside SAVEPOINT), consume proof, and record initial event.
            app_id = uuid4()
            inserted = None
            try:
                async with conn.transaction():
                    inserted = await conn.fetchrow(
                        f"""
                        INSERT INTO public.owner_applications (
                            id, applicant_user_id, verification_proof_id, idempotency_key, request_hash,
                            application_type, target_store_id, requested_store_name, requested_category_code,
                            requested_operating_area, requested_description, masked_business_number
                        )
                        VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)
                        ON CONFLICT (applicant_user_id, idempotency_key) DO NOTHING
                        RETURNING {APP_COLUMNS}
                        """,
                        app_id,
                        actor,
                        proof["id"],
                        key,
                        fingerprint,
                        payload.application_type,
                        target_store_id,
                        payload.store_name,
                        payload.category_code,
                        payload.operating_area,
                        payload.description,
                        proof["masked_business_number"],
                    )
            except asyncpg.UniqueViolationError:
                # Re-check (actor, idempotency_key) first in case an identical concurrent key won via another path.
                replay = await conn.fetchrow(
                    f"SELECT {APP_COLUMNS}, request_hash FROM public.owner_applications "
                    "WHERE applicant_user_id = $1 AND idempotency_key = $2",
                    actor,
                    key,
                )
                if replay is not None:
                    if replay["request_hash"] != fingerprint:
                        raise OwnerRegistrationError("IDEMPOTENCY_CONFLICT") from None
                    return _row_to_app_view(replay), True
                raise OwnerRegistrationError("VERIFICATION_REF_USED") from None
            except asyncpg.ForeignKeyViolationError:
                raise OwnerRegistrationError("VALIDATION_ERROR", ("target_store_id",)) from None

            if inserted is None:
                replay = await conn.fetchrow(
                    f"SELECT {APP_COLUMNS}, request_hash FROM public.owner_applications "
                    "WHERE applicant_user_id = $1 AND idempotency_key = $2",
                    actor,
                    key,
                )
                if replay is None:
                    raise OwnerRegistrationError("SERVICE_UNAVAILABLE")
                if replay["request_hash"] != fingerprint:
                    raise OwnerRegistrationError("IDEMPOTENCY_CONFLICT")
                return _row_to_app_view(replay), True

            consumed = await conn.fetchval(
                """
                UPDATE public.business_verification_proofs
                SET consumed_at = CURRENT_TIMESTAMP, consumed_by_application_id = $1
                WHERE id = $2 AND user_id = $3 AND consumed_at IS NULL
                RETURNING id
                """,
                app_id,
                proof["id"],
                actor,
            )
            if consumed is None:
                # Rolls back the entire transaction including the inserted owner_applications row.
                raise OwnerRegistrationError("VERIFICATION_REF_USED")

            await conn.execute(
                """
                INSERT INTO public.owner_application_events (
                    application_id, version, previous_status, status,
                    actor_type, actor_id, action, safe_reason_code, request_id
                )
                VALUES ($1, 0, NULL, 'submitted', 'applicant', $2, 'submitted', NULL, $3)
                """,
                app_id,
                actor,
                request_id,
            )
            return _row_to_app_view(inserted), False

    async def list_applications(
        self,
        actor: UUID,
        *,
        limit: int = 20,
        after: UUID | None = None,
    ) -> tuple[list[OwnerApplicationView], str | None]:
        if type(limit) is not int or not 1 <= limit <= 100:
            raise OwnerRegistrationError("INVALID_QUERY", ("limit",))
        async with self.database.transaction(actor) as conn:
            if after is None:
                rows = await conn.fetch(
                    f"SELECT {APP_COLUMNS} FROM public.owner_applications "
                    "ORDER BY created_at DESC, id DESC LIMIT $1",
                    limit + 1,
                )
            else:
                cursor_ts = await conn.fetchval(
                    "SELECT created_at FROM public.owner_applications WHERE id = $1",
                    after,
                )
                if cursor_ts is None:
                    return [], None
                rows = await conn.fetch(
                    f"SELECT {APP_COLUMNS} FROM public.owner_applications "
                    "WHERE (created_at, id) < ($1, $2) "
                    "ORDER BY created_at DESC, id DESC LIMIT $3",
                    cursor_ts,
                    after,
                    limit + 1,
                )
            page = [_row_to_app_view(r) for r in rows[:limit]]
            next_after = page[-1].id if len(rows) > limit else None
            return page, next_after

    async def get_application_detail(
        self,
        actor: UUID,
        application_id: UUID,
    ) -> tuple[OwnerApplicationView, list[OwnerApplicationEventView]]:
        async with self.database.transaction(actor, repeatable_read=True) as conn:
            row = await conn.fetchrow(
                f"SELECT {APP_COLUMNS} FROM public.owner_applications WHERE id = $1",
                application_id,
            )
            if row is None:
                raise OwnerRegistrationError("APPLICATION_NOT_FOUND")
            events = await conn.fetch(
                "SELECT version, previous_status, status, actor_type, action, safe_reason_code, happened_at "
                "FROM public.owner_application_events WHERE application_id = $1 ORDER BY version ASC",
                application_id,
            )
            return _row_to_app_view(row), [_row_to_event_view(ev) for ev in events]


class SQLOwnerReviewRepository:
    """Atomic review/approval/rejection/revocation repository using quokka_owner_reviewer_login."""

    def __init__(
        self,
        database: ScopedRoleDatabase,
        *,
        active_hmac_key_version: str,
        transition_hmac_key_versions: tuple[str, ...] | frozenset[str] = (),
    ):
        active_ver, allowed_vers = normalize_hmac_key_policy(
            active_hmac_key_version,
            transition_hmac_key_versions,
            required=True,
        )
        assert active_ver is not None
        self.database = database
        self.active_hmac_key_version: str = active_ver
        self.transition_hmac_key_versions: frozenset[str] = allowed_vers - {active_ver}

    @staticmethod
    async def _membership_state(conn, store_id: UUID | None, user_id: UUID) -> tuple[bool, bool]:
        if store_id is None:
            return False, False
        row = await conn.fetchrow(
            "SELECT revoked_at FROM public.store_memberships WHERE store_id = $1 AND user_id = $2",
            store_id,
            user_id,
        )
        if row is None:
            return False, False
        return row["revoked_at"] is None, row["revoked_at"] is not None

    async def approve_application(
        self,
        reviewer_id: UUID,
        application_id: UUID,
        decision: OwnerReviewDecisionInput,
    ) -> OwnerReviewDecisionResult:
        if not decision.owner_identity_verified:
            raise OwnerRegistrationError("VALIDATION_ERROR")

        async with self.database.transaction(reviewer_id, write=True) as conn:
            app = await conn.fetchrow(
                f"SELECT {APP_COLUMNS}, applicant_user_id, verification_proof_id, target_store_id, "
                "business_id, duplicate_business_detected, reviewed_by, review_idempotency_key "
                "FROM public.owner_applications WHERE id = $1 FOR UPDATE",
                application_id,
            )
            if app is None:
                raise OwnerRegistrationError("APPLICATION_NOT_FOUND")
            if app["applicant_user_id"] == reviewer_id:
                raise OwnerRegistrationError("REVIEWER_FORBIDDEN")

            if (
                app["review_idempotency_key"] == decision.decision_idempotency_key
                and app["reviewed_by"] == reviewer_id
                and app["status"] == "approved"
            ):
                is_active, is_revoked = await self._membership_state(
                    conn, app["approved_store_id"], app["applicant_user_id"]
                )
                return OwnerReviewDecisionResult(
                    application=_row_to_app_view(app),
                    business_id=str(app["business_id"]) if app["business_id"] else None,
                    store_id=str(app["approved_store_id"]) if app["approved_store_id"] else None,
                    membership_granted=is_active,
                    membership_active=is_active,
                    membership_revoked=is_revoked,
                    replayed=True,
                    duplicate_business_detected=bool(app["duplicate_business_detected"]),
                )

            if app["status"] not in {"submitted", "under_review"}:
                raise OwnerRegistrationError("INVALID_STATE_TRANSITION")

            proof = await conn.fetchrow(
                """
                SELECT business_number_ciphertext, enc_key_version,
                       business_number_hmac, hmac_key_version,
                       secondary_business_number_hmac, secondary_hmac_key_version,
                       masked_business_number, verified_state, verified_at
                FROM public.business_verification_proofs WHERE id = $1
                """,
                app["verification_proof_id"],
            )
            if proof is None:
                raise OwnerRegistrationError("SERVICE_UNAVAILABLE")

            # Validate active/transition HMAC key policy fail-closed on every approval
            # and filter out retired key versions so they are NEVER re-persisted.
            try:
                active_ver, allowed_vers = normalize_hmac_key_policy(
                    self.active_hmac_key_version,
                    self.transition_hmac_key_versions,
                    required=True,
                )
            except ValueError:
                raise OwnerRegistrationError("SERVICE_UNAVAILABLE") from None

            raw_digests = [(proof["hmac_key_version"], proof["business_number_hmac"])]
            if proof["secondary_hmac_key_version"] is not None:
                raw_digests.append((proof["secondary_hmac_key_version"], proof["secondary_business_number_hmac"]))
            digests = [(ver, dig) for ver, dig in raw_digests if ver in allowed_vers]
            if not digests or (
                not self.transition_hmac_key_versions
                and all(ver != active_ver for ver, _ in digests)
            ):
                # Fail closed: unbackfilled retired-version proof MUST NOT create a duplicate business.
                raise OwnerRegistrationError("HMAC_KEY_VERSION_STALE")
            digests.sort(key=lambda item: item[0])

            for key_ver, digest in digests:
                await conn.fetchval(
                    "SELECT pg_advisory_xact_lock(hashtextextended($1 || ':' || encode($2, 'hex'), 0))",
                    key_ver,
                    digest,
                )

            matched_ids: set[UUID] = set()
            for key_ver, digest in digests:
                found = await conn.fetchval(
                    "SELECT business_id FROM public.business_number_hmacs "
                    "WHERE hmac_key_version = $1 AND hmac_digest = $2",
                    key_ver,
                    digest,
                )
                if found is not None:
                    matched_ids.add(found)

            if len(matched_ids) > 1:
                raise OwnerRegistrationError("BUSINESS_DUPLICATE_CONFLICT")

            duplicate_detected = len(matched_ids) == 1
            if duplicate_detected:
                business_id = next(iter(matched_ids))
                await conn.execute(
                    """
                    UPDATE public.businesses
                    SET verified_state = $1,
                        verified_at = GREATEST(verified_at, $2),
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = $3
                    """,
                    proof["verified_state"],
                    proof["verified_at"],
                    business_id,
                )
            else:
                # SAVEPOINT ensures zero orphan public.businesses rows even if an external writer races
                # without acquiring the advisory lock and triggers PRIMARY KEY (hmac_key_version, hmac_digest).
                candidate_biz_id = uuid4()
                try:
                    async with conn.transaction():
                        await conn.execute(
                            """
                            INSERT INTO public.businesses (
                                id, business_number_ciphertext, enc_key_version,
                                masked_business_number, verified_state, verified_at
                            )
                            VALUES ($1,$2,$3,$4,$5,$6)
                            """,
                            candidate_biz_id,
                            proof["business_number_ciphertext"],
                            proof["enc_key_version"],
                            proof["masked_business_number"],
                            proof["verified_state"],
                            proof["verified_at"],
                        )
                        for key_ver, digest in digests:
                            await conn.execute(
                                "INSERT INTO public.business_number_hmacs (hmac_key_version, hmac_digest, business_id) "
                                "VALUES ($1, $2, $3)",
                                key_ver,
                                digest,
                                candidate_biz_id,
                            )
                    business_id = candidate_biz_id
                except asyncpg.UniqueViolationError:
                    # Savepoint rolled back candidate_biz_id cleanly; resolve winning business_id.
                    winner = None
                    for key_ver, digest in digests:
                        winner = await conn.fetchval(
                            "SELECT business_id FROM public.business_number_hmacs "
                            "WHERE hmac_key_version = $1 AND hmac_digest = $2",
                            key_ver,
                            digest,
                        )
                        if winner is not None:
                            break
                    if winner is None:
                        raise OwnerRegistrationError("BUSINESS_DUPLICATE_CONFLICT") from None
                    business_id = winner
                    duplicate_detected = True

            # Ensure all HMAC versions (e.g. newly rotated v2) are linked to the single canonical business_id.
            for key_ver, digest in digests:
                existing_owner = await conn.fetchval(
                    "SELECT business_id FROM public.business_number_hmacs "
                    "WHERE hmac_key_version = $1 AND hmac_digest = $2",
                    key_ver,
                    digest,
                )
                if existing_owner is not None and existing_owner != business_id:
                    raise OwnerRegistrationError("BUSINESS_DUPLICATE_CONFLICT")
                if existing_owner is None:
                    await conn.execute(
                        "INSERT INTO public.business_number_hmacs (hmac_key_version, hmac_digest, business_id) "
                        "VALUES ($1, $2, $3) ON CONFLICT (hmac_key_version, hmac_digest) DO NOTHING",
                        key_ver,
                        digest,
                        business_id,
                    )

            if app["application_type"] == "existing_store_access":
                store_id = app["target_store_id"]
                linked = await conn.fetchval(
                    """
                    SELECT bs.business_id
                    FROM public.business_stores bs
                    JOIN public.stores s ON s.id = bs.store_id
                    WHERE bs.store_id = $1 AND bs.unlinked_at IS NULL AND s.deleted_at IS NULL
                    """,
                    store_id,
                )
                if linked != business_id:
                    raise OwnerRegistrationError("STORE_NOT_FOUND")
            else:
                store_id = uuid4()
                await conn.execute(
                    """
                    INSERT INTO public.stores (id, name, description, category_code, is_public, is_public_eligible)
                    VALUES ($1, $2, $3, $4, false, false)
                    """,
                    store_id,
                    app["requested_store_name"],
                    app["requested_description"],
                    app["requested_category_code"],
                )
                await conn.execute(
                    "INSERT INTO public.business_stores (business_id, store_id) VALUES ($1, $2)",
                    business_id,
                    store_id,
                )

            # Update application to 'approved' BEFORE inserting memberships so PostgreSQL RLS on
            # business_memberships and store_memberships verifies the approved application row!
            next_version = app["version"] + 1
            updated = await conn.fetchrow(
                f"""
                UPDATE public.owner_applications
                SET status = 'approved',
                    version = $1,
                    business_id = $2,
                    duplicate_business_detected = $3,
                    safe_reason_code = $4,
                    approved_store_id = $5,
                    reviewed_by = $6,
                    reviewed_at = CURRENT_TIMESTAMP,
                    review_idempotency_key = $7
                WHERE id = $8 AND version = $9
                RETURNING {APP_COLUMNS}
                """,
                next_version,
                business_id,
                duplicate_detected,
                decision.safe_reason_code,
                store_id,
                reviewer_id,
                decision.decision_idempotency_key,
                application_id,
                app["version"],
            )
            if updated is None:
                raise OwnerRegistrationError("INVALID_STATE_TRANSITION")

            # Insert memberships with DO NOTHING (never resurrect previously revoked memberships!).
            biz_role = "manager" if app["application_type"] == "existing_store_access" else "owner"
            await conn.execute(
                """
                INSERT INTO public.business_memberships (business_id, user_id, role)
                VALUES ($1, $2, $3)
                ON CONFLICT (business_id, user_id) DO NOTHING
                """,
                business_id,
                app["applicant_user_id"],
                biz_role,
            )
            await conn.execute(
                """
                INSERT INTO public.store_memberships (store_id, user_id)
                VALUES ($1, $2)
                ON CONFLICT (store_id, user_id) DO NOTHING
                """,
                store_id,
                app["applicant_user_id"],
            )

            await conn.execute(
                """
                INSERT INTO public.owner_application_events (
                    application_id, version, previous_status, status,
                    actor_type, actor_id, action, safe_reason_code, request_id
                )
                VALUES ($1, $2, $3, 'approved', 'reviewer', $4, 'approved', $5, $6)
                """,
                application_id,
                next_version,
                app["status"],
                reviewer_id,
                decision.safe_reason_code,
                decision.request_id,
            )

            is_active, is_revoked = await self._membership_state(conn, store_id, app["applicant_user_id"])
            return OwnerReviewDecisionResult(
                application=_row_to_app_view(updated),
                business_id=str(business_id),
                store_id=str(store_id),
                membership_granted=is_active,
                membership_active=is_active,
                membership_revoked=is_revoked,
                replayed=False,
                duplicate_business_detected=duplicate_detected,
            )

    async def reject_application(
        self,
        reviewer_id: UUID,
        application_id: UUID,
        decision: OwnerReviewDecisionInput,
    ) -> OwnerReviewDecisionResult:
        async with self.database.transaction(reviewer_id, write=True) as conn:
            app = await conn.fetchrow(
                f"SELECT {APP_COLUMNS}, applicant_user_id, business_id, duplicate_business_detected, "
                "reviewed_by, review_idempotency_key "
                "FROM public.owner_applications WHERE id = $1 FOR UPDATE",
                application_id,
            )
            if app is None:
                raise OwnerRegistrationError("APPLICATION_NOT_FOUND")
            if app["applicant_user_id"] == reviewer_id:
                raise OwnerRegistrationError("REVIEWER_FORBIDDEN")

            if (
                app["review_idempotency_key"] == decision.decision_idempotency_key
                and app["reviewed_by"] == reviewer_id
                and app["status"] == "rejected"
            ):
                return OwnerReviewDecisionResult(
                    application=_row_to_app_view(app),
                    business_id=str(app["business_id"]) if app["business_id"] else None,
                    store_id=None,
                    membership_granted=False,
                    replayed=True,
                    duplicate_business_detected=bool(app["duplicate_business_detected"]),
                )

            if app["status"] not in {"submitted", "under_review"}:
                raise OwnerRegistrationError("INVALID_STATE_TRANSITION")

            reason_code = decision.safe_reason_code or "REVIEW_REJECTED"
            next_version = app["version"] + 1
            updated = await conn.fetchrow(
                f"""
                UPDATE public.owner_applications
                SET status = 'rejected',
                    version = $1,
                    safe_reason_code = $2,
                    reviewed_by = $3,
                    reviewed_at = CURRENT_TIMESTAMP,
                    review_idempotency_key = $4
                WHERE id = $5 AND version = $6
                RETURNING {APP_COLUMNS}
                """,
                next_version,
                reason_code,
                reviewer_id,
                decision.decision_idempotency_key,
                application_id,
                app["version"],
            )
            if updated is None:
                raise OwnerRegistrationError("INVALID_STATE_TRANSITION")

            await conn.execute(
                """
                INSERT INTO public.owner_application_events (
                    application_id, version, previous_status, status,
                    actor_type, actor_id, action, safe_reason_code, request_id
                )
                VALUES ($1, $2, $3, 'rejected', 'reviewer', $4, 'rejected', $5, $6)
                """,
                application_id,
                next_version,
                app["status"],
                reviewer_id,
                reason_code,
                decision.request_id,
            )
            return OwnerReviewDecisionResult(
                application=_row_to_app_view(updated),
                business_id=str(app["business_id"]) if app["business_id"] else None,
                store_id=None,
                membership_granted=False,
                replayed=False,
                duplicate_business_detected=bool(app["duplicate_business_detected"]),
            )

    async def revoke_store_membership(
        self,
        reviewer_id: UUID,
        store_id: UUID,
        target_user_id: UUID,
        *,
        safe_reason_code: str = "ACCESS_REVOKED",
        request_id: str | None = None,
    ) -> bool:
        async with self.database.transaction(reviewer_id, write=True) as conn:
            revoked_at = await conn.fetchval(
                """
                UPDATE public.store_memberships
                SET revoked_at = CURRENT_TIMESTAMP
                WHERE store_id = $1 AND user_id = $2 AND revoked_at IS NULL
                RETURNING revoked_at
                """,
                store_id,
                target_user_id,
            )
            if revoked_at is None:
                return False
            await conn.execute(
                """
                INSERT INTO public.owner_store_membership_revocations (
                    store_id, user_id, reviewer_id, revoked_at, safe_reason_code, request_id
                )
                VALUES ($1, $2, $3, $4, $5, $6)
                """,
                store_id,
                target_user_id,
                reviewer_id,
                revoked_at,
                safe_reason_code,
                request_id,
            )
            app_rows = await conn.fetch(
                "SELECT id, status FROM public.owner_applications "
                "WHERE approved_store_id = $1 AND applicant_user_id = $2",
                store_id,
                target_user_id,
            )
            for app_row in app_rows:
                next_ver = await conn.fetchval(
                    "SELECT COALESCE(MAX(version), -1) + 1 FROM public.owner_application_events WHERE application_id = $1",
                    app_row["id"],
                )
                await conn.execute(
                    """
                    INSERT INTO public.owner_application_events (
                        application_id, version, previous_status, status,
                        actor_type, actor_id, action, safe_reason_code, request_id
                    )
                    VALUES ($1, $2, $3, $3, 'reviewer', $4, 'membership_revoked', $5, $6)
                    """,
                    app_row["id"],
                    next_ver,
                    app_row["status"],
                    reviewer_id,
                    safe_reason_code,
                    request_id,
                )
            return True
