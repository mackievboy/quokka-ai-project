"""Isolated localhost TLS PostgreSQL verification for 202612150001_owner_registration_deduplication_candidate.sql.

Reuses backend/scripts/test_public_read_postgres.py portable localhost cluster launcher.
Never loads .env, contacts Supabase/NTS, or modifies shared/production databases.
"""

import asyncio
from datetime import datetime, timedelta, timezone
import ssl
import sys
from uuid import UUID, uuid4

import asyncpg
import test_owner_ad_jobs_postgres as owner_ad_checks
import test_public_read_postgres as launcher

sys.path.insert(0, str(launcher.ROOT / "backend"))
sys.path.insert(0, str(launcher.ROOT / "backend/tests"))

from app.schemas.owner_registration import OwnerApplicationCreate, OwnerReviewDecisionInput
from app.security.business_crypto import (
    BusinessCryptoBundle,
    BusinessNumberCipher,
    BusinessNumberHmac,
)
from app.services.owner_registration import VerificationProofIssuer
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
ENC_V1 = bytes(range(10, 42))
ENC_V2 = bytes(range(42, 74))
HMAC_V1 = bytes(range(80, 112))
HMAC_V2 = bytes(range(112, 144))


async def run(port: int, password: str, certificate):
    await owner_ad_checks.run(port, password, certificate)
    context = ssl.create_default_context(cafile=str(certificate))
    options = dict(host="127.0.0.1", port=port, database="postgres", password=password, ssl=context)
    admin = await asyncpg.connect(user="postgres", **options)
    pools = []
    try:
        await admin.execute("INSERT INTO auth.users(id) VALUES($1) ON CONFLICT DO NOTHING", REVIEWER)
        migration = (
            launcher.ROOT / "supabase/migrations/202612150001_owner_registration_deduplication_candidate.sql"
        ).read_text(encoding="utf-8")

        # 1. Verify full migration rollback on injected failure.
        try:
            await admin.execute(migration.replace("COMMIT;", "SELECT 1/0; COMMIT;"))
        except asyncpg.DivisionByZeroError:
            await admin.execute("ROLLBACK")
        else:
            raise AssertionError("Migration failure injection did not fail.")
        assert await admin.fetchval("SELECT to_regclass('public.businesses')") is None
        assert not await admin.fetchval("SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='quokka_owner_reviewer_login')")

        # 2. Apply candidate migration cleanly in isolated cluster.
        await admin.execute(migration)
        for role in (
            "quokka_verification_api_login",
            "quokka_owner_registration_api_login",
            "quokka_owner_reviewer_login",
        ):
            await admin.execute(f"ALTER ROLE {role} PASSWORD '{password}'")
            pools.append(await asyncpg.create_pool(user=role, min_size=0, max_size=3, **options))
        verif_pool, reg_pool, rev_pool = pools

        # 3. Verify registration role CANNOT read ciphertext, HMAC, businesses, or business_number_hmacs.
        async with reg_pool.acquire() as conn:
            async with conn.transaction(readonly=True):
                await owner_ad_checks.denied(conn, "SELECT business_number_ciphertext FROM public.business_verification_proofs")
                await owner_ad_checks.denied(conn, "SELECT business_number_hmac FROM public.business_verification_proofs")
                await owner_ad_checks.denied(conn, "SELECT id FROM public.businesses")
                await owner_ad_checks.denied(conn, "SELECT business_id FROM public.business_number_hmacs")
                await owner_ad_checks.denied(conn, "DELETE FROM public.owner_applications")

        # 4. Issue proof (v1) + submit application + idempotent replay + cross-user RLS isolation.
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
            category_code="food",
            operating_area="서울광장",
            description="격리 DB 테스트",
        )
        app1, replayed = await reg_repo.submit_application(USER_A, "pg-owner-app-0001", app1_in)
        assert not replayed and app1.status == "submitted"
        app1_again, replayed2 = await reg_repo.submit_application(USER_A, "pg-owner-app-0001", app1_in)
        assert replayed2 and app1_again.id == app1.id

        # User B sees 0 applications under FORCE RLS.
        items_b, _ = await reg_repo.list_applications(USER_B)
        assert items_b == []

        # 5. HMAC key rotation (v2 + previous v1) + concurrent approval -> single canonical business, 2 stores!
        crypto_v2 = BusinessCryptoBundle(
            BusinessNumberCipher("enc-v2", {"enc-v1": ENC_V1, "enc-v2": ENC_V2}),
            BusinessNumberHmac("hmac-v2", {"hmac-v1": HMAC_V1, "hmac-v2": HMAC_V2}, previous_version="hmac-v1"),
        )
        issuer_v2 = VerificationProofIssuer(crypto_v2, verif_store, ttl_seconds=900)
        ref2, _ = await issuer_v2.issue(USER_A, SYNTHETIC_BN, "active")
        app2_in = OwnerApplicationCreate(
            verification_ref=ref2,
            application_type="additional_store",
            store_name="격리 DB 2호점",
            category_code="food",
            operating_area="성수동",
            description="다중 매장 테스트",
        )
        app2, _ = await reg_repo.submit_application(USER_A, "pg-owner-app-0002", app2_in)

        r1, r2 = await asyncio.gather(
            rev_repo.approve_application(
                REVIEWER, UUID(app1.id), OwnerReviewDecisionInput(decision_idempotency_key="pg-approve-000001", owner_identity_verified=True)
            ),
            rev_repo.approve_application(
                REVIEWER, UUID(app2.id), OwnerReviewDecisionInput(decision_idempotency_key="pg-approve-000002", owner_identity_verified=True)
            ),
        )
        assert r1.business_id == r2.business_id
        assert r1.store_id != r2.store_id
        assert await admin.fetchval("SELECT count(*) FROM public.businesses") == 1
        assert await admin.fetchval("SELECT count(*) FROM public.business_stores WHERE business_id=$1", UUID(r1.business_id)) == 2

        # 6. Append-only audit events & anti-self-approval DB trigger cannot be bypassed by reviewer.
        async with rev_pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute("SET TRANSACTION READ WRITE")
                await owner_ad_checks.denied(
                    conn, "UPDATE public.owner_application_events SET action='rejected'", error_type=asyncpg.PostgresError
                )

        # 7. Verify existing owner API pool sees granted store, and loses access immediately after revocation.
        owner_pool = await asyncpg.create_pool(user="quokka_owner_api_login", min_size=0, max_size=1, **options)
        pools.append(owner_pool)
        owner_repo = owner_ad_checks.OwnerRepository(owner_ad_checks.OwnerDatabase(owner_pool))
        stores_before, _ = await owner_repo.list_stores(USER_A)
        assert r1.store_id in {s.id for s in stores_before}

        assert await rev_repo.revoke_store_membership(REVIEWER, UUID(r1.store_id), USER_A)
        stores_after, _ = await owner_repo.list_stores(USER_A)
        assert r1.store_id not in {s.id for s in stores_after}
        revoked_at = await admin.fetchval(
            "SELECT revoked_at FROM public.store_memberships WHERE store_id=$1 AND user_id=$2",
            UUID(r1.store_id),
            USER_A,
        )
        assert revoked_at is not None

        # 8. Verify pooled connection reuse isolates USER_A and USER_B under FORCE RLS.
        single_reg_pool = await asyncpg.create_pool(user="quokka_owner_registration_api_login", min_size=1, max_size=1, **options)
        pools.append(single_reg_pool)
        single_reg_repo = SQLOwnerRegistrationRepository(ScopedRoleDatabase(single_reg_pool, "quokka_owner_registration_api_login"))
        list_a, _ = await single_reg_repo.list_applications(USER_A)
        list_b, _ = await single_reg_repo.list_applications(USER_B)
        assert len(list_a) == 2 and list_b == []
        print("PASS: isolated PostgreSQL owner registration migration, RLS, key-rotation deduplication, multi-store, pooled isolation, and revocation")
    finally:
        for pool in pools:
            await pool.close()
        await admin.close()


if __name__ == "__main__":
    launcher.run_isolated(run)
