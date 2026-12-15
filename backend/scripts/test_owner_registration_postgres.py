"""Isolated localhost TLS PostgreSQL verification for 202612150002_owner_registration_deduplication_candidate.sql.

Reuses backend/scripts/test_public_read_postgres.py portable localhost cluster launcher and
runs AFTER 202612020001, 202612070001, and 202612080001 checks.
Never loads .env, contacts Supabase/NTS, or modifies shared/production databases.
"""

import asyncio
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
        reg_repo = SQLOwnerRegistrationRepository(ScopedRoleDatabase(reg_pool, "quokka_owner_registration_api_login"))
        rev_repo = SQLOwnerReviewRepository(ScopedRoleDatabase(rev_pool, "quokka_owner_reviewer_login"))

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

        # 7. Reviewer direct-SQL bypass prevention: cannot publish store, cannot self-approve, cannot mutate audit events!
        async with rev_pool.acquire() as conn:
            await denied_rw(
                conn,
                "INSERT INTO public.stores(id,name,category_code,is_public,is_public_eligible) VALUES($1,'Pub','fixture-food',true,true)",
                uuid4(),
            )
            await denied_rw(
                conn,
                "UPDATE public.owner_application_events SET action='rejected'",
            )
            # Direct SQL self-approval blocked by guard_owner_application trigger!
            await denied_rw(
                conn,
                "UPDATE public.owner_applications "
                "SET status='approved', version=1, business_id=$1, approved_store_id=$2, "
                "reviewed_by=$3, reviewed_at=CURRENT_TIMESTAMP WHERE id=$4",
                UUID(r1.business_id),
                UUID(r1.store_id),
                USER_B,
                UUID(oracle_nonexistent.id),
            )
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
        print("PASS: reviewer direct-SQL bypasses (public store, self-approval, event mutation, rejected->approved) blocked", flush=True)

        # 8. Real signed-JWT HTTP owner API reflects membership grant & IMMEDIATELY blocks after revocation!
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
                # Detail endpoint reflects membership_revoked event without leaking raw BN.
                detail = await client.get(f"/owner/applications/{app1.id}", headers=user_a_jwt)
                assert detail.status_code == 200
                assert SYNTHETIC_BN not in detail.text
                assert any(ev["action"] == "membership_revoked" for ev in detail.json()["events"])
        finally:
            await jwks_http.aclose()
        print("PASS: existing signed-JWT session immediately loses store access after membership revocation", flush=True)

        # 9. Single-connection pool reuse isolates USER_A and USER_B transaction-local quokka.user_id cleanly!
        single_reg_pool = await asyncpg.create_pool(user="quokka_owner_registration_api_login", min_size=1, max_size=1, **options)
        pools.append(single_reg_pool)
        single_reg_repo = SQLOwnerRegistrationRepository(ScopedRoleDatabase(single_reg_pool, "quokka_owner_registration_api_login"))
        list_a, _ = await single_reg_repo.list_applications(USER_A)
        list_b, _ = await single_reg_repo.list_applications(USER_B)
        assert len(list_a) == 2 and all(a.id in {app1.id, app2.id} for a in list_a)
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
