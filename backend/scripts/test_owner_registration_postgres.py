"""Isolated localhost TLS PostgreSQL verification for 202612150002_owner_registration_deduplication_candidate.sql.

Reuses backend/scripts/test_public_read_postgres.py portable localhost cluster launcher and
runs AFTER 202612020001, 202612070001, and 202612080001 checks.
Never loads .env, contacts Supabase/NTS, or modifies shared/production databases.
"""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import ssl
import sys
from uuid import UUID, uuid4

import asyncpg
import httpx
import test_owner_ad_jobs_postgres as owner_ad_checks
import test_public_read_postgres as launcher

sys.path.insert(0, str(launcher.ROOT / "backend"))
sys.path.insert(0, str(launcher.ROOT / "backend/tests"))

from test_auth import SETTINGS, jwk, token
from app.main import create_app
from app.schemas.owner_registration import OwnerApplicationCreate, OwnerReviewDecisionInput
from app.security.business_crypto import (
    BusinessCryptoBundle,
    BusinessNumberCipher,
    BusinessNumberHmac,
    hash_verification_ref,
)
from app.security.jwt import JwtVerifier
from app.services.ad_jobs import OwnerRuntime
from app.services.owner_registration import (
    OwnerRegistrationError,
    OwnerRegistrationRuntime,
    VerificationProofIssuer,
)
from app.services.owner_registration_sql import (
    SQLOwnerRegistrationRepository,
    SQLOwnerReviewRepository,
    SQLVerificationProofStore,
    ScopedRoleDatabase,
)

USER_A = owner_ad_checks.A
USER_B = owner_ad_checks.B
REVIEWER = UUID("99999999-9999-4999-8999-999999999991")
SYNTHETIC_BN = "0123456789"
SYNTHETIC_BN_2 = "9876543210"
ENC_V1 = bytes(range(10, 42))
ENC_V2 = bytes(range(42, 74))
HMAC_V1 = bytes(range(80, 112))
HMAC_V2 = bytes(range(112, 144))


async def denied_rw(connection, sql: str, *args, error_type=asyncpg.PostgresError):
    try:
        async with connection.transaction():
            await connection.execute("SET TRANSACTION READ WRITE")
            await connection.execute(sql, *args)
    except error_type:
        return
    raise AssertionError("Forbidden write operation succeeded")


async def approve_during_detail_read(database, actor, application_id, approve):
    item_read = asyncio.Event()
    approval_committed = asyncio.Event()

    class PausedConnection:
        def __init__(self, connection):
            self.connection = connection

        async def fetchrow(self, sql, *args):
            row = await self.connection.fetchrow(sql, *args)
            item_read.set()
            await approval_committed.wait()
            return row

        async def fetch(self, sql, *args):
            return await self.connection.fetch(sql, *args)

    class PausedDatabase:
        @asynccontextmanager
        async def transaction(self, user, **kwargs):
            async with database.transaction(user, **kwargs) as connection:
                yield PausedConnection(connection)

    repo = SQLOwnerRegistrationRepository(PausedDatabase(), active_hmac_key_version="hmac-v2")
    async with asyncio.TaskGroup() as tasks:
        detail = tasks.create_task(repo.get_application_detail(actor, application_id))
        await asyncio.wait_for(item_read.wait(), timeout=3)
        try:
            approved = await approve()
        finally:
            approval_committed.set()
    item, events = detail.result()
    assert item.status == "submitted" and item.version == 0
    assert [(event.version, event.action) for event in events] == [(0, "submitted")]
    current, events = await repo.get_application_detail(actor, application_id)
    assert current.status == "approved" and current.version == 1 and events[-1].action == "approved"
    return approved


async def run(port: int, password: str, certificate):
    # 0. Run full baseline migrations (202612020001, 202612070001, 202612080001) & existing checks first.
    await owner_ad_checks.run(port, password, certificate)
    context = ssl.create_default_context(cafile=str(certificate))
    options = dict(host="127.0.0.1", port=port, database="postgres", password=password, ssl=context)
    admin = await asyncpg.connect(user="postgres", **options)
    pools = []
    try:
        await admin.execute("INSERT INTO auth.users(id) VALUES($1) ON CONFLICT DO NOTHING", REVIEWER)
        migration = (
            launcher.ROOT / "supabase/migrations/202612150002_owner_registration_deduplication_candidate.sql"
        ).read_text(encoding="utf-8")

        # 1. Verify full migration rollback on injected failure (zero partial tables or roles).
        try:
            await admin.execute(migration.replace("COMMIT;", "SELECT 1/0; COMMIT;"))
        except asyncpg.DivisionByZeroError:
            await admin.execute("ROLLBACK")
        else:
            raise AssertionError("Migration failure injection did not fail.")
        assert await admin.fetchval("SELECT to_regclass('public.businesses')") is None
        assert not await admin.fetchval("SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='quokka_owner_reviewer_login')")
        print("PASS: migration 202612150002 failure-injection rollback clean", flush=True)

        # 2. Apply candidate migration cleanly in isolated cluster & configure passwords.
        await admin.execute(migration)
        for role in (
            "quokka_verification_api_login",
            "quokka_owner_registration_api_login",
            "quokka_owner_reviewer_login",
        ):
            await admin.execute(f"ALTER ROLE {role} PASSWORD '{password}'")
            pools.append(await asyncpg.create_pool(user=role, min_size=1, max_size=4, **options))
        verif_pool, reg_pool, rev_pool = pools

        owner_pool = await asyncpg.create_pool(user="quokka_owner_api_login", min_size=1, max_size=2, **options)
        pools.append(owner_pool)

        # 3. Verify strict FORCE RLS, role isolation & column privilege boundaries.
        async with reg_pool.acquire() as conn:
            async with conn.transaction(readonly=True):
                await owner_ad_checks.denied(conn, "SELECT business_number_ciphertext FROM public.business_verification_proofs")
                await owner_ad_checks.denied(conn, "SELECT business_number_hmac FROM public.business_verification_proofs")
                await owner_ad_checks.denied(conn, "SELECT id FROM public.businesses")
                await owner_ad_checks.denied(conn, "SELECT business_id FROM public.business_number_hmacs")
                await owner_ad_checks.denied(conn, "SELECT store_id FROM public.store_memberships")
            await denied_rw(conn, "DELETE FROM public.owner_applications", error_type=asyncpg.InsufficientPrivilegeError)
        async with verif_pool.acquire() as conn:
            async with conn.transaction(readonly=True):
                await owner_ad_checks.denied(conn, "SELECT id FROM public.businesses")
                await owner_ad_checks.denied(conn, "SELECT id FROM public.owner_applications")
        async with owner_pool.acquire() as conn:
            async with conn.transaction(readonly=True):
                for restricted_table in (
                    "public.businesses",
                    "public.business_number_hmacs",
                    "public.business_verification_proofs",
                    "public.owner_applications",
                    "public.owner_application_events",
                    "public.owner_store_membership_revocations",
                ):
                    await owner_ad_checks.denied(conn, f"SELECT count(*) FROM {restricted_table}")
        # Verify public/image reader roles remain completely isolated from new tables.
        for role in ("quokka_public_reader", "quokka_public_image_reader"):
            pub_conn = await asyncpg.connect(user=role, **options)
            try:
                async with pub_conn.transaction(readonly=True):
                    await owner_ad_checks.denied(pub_conn, "SELECT id FROM public.businesses")
                    await owner_ad_checks.denied(pub_conn, "SELECT id FROM public.owner_applications")
            finally:
                await pub_conn.close()
        print("PASS: FORCE RLS, NOBYPASSRLS, and column-level least privilege verified across all roles", flush=True)

        # 4. Issue proof (v1) + concurrent verification_ref consumption + idempotent replay + cross-user isolation.
        verif_store = SQLVerificationProofStore(ScopedRoleDatabase(verif_pool, "quokka_verification_api_login"))
        reg_db = ScopedRoleDatabase(reg_pool, "quokka_owner_registration_api_login")
        reg_repo = SQLOwnerRegistrationRepository(
            reg_db, active_hmac_key_version="hmac-v2", transition_hmac_key_versions=("hmac-v1",)
        )
        # Final check 2: SQLOwnerReviewRepository MUST fail closed on missing or malformed active_hmac_key_version.
        rev_db = ScopedRoleDatabase(rev_pool, "quokka_owner_reviewer_login")
        for bad_ver in (None, "", "   ", "hmac v2", "v" * 33):
            try:
                SQLOwnerReviewRepository(rev_db, active_hmac_key_version=bad_ver)  # type: ignore[arg-type]
                raise AssertionError(f"Invalid active_hmac_key_version was accepted: {bad_ver!r}")
            except ValueError:
                pass
        rev_repo = SQLOwnerReviewRepository(
            rev_db,
            active_hmac_key_version="hmac-v2",
            transition_hmac_key_versions=("hmac-v1",),
        )

        crypto_v1 = BusinessCryptoBundle(
            BusinessNumberCipher("enc-v1", {"enc-v1": ENC_V1}),
            BusinessNumberHmac("hmac-v1", {"hmac-v1": HMAC_V1}),
        )
        issuer_v1 = VerificationProofIssuer(crypto_v1, verif_store, ttl_seconds=900)
        ref1, _ = await issuer_v1.issue(USER_A, SYNTHETIC_BN, "active")

        app1_in = OwnerApplicationCreate(
            verification_ref=ref1,
            application_type="new_business_store",
            store_name="격리 DB 1호점",
            category_code="fixture-food",
            operating_area="서울광장",
            description="격리 DB 테스트",
        )
        # Concurrent submission race with the same verification_ref and different idempotency keys -> exactly 1 wins!
        race_results = await asyncio.gather(
            *(reg_repo.submit_application(USER_A, f"pg-ref-race-{i:05d}", app1_in) for i in range(4)),
            return_exceptions=True,
        )
        winners = [r for r in race_results if not isinstance(r, Exception)]
        errors = [r for r in race_results if isinstance(r, OwnerRegistrationError)]
        assert len(winners) == 1, f"Expected 1 race winner, got {race_results}"
        assert len(errors) == 3 and all(e.code == "VERIFICATION_REF_USED" for e in errors)
        app1, replayed = winners[0]
        assert not replayed and app1.status == "submitted"
        # Identify winning key and confirm idempotent replay succeeds even after proof consumption.
        winning_key = await admin.fetchval("SELECT idempotency_key FROM public.owner_applications WHERE id=$1", UUID(app1.id))
        app1_again, replayed2 = await reg_repo.submit_application(USER_A, winning_key, app1_in)
        assert replayed2 and app1_again.id == app1.id
        # Different input with same idempotency key -> IDEMPOTENCY_CONFLICT.
        try:
            await reg_repo.submit_application(
                USER_A, winning_key, app1_in.model_copy(update={"store_name": "변조된 이름"})
            )
            raise AssertionError("Idempotency conflict was not rejected")
        except OwnerRegistrationError as err:
            assert err.code == "IDEMPOTENCY_CONFLICT"
        # User B sees 0 applications and gets APPLICATION_NOT_FOUND under FORCE RLS.
        items_b, _ = await reg_repo.list_applications(USER_B)
        assert items_b == []
        try:
            await reg_repo.get_application_detail(USER_B, UUID(app1.id))
            raise AssertionError("Cross-user application read succeeded")
        except OwnerRegistrationError as err:
            assert err.code == "APPLICATION_NOT_FOUND"
        print("PASS: concurrent one-time ref consumption, idempotent replay/conflict, and applicant RLS isolation", flush=True)

        # 4B. P1: Concurrent IDENTICAL idempotent submissions (same actor, key, payload, ref) -> 1 new + 4 replayed!
        ref_idem, _ = await issuer_v1.issue(USER_A, SYNTHETIC_BN, "active")
        idem_payload = OwnerApplicationCreate(
            verification_ref=ref_idem,
            application_type="additional_store",
            store_name="동시멱등 전용 트럭",
            category_code="fixture-food",
            operating_area="서울광장",
            description="동시 멱등 테스트",
        )
        same_key_results = await asyncio.gather(
            *(reg_repo.submit_application(USER_A, "pg-same-idem-key-01", idem_payload) for _ in range(5))
        )
        assert sum(1 for _, rep in same_key_results if not rep) == 1
        assert sum(1 for _, rep in same_key_results if rep) == 4
        assert len({item.id for item, _ in same_key_results}) == 1
        idem_app = same_key_results[0][0]
        # Concurrent conflicting payloads with the SAME idempotency key consistently yield IDEMPOTENCY_CONFLICT!
        conflict_results = await asyncio.gather(
            *(
                reg_repo.submit_application(
                    USER_A,
                    "pg-same-idem-key-01",
                    idem_payload.model_copy(update={"store_name": f"충돌 입력 {i}"}),
                )
                for i in range(3)
            ),
            return_exceptions=True,
        )
        assert all(isinstance(err, OwnerRegistrationError) and err.code == "IDEMPOTENCY_CONFLICT" for err in conflict_results)
        print("PASS: concurrent identical idempotent submissions (1 new + 4 replayed) and consistent conflict rejection", flush=True)

        # 5. Zero store-UUID existence oracle: nonexistent target_store_id vs existing foreign store both accept cleanly on submit.
        ref_oracle_1, _ = await issuer_v1.issue(USER_B, SYNTHETIC_BN_2, "active")
        ref_oracle_2, _ = await issuer_v1.issue(USER_B, SYNTHETIC_BN_2, "active")
        oracle_nonexistent, _ = await reg_repo.submit_application(
            USER_B,
            "pg-oracle-missing-1",
            OwnerApplicationCreate(
                verification_ref=ref_oracle_1,
                application_type="existing_store_access",
                target_store_id=str(uuid4()),
                store_name="미존재 대상",
                category_code="fixture-food",
                operating_area="서울",
            ),
        )
        oracle_existing_foreign, _ = await reg_repo.submit_application(
            USER_B,
            "pg-oracle-foreign-1",
            OwnerApplicationCreate(
                verification_ref=ref_oracle_2,
                application_type="existing_store_access",
                target_store_id=str(owner_ad_checks.STORE),
                store_name="타인 매장 대상",
                category_code="fixture-food",
                operating_area="서울",
            ),
        )
        assert oracle_nonexistent.status == oracle_existing_foreign.status == "submitted"
        # Both are rejected at approval time without granting membership or leaving orphan businesses!
        for target_app in (oracle_nonexistent, oracle_existing_foreign):
            try:
                await rev_repo.approve_application(
                    REVIEWER,
                    UUID(target_app.id),
                    OwnerReviewDecisionInput(decision_idempotency_key="pg-oracle-chk-" + target_app.id[:8], owner_identity_verified=True),
                )
                raise AssertionError("Invalid/foreign store takeover approval succeeded")
            except OwnerRegistrationError as err:
                assert err.code == "STORE_NOT_FOUND"
        assert await admin.fetchval("SELECT count(*) FROM public.businesses") == 0, "Failed approval left orphan business!"
        print("PASS: zero target_store_id existence oracle & full transaction rollback on failed approval", flush=True)

        # 6. HMAC key rotation (v2 + previous v1) + concurrent approval -> 1 canonical business (0 orphans!), 2 private stores!
        crypto_v2 = BusinessCryptoBundle(
            BusinessNumberCipher("enc-v2", {"enc-v1": ENC_V1, "enc-v2": ENC_V2}),
            BusinessNumberHmac("hmac-v2", {"hmac-v1": HMAC_V1, "hmac-v2": HMAC_V2}, previous_version="hmac-v1"),
        )
        issuer_v2 = VerificationProofIssuer(crypto_v2, verif_store, ttl_seconds=900)
        ref2, _ = await issuer_v2.issue(USER_A, SYNTHETIC_BN, "active")
        app2, _ = await reg_repo.submit_application(
            USER_A,
            "pg-owner-app-0002",
            OwnerApplicationCreate(
                verification_ref=ref2,
                application_type="additional_store",
                store_name="격리 DB 2호점",
                category_code="fixture-food",
                operating_area="성수동",
                description="다중 매장 테스트",
            ),
        )

        r1, r2 = await asyncio.gather(
            rev_repo.approve_application(
                REVIEWER,
                UUID(app1.id),
                OwnerReviewDecisionInput(decision_idempotency_key="pg-approve-000001", owner_identity_verified=True),
            ),
            rev_repo.approve_application(
                REVIEWER,
                UUID(app2.id),
                OwnerReviewDecisionInput(decision_idempotency_key="pg-approve-000002", owner_identity_verified=True),
            ),
        )
        assert r1.business_id == r2.business_id
        assert r1.store_id != r2.store_id
        assert await admin.fetchval("SELECT count(*) FROM public.businesses") == 1, "Orphan business created under concurrent rotation!"
        assert await admin.fetchval("SELECT count(*) FROM public.business_stores WHERE business_id=$1", UUID(r1.business_id)) == 2
        # Verify backfill completion gate query returns 0 missing hmac-v2 records!
        missing_v2 = await admin.fetchval(
            """
            SELECT count(*) FROM public.businesses b
            WHERE NOT EXISTS (
                SELECT 1 FROM public.business_number_hmacs h
                WHERE h.business_id = b.id AND h.hmac_key_version = 'hmac-v2'
            )
            """
        )
        assert missing_v2 == 0
        # Verify newly approved stores stay non-public (is_public=false, is_public_eligible=false).
        for sid in (UUID(r1.store_id), UUID(r2.store_id)):
            row = await admin.fetchrow("SELECT is_public, is_public_eligible FROM public.stores WHERE id=$1", sid)
            assert not row["is_public"] and not row["is_public_eligible"]
        print("PASS: concurrent approval across HMAC key rotation produced 1 business (0 orphans), 2 private stores, backfill gate=0", flush=True)

        # 6B. P1: Delayed approval of unreviewed v1-only proof AFTER hmac-v1 retirement!
        #     `idem_app` was submitted earlier with v1-only proof (not yet reviewed).
        #     Retire hmac-v1 from business_number_hmacs and enforce active_hmac_key_version='hmac-v2'.
        unused_v1_ref, _ = await issuer_v1.issue(USER_A, SYNTHETIC_BN, "active")
        unused_v1_hash = hash_verification_ref(unused_v1_ref)
        unused_v1_input = app1_in.model_copy(update={"verification_ref": unused_v1_ref})
        await admin.execute("DELETE FROM public.business_number_hmacs WHERE hmac_key_version = 'hmac-v1'")
        reg_repo_v2 = SQLOwnerRegistrationRepository(reg_db, active_hmac_key_version="hmac-v2")
        rev_repo_v2 = SQLOwnerReviewRepository(
            ScopedRoleDatabase(rev_pool, "quokka_owner_reviewer_login"),
            active_hmac_key_version="hmac-v2",
        )
        try:
            await reg_repo_v2.submit_application(USER_A, "pg-late-v1-proof-001", unused_v1_input)
            raise AssertionError("A retired proof should not create an application")
        except OwnerRegistrationError as err:
            assert err.code == "VERIFICATION_REF_INVALID"
        assert await admin.fetchval(
            "SELECT consumed_at IS NULL FROM public.business_verification_proofs WHERE ref_hash = $1",
            unused_v1_hash,
        )
        assert not await admin.fetchval(
            "SELECT EXISTS(SELECT 1 FROM public.owner_applications WHERE applicant_user_id = $1 AND idempotency_key = $2)",
            USER_A,
            "pg-late-v1-proof-001",
        )
        # Check unreviewed-proof backfill gate detects idem_app's unbackfilled v1 proof (> 0).
        unbackfilled_before = await admin.fetchval(
            """
            SELECT count(*) FROM public.owner_applications a
            JOIN public.business_verification_proofs p ON p.id = a.verification_proof_id
            WHERE a.id = $1
              AND p.hmac_key_version <> 'hmac-v2'
              AND COALESCE(p.secondary_hmac_key_version, '') <> 'hmac-v2'
            """,
            UUID(idem_app.id),
        )
        assert unbackfilled_before == 1
        # Unbackfilled v1-only proof MUST FAIL CLOSED (HMAC_KEY_VERSION_STALE) rather than create a duplicate business!
        try:
            await rev_repo_v2.approve_application(
                REVIEWER,
                UUID(idem_app.id),
                OwnerReviewDecisionInput(decision_idempotency_key="pg-delayed-v1-app1", owner_identity_verified=True),
            )
            raise AssertionError("Unbackfilled stale v1 proof should have failed closed")
        except OwnerRegistrationError as err:
            assert err.code == "HMAC_KEY_VERSION_STALE"
        assert await admin.fetchval("SELECT count(*) FROM public.businesses") == 1

        # Backfill secondary_hmac_key_version='hmac-v2' on the unreviewed consumed proof (permitted by trigger).
        v2_digest = crypto_v2.hmac_lookup.digest_for_version(SYNTHETIC_BN, "hmac-v2").digest
        await admin.execute(
            """
            UPDATE public.business_verification_proofs
            SET secondary_business_number_hmac = $1, secondary_hmac_key_version = 'hmac-v2'
            WHERE ref_hash = $2
            """,
            v2_digest,
            unused_v1_hash,
        )
        recovered_app, replayed = await reg_repo_v2.submit_application(
            USER_A, "pg-late-v1-proof-001", unused_v1_input
        )
        assert recovered_app.status == "submitted" and not replayed
        print("PASS: retired unused proof is rejected before consumption and can be submitted after backfill", flush=True)
        await admin.execute(
            """
            UPDATE public.business_verification_proofs p
            SET secondary_business_number_hmac = $1, secondary_hmac_key_version = 'hmac-v2'
            FROM public.owner_applications a
            WHERE a.verification_proof_id = p.id AND a.id = $2
            """,
            v2_digest,
            UUID(idem_app.id),
        )
        unbackfilled_after = await admin.fetchval(
            """
            SELECT count(*) FROM public.owner_applications a
            JOIN public.business_verification_proofs p ON p.id = a.verification_proof_id
            WHERE a.id = $1
              AND p.hmac_key_version <> 'hmac-v2'
              AND COALESCE(p.secondary_hmac_key_version, '') <> 'hmac-v2'
            """,
            UUID(idem_app.id),
        )
        assert unbackfilled_after == 0
        # Now delayed approval succeeds AFTER hmac-v1 retirement and links to the SINGLE existing business!
        r3 = await approve_during_detail_read(
            reg_db,
            USER_A,
            UUID(idem_app.id),
            lambda: rev_repo_v2.approve_application(
                REVIEWER,
                UUID(idem_app.id),
                OwnerReviewDecisionInput(decision_idempotency_key="pg-delayed-v1-app1", owner_identity_verified=True),
            ),
        )
        print("PASS: approval between detail reads keeps the item and events on the same snapshot", flush=True)
        assert r3.business_id == r1.business_id
        assert r3.store_id not in {r1.store_id, r2.store_id}
        assert await admin.fetchval("SELECT count(*) FROM public.businesses") == 1
        assert await admin.fetchval("SELECT count(*) FROM public.business_stores WHERE business_id=$1", UUID(r1.business_id)) == 3
        # Final check 3: Retired hmac-v1 digest MUST NOT be re-persisted into public.business_number_hmacs!
        retired_v1_rows = await admin.fetchval(
            "SELECT count(*) FROM public.business_number_hmacs WHERE hmac_key_version = 'hmac-v1'"
        )
        assert retired_v1_rows == 0, f"Retired hmac-v1 digest was re-persisted: {retired_v1_rows}"
        # Final check 2 (runtime mutation): mutating active_hmac_key_version to invalid value fails closed (SERVICE_UNAVAILABLE).
        rev_repo_v2.active_hmac_key_version = ""
        try:
            await rev_repo_v2.approve_application(
                REVIEWER,
                UUID(oracle_nonexistent.id),
                OwnerReviewDecisionInput(decision_idempotency_key="pg-bad-active-ver1", owner_identity_verified=True),
            )
            raise AssertionError("Corrupted active_hmac_key_version should have failed closed")
        except OwnerRegistrationError as err:
            assert err.code == "SERVICE_UNAVAILABLE"
        finally:
            rev_repo_v2.active_hmac_key_version = "hmac-v2"
        print("PASS: delayed approval after hmac-v1 retirement fails closed before backfill, deduplicates to 1 business, and persists 0 retired hmac-v1 rows", flush=True)

        # 7. P0: Reviewer direct-SQL bypass prevention (arbitrary grant, self-grant, revocation bypass, missing audit, public store, self-approval)!
        async with rev_pool.acquire() as conn:
            # Set reviewer actor context so RLS policies evaluate quokka_actor_id() = REVIEWER.
            async def denied_as_reviewer(sql: str, *args):
                try:
                    async with conn.transaction():
                        await conn.execute("SET TRANSACTION READ WRITE")
                        await conn.fetchval("SELECT set_config('quokka.user_id', $1, true)", str(REVIEWER))
                        await conn.execute(sql, *args)
                except asyncpg.PostgresError:
                    return
                raise AssertionError(f"Reviewer direct-SQL bypass succeeded: {sql}")

            # (a) Cannot publish public store
            await denied_as_reviewer(
                "INSERT INTO public.stores(id,name,category_code,is_public,is_public_eligible) VALUES($1,'Pub','fixture-food',true,true)",
                uuid4(),
            )
            # (b) Cannot mutate append-only audit events
            await denied_as_reviewer("UPDATE public.owner_application_events SET action='rejected'")
            # (c) Cannot directly self-approve an application (guard_owner_application trigger)
            await denied_as_reviewer(
                "UPDATE public.owner_applications "
                "SET status='approved', version=1, business_id=$1, approved_store_id=$2, "
                "reviewed_by=$3, reviewed_at=CURRENT_TIMESTAMP WHERE id=$4",
                UUID(r1.business_id),
                UUID(r1.store_id),
                USER_B,
                UUID(oracle_nonexistent.id),
            )
            # (d) Cannot commit a decision WITHOUT matching owner_application_events audit row (deferred constraint trigger fails at COMMIT!)
            try:
                async with conn.transaction():
                    await conn.execute("SET TRANSACTION READ WRITE")
                    await conn.fetchval("SELECT set_config('quokka.user_id', $1, true)", str(REVIEWER))
                    await conn.execute(
                        "UPDATE public.owner_applications "
                        "SET status='rejected', version=1, safe_reason_code='NO_AUDIT_TEST', "
                        "reviewed_by=$1, reviewed_at=CURRENT_TIMESTAMP WHERE id=$2",
                        REVIEWER,
                        UUID(oracle_nonexistent.id),
                    )
                raise AssertionError("Decision without audit event committed!")
            except asyncpg.PostgresError as err:
                assert "matching audit event" in str(err), f"Unexpected error: {err}"
            # (e) Cannot grant store_memberships arbitrarily without an approved application for (store_id, user_id)!
            await denied_as_reviewer(
                "INSERT INTO public.store_memberships(store_id, user_id) VALUES($1, $2)",
                UUID(r1.store_id),
                USER_B,
            )
            # (f) Cannot self-grant store_memberships or business_memberships!
            await denied_as_reviewer(
                "INSERT INTO public.store_memberships(store_id, user_id) VALUES($1, $2)",
                UUID(r1.store_id),
                REVIEWER,
            )
            await denied_as_reviewer(
                "INSERT INTO public.business_memberships(business_id, user_id, role) VALUES($1, $2, 'owner')",
                UUID(r1.business_id),
                REVIEWER,
            )
            await denied_as_reviewer(
                "INSERT INTO public.business_memberships(business_id, user_id, role) VALUES($1, $2, 'owner')",
                UUID(r1.business_id),
                USER_B,
            )
            # (g) Final check 1A: Even if direct-SQL reviewer writes BOTH approval + matching audit event,
            #     attaching an application (USER_B, SYNTHETIC_BN_2) to an UNRELATED business/store (B1/S1) MUST be blocked!
            try:
                async with conn.transaction():
                    await conn.execute("SET TRANSACTION READ WRITE")
                    await conn.fetchval("SELECT set_config('quokka.user_id', $1, true)", str(REVIEWER))
                    await conn.execute(
                        "UPDATE public.owner_applications "
                        "SET status='approved', version=1, business_id=$1, approved_store_id=$2, "
                        "reviewed_by=$3, reviewed_at=CURRENT_TIMESTAMP WHERE id=$4",
                        UUID(r1.business_id),
                        UUID(r1.store_id),
                        REVIEWER,
                        UUID(oracle_existing_foreign.id),
                    )
                    await conn.execute(
                        "INSERT INTO public.owner_application_events "
                        "(application_id, version, previous_status, status, actor_type, actor_id, action) "
                        "VALUES ($1, 1, 'submitted', 'approved', 'reviewer', $2, 'approved')",
                        UUID(oracle_existing_foreign.id),
                        REVIEWER,
                    )
                    await conn.execute(
                        "INSERT INTO public.business_memberships(business_id, user_id, role) VALUES($1, $2, 'owner')",
                        UUID(r1.business_id),
                        USER_B,
                    )
                    await conn.execute(
                        "INSERT INTO public.store_memberships(store_id, user_id) VALUES($1, $2)",
                        UUID(r1.store_id),
                        USER_B,
                    )
                raise AssertionError("Direct-SQL reviewer granted membership on unrelated business!")
            except asyncpg.PostgresError as err:
                assert "verification proof HMAC" in str(err), f"Unexpected error: {err}"

            # (h) Final check 1B & 1C: Even with matching business (B1), direct-SQL reviewer CANNOT bind an unrelated store
            #     (not linked to B1 in business_stores) OR deviate from target_store_id on existing_store_access!
            ref_fc1, _ = await issuer_v2.issue(USER_A, SYNTHETIC_BN, "active")
            app_fc1, _ = await reg_repo.submit_application(
                USER_A,
                "pg-fc1-target-check-1",
                OwnerApplicationCreate(
                    verification_ref=ref_fc1,
                    application_type="existing_store_access",
                    target_store_id=r1.store_id,
                    store_name="대상매장 검증",
                    category_code="fixture-food",
                    operating_area="서울광장",
                ),
            )
            unrelated_fixture_store = await admin.fetchval(
                "SELECT id FROM public.stores WHERE id NOT IN ($1, $2, $3) LIMIT 1",
                UUID(r1.store_id),
                UUID(r2.store_id),
                UUID(r3.store_id),
            )
            assert unrelated_fixture_store is not None
            try:
                async with conn.transaction():
                    await conn.execute("SET TRANSACTION READ WRITE")
                    await conn.fetchval("SELECT set_config('quokka.user_id', $1, true)", str(REVIEWER))
                    await conn.execute(
                        "UPDATE public.owner_applications "
                        "SET status='approved', version=1, business_id=$1, approved_store_id=$2, "
                        "reviewed_by=$3, reviewed_at=CURRENT_TIMESTAMP WHERE id=$4",
                        UUID(r1.business_id),
                        unrelated_fixture_store,
                        REVIEWER,
                        UUID(app_fc1.id),
                    )
                    await conn.execute(
                        "INSERT INTO public.owner_application_events "
                        "(application_id, version, previous_status, status, actor_type, actor_id, action) "
                        "VALUES ($1, 1, 'submitted', 'approved', 'reviewer', $2, 'approved')",
                        UUID(app_fc1.id),
                        REVIEWER,
                    )
                raise AssertionError("Direct-SQL reviewer attached unrelated store to approved business!")
            except asyncpg.PostgresError as err:
                assert "actively linked to approved business" in str(err), f"Unexpected error: {err}"

            try:
                async with conn.transaction():
                    await conn.execute("SET TRANSACTION READ WRITE")
                    await conn.fetchval("SELECT set_config('quokka.user_id', $1, true)", str(REVIEWER))
                    await conn.execute(
                        "UPDATE public.owner_applications "
                        "SET status='approved', version=1, business_id=$1, approved_store_id=$2, "
                        "reviewed_by=$3, reviewed_at=CURRENT_TIMESTAMP WHERE id=$4",
                        UUID(r1.business_id),
                        UUID(r2.store_id),
                        REVIEWER,
                        UUID(app_fc1.id),
                    )
                    await conn.execute(
                        "INSERT INTO public.owner_application_events "
                        "(application_id, version, previous_status, status, actor_type, actor_id, action) "
                        "VALUES ($1, 1, 'submitted', 'approved', 'reviewer', $2, 'approved')",
                        UUID(app_fc1.id),
                        REVIEWER,
                    )
                raise AssertionError("Direct-SQL reviewer approved different store than requested target_store_id!")
            except asyncpg.PostgresError as err:
                assert "requested target_store_id" in str(err), f"Unexpected error: {err}"
        # Reject oracle_nonexistent cleanly & confirm rejected -> approved is blocked.
        rej = await rev_repo.reject_application(
            REVIEWER,
            UUID(oracle_nonexistent.id),
            OwnerReviewDecisionInput(decision_idempotency_key="pg-reject-0000001", owner_identity_verified=False, safe_reason_code="STORE_INVALID"),
        )
        assert rej.application.status == "rejected"
        try:
            await rev_repo.approve_application(
                REVIEWER,
                UUID(oracle_nonexistent.id),
                OwnerReviewDecisionInput(decision_idempotency_key="pg-approve-after1", owner_identity_verified=True),
            )
            raise AssertionError("Rejected application transitioned to approved")
        except OwnerRegistrationError as err:
            assert err.code == "INVALID_STATE_TRANSITION"
        print("PASS: P0 reviewer direct-SQL bypasses (unrelated business/store/target_store_id, arbitrary/self membership grant, missing audit event, public store, self-approval) blocked", flush=True)

        # 8. Real signed-JWT HTTP owner API reflects membership grant, IMMEDIATELY blocks after revocation,
        #    revoked membership CANNOT be resurrected via direct SQL UPDATE OR approval idempotent replay!
        jwks_http = httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"keys": [jwk()]})))
        try:
            verifier = JwtVerifier(SETTINGS, jwks_http)
            owner_repo = owner_ad_checks.OwnerRepository(owner_ad_checks.OwnerDatabase(owner_pool))
            app = create_app(
                owner_runtime=OwnerRuntime(verifier, owner_repo),
                owner_registration_runtime=OwnerRegistrationRuntime(verifier, reg_repo),
            )
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://pg-e2e.invalid") as client:
                user_a_jwt = {"authorization": "Bearer " + token(claims={"sub": str(USER_A)})}
                before = await client.get("/owner/stores", headers=user_a_jwt)
                assert before.status_code == 200
                assert r1.store_id in {s["id"] for s in before.json()["items"]}

                # Revoke membership; existing JWT MUST lose access immediately on next request!
                assert await rev_repo.revoke_store_membership(REVIEWER, UUID(r1.store_id), USER_A, request_id="pg-rev-001")
                after = await client.get("/owner/stores", headers=user_a_jwt)
                assert after.status_code == 200
                assert r1.store_id not in {s["id"] for s in after.json()["items"]}

                # Direct SQL attempt by reviewer to resurrect revoked store_memberships MUST update 0 rows!
                async with rev_pool.acquire() as conn:
                    async with conn.transaction():
                        await conn.execute("SET TRANSACTION READ WRITE")
                        await conn.fetchval("SELECT set_config('quokka.user_id', $1, true)", str(REVIEWER))
                        status_tag = await conn.execute(
                            "UPDATE public.store_memberships SET revoked_at = NULL WHERE store_id = $1 AND user_id = $2",
                            UUID(r1.store_id),
                            USER_A,
                        )
                        assert status_tag == "UPDATE 0", f"Revocation bypass updated rows: {status_tag}"

                # P1: Replay approval with original decision_idempotency_key -> MUST NOT resurrect & MUST report inactive/revoked!
                replayed_after_revoke = await rev_repo.approve_application(
                    REVIEWER,
                    UUID(app1.id),
                    OwnerReviewDecisionInput(decision_idempotency_key="pg-approve-000001", owner_identity_verified=True),
                )
                assert replayed_after_revoke.replayed is True
                assert replayed_after_revoke.membership_granted is False
                assert replayed_after_revoke.membership_active is False
                assert replayed_after_revoke.membership_revoked is True

                # Confirm JWT STILL cannot access revoked store after approval replay!
                after_replay = await client.get("/owner/stores", headers=user_a_jwt)
                assert after_replay.status_code == 200
                assert r1.store_id not in {s["id"] for s in after_replay.json()["items"]}

                # Detail endpoint reflects membership_revoked event without leaking raw BN.
                detail = await client.get(f"/owner/applications/{app1.id}", headers=user_a_jwt)
                assert detail.status_code == 200
                assert SYNTHETIC_BN not in detail.text
                assert any(ev["action"] == "membership_revoked" for ev in detail.json()["events"])
        finally:
            await jwks_http.aclose()
        print("PASS: revocation immediately blocks JWT, blocks direct-SQL resurrection, and approval replay reports inactive without resurrection", flush=True)

        # 8B. Legacy memberships have no application event stream. Audit failure must roll back the revocation.
        legacy_store = owner_ad_checks.STORE
        try:
            await rev_repo.revoke_store_membership(REVIEWER, legacy_store, USER_A, safe_reason_code="invalid")
            raise AssertionError("A failed audit insert should roll back the revocation")
        except OwnerRegistrationError as err:
            assert err.code == "SERVICE_UNAVAILABLE"
        assert await admin.fetchval(
            "SELECT revoked_at IS NULL FROM public.store_memberships WHERE store_id = $1 AND user_id = $2",
            legacy_store,
            USER_A,
        )
        assert await rev_repo.revoke_store_membership(REVIEWER, legacy_store, USER_A, request_id="pg-legacy-revoke")
        assert not await rev_repo.revoke_store_membership(REVIEWER, legacy_store, USER_A)
        audit = await admin.fetchrow(
            """
            SELECT a.reviewer_id, a.safe_reason_code, a.request_id, a.revoked_at = m.revoked_at AS matches_revocation
            FROM public.owner_store_membership_revocations a
            JOIN public.store_memberships m USING (store_id, user_id)
            WHERE a.store_id = $1 AND a.user_id = $2
            """,
            legacy_store,
            USER_A,
        )
        assert dict(audit) == dict(
            reviewer_id=REVIEWER,
            safe_reason_code="ACCESS_REVOKED",
            request_id="pg-legacy-revoke",
            matches_revocation=True,
        )
        assert await admin.fetchval(
            "SELECT count(*) FROM public.owner_store_membership_revocations WHERE store_id = $1 AND user_id = $2",
            legacy_store,
            USER_A,
        ) == 1
        async with rev_pool.acquire() as conn:
            async with conn.transaction(readonly=True):
                await owner_ad_checks.denied(conn, "SELECT * FROM public.owner_store_membership_revocations")
        print("PASS: legacy membership revocation is audited once and audit failure rolls back", flush=True)

        # 9. Single-connection pool reuse isolates USER_A and USER_B transaction-local quokka.user_id cleanly!
        single_reg_pool = await asyncpg.create_pool(user="quokka_owner_registration_api_login", min_size=1, max_size=1, **options)
        pools.append(single_reg_pool)
        single_reg_repo = SQLOwnerRegistrationRepository(
            ScopedRoleDatabase(single_reg_pool, "quokka_owner_registration_api_login"),
            active_hmac_key_version="hmac-v2",
        )
        list_a, _ = await single_reg_repo.list_applications(USER_A)
        list_b, _ = await single_reg_repo.list_applications(USER_B)
        assert {a.id for a in list_a} == {app1.id, app2.id, idem_app.id, app_fc1.id, recovered_app.id}
        assert len(list_b) == 2 and all(b.id in {oracle_nonexistent.id, oracle_existing_foreign.id} for b in list_b)
        assert set(a.id for a in list_a).isdisjoint(set(b.id for b in list_b))
        print("PASS: single-connection pool reuse maintains strict transaction-local actor isolation under FORCE RLS", flush=True)
    finally:
        for pool in pools:
            await pool.close()
        await admin.close()


if __name__ == "__main__":
    launcher.run_database_checks = run
    raise SystemExit(launcher.main())
