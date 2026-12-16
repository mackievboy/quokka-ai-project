"""Comprehensive tests for owner registration, verification_ref, deduplication, approval atomicity, and RLS SQL audit.

Uses synthetic accounts, synthetic business numbers, synthetic NTS responses, and isolated in-memory/mock DB layers.
Never contacts real NTS, Supabase, or shared databases.
"""

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import unittest
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import httpx

from app.main import create_app
from app.schemas.owner_registration import OwnerApplicationCreate, OwnerReviewDecisionInput
from app.security.business_crypto import (
    BusinessCryptoBundle,
    BusinessNumberCipher,
    BusinessNumberHmac,
)
from app.security.jwt import JwtVerifier
from app.security.verification_limits import VerificationLimiter
from app.services.nts import BusinessState, BusinessStatus, BusinessValidation
from app.services.owner_registration import (
    InMemoryOwnerRegistrationStore,
    OwnerRegistrationError,
    OwnerRegistrationRuntime,
    OwnerReviewService,
    ReviewerPrincipal,
    StaticAllowlistReviewerAuthorizer,
    VerificationProofIssuer,
)
from app.services.owner_registration_sql import ScopedRoleDatabase
from app.services.verification import VerificationRuntime
from test_auth import OTHER_KEY, SETTINGS, USER_ID, jwk, token

ROOT = Path(__file__).resolve().parents[2]
USER_A = UUID(USER_ID)
USER_B = UUID("22222222-2222-4222-8222-222222222222")
REVIEWER_1 = UUID("99999999-9999-4999-8999-999999999991")
FAKE_REVIEWER = UUID("88888888-8888-4888-8888-888888888882")

ENC_V1 = bytes(range(10, 42))
ENC_V2 = bytes(range(42, 74))
HMAC_V1 = bytes(range(80, 112))
HMAC_V2 = bytes(range(112, 144))
SYNTHETIC_BN = "0123456789"
SYNTHETIC_BN_OTHER = "9876543210"
SYNTHETIC_REP = "합성대표자"
SYNTHETIC_OPEN = "20240101"


class FakeClock:
    def __init__(self, start: datetime):
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs) -> None:
        self.now = self.now + timedelta(**kwargs)


class FakeNtsClient:
    def __init__(self, *, matched: bool = True, state: BusinessState | None = BusinessState.ACTIVE):
        self.matched = matched
        self.state = state
        self.calls: list[tuple[str, str, str]] = []

    async def validate(self, business_number: str, opening_date: str, representative_name: str):
        self.calls.append((business_number, opening_date, representative_name))
        status = BusinessStatus(business_number, self.state, "01", None) if (self.matched and self.state) else None
        return BusinessValidation(business_number=business_number, matched=self.matched, status=status)


class OwnerRegistrationEndToEndTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.clock = FakeClock(datetime(2026, 12, 15, 9, 0, tzinfo=timezone.utc))
        self.http = httpx.AsyncClient(
            transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"keys": [jwk()]}))
        )
        self.addAsyncCleanup(self.http.aclose)
        self.verifier = JwtVerifier(SETTINGS, self.http)
        self.store = InMemoryOwnerRegistrationStore(clock=self.clock, active_hmac_key_version="hmac-v1")
        self.crypto_v1 = BusinessCryptoBundle(
            BusinessNumberCipher("enc-v1", {"enc-v1": ENC_V1}),
            BusinessNumberHmac("hmac-v1", {"hmac-v1": HMAC_V1}),
        )
        self.proof_issuer = VerificationProofIssuer(self.crypto_v1, self.store, ttl_seconds=900, clock=self.clock)
        self.nts = FakeNtsClient(matched=True, state=BusinessState.ACTIVE)
        self.verification_runtime = VerificationRuntime(
            self.verifier,
            self.nts,
            limiter=VerificationLimiter(clock=lambda: self.clock().timestamp()),
            proof_issuer=self.proof_issuer.issue,
            deadline_seconds=12.0,
        )
        self.reg_runtime = OwnerRegistrationRuntime(self.verifier, self.store, deadline_seconds=10.0)
        self.app = create_app(
            verification_runtime=self.verification_runtime,
            owner_registration_runtime=self.reg_runtime,
        )
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url="https://owner-reg.invalid"
        )
        self.addAsyncCleanup(self.client.aclose)
        self.authorizer = StaticAllowlistReviewerAuthorizer({REVIEWER_1})
        self.review_disabled = OwnerReviewService(self.store, self.authorizer, admin_policy_enabled=False)
        self.review_enabled = OwnerReviewService(self.store, self.authorizer, admin_policy_enabled=True)

    def _auth_header(self, sub: UUID = USER_A) -> dict[str, str]:
        return {"authorization": "Bearer " + token(claims={"sub": str(sub)})}

    async def _issue_ref(self, sub: UUID = USER_A, bn: str = SYNTHETIC_BN) -> str:
        res = await self.client.post(
            "/verification/business/validate",
            headers=self._auth_header(sub),
            json={"business_number": bn, "opening_date": SYNTHETIC_OPEN, "representative_name": SYNTHETIC_REP},
        )
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.headers["cache-control"], "no-store")
        item = res.json()["item"]
        self.assertTrue(item["matched"])
        self.assertEqual(item["business_state"], "active")
        self.assertIn("verification_ref", item)
        self.assertIn("expires_at", item)
        return item["verification_ref"]

    async def test_verification_backward_compatibility_and_no_pii_persistence(self):
        # Without proof_issuer: exact 2 keys (matched, business_state) preserved for existing consumers.
        legacy_app = create_app(verification_runtime=VerificationRuntime(self.verifier, self.nts))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=legacy_app), base_url="https://legacy.invalid") as c:
            r = await c.post(
                "/verification/business/validate",
                headers=self._auth_header(USER_A),
                json={"business_number": SYNTHETIC_BN, "opening_date": SYNTHETIC_OPEN, "representative_name": SYNTHETIC_REP},
            )
            self.assertEqual(r.status_code, 200)
            self.assertEqual(set(r.json()["item"].keys()), {"matched", "business_state"})

        # Non-active or unmatched states MUST NOT issue verification_ref.
        for matched, state in ((False, None), (True, BusinessState.SUSPENDED), (True, BusinessState.CLOSED)):
            self.nts.matched, self.nts.state = matched, state
            res = await self.client.post(
                "/verification/business/validate",
                headers=self._auth_header(USER_A),
                json={"business_number": SYNTHETIC_BN, "opening_date": SYNTHETIC_OPEN, "representative_name": SYNTHETIC_REP},
            )
            self.assertEqual(res.status_code, 200)
            self.assertEqual(set(res.json()["item"].keys()), {"matched", "business_state"})
        self.nts.matched, self.nts.state = True, BusinessState.ACTIVE
        self.clock.advance(seconds=61)

        # Issued proof NEVER persists representative_name, opening_date, raw business_number, or raw verification_ref.
        raw_ref = await self._issue_ref(USER_A, SYNTHETIC_BN)
        proof = next(iter(self.store.proofs_by_id.values()))
        dumped = str(proof.__dict__)
        for forbidden in (SYNTHETIC_BN, SYNTHETIC_REP, SYNTHETIC_OPEN, raw_ref):
            self.assertNotIn(forbidden, dumped)

    async def test_default_app_does_not_activate_registration_or_admin_routes(self):
        paths = create_app().openapi()["paths"]
        self.assertFalse(any(p.startswith("/owner/applications") for p in paths))
        self.assertFalse(any("admin" in p or "review" in p for p in self.app.openapi()["paths"]))

    async def test_submit_replay_after_expiry_conflict_and_applicant_isolation(self):
        ref = await self._issue_ref(USER_A, SYNTHETIC_BN)
        payload = {
            "verification_ref": ref,
            "application_type": "new_business_store",
            "store_name": "행복 붕어빵 트럭",
            "category_code": "snack",
            "operating_area": "서울숲 일대",
            "description": "겨울밤 따뜻한 붕어빵",
        }
        headers = {**self._auth_header(USER_A), "idempotency-key": "owner-app-submit-0001"}

        # First submission -> 202 Accepted (NOT approved, NO membership yet!)
        first = await self.client.post("/owner/applications", headers=headers, json=payload)
        self.assertEqual(first.status_code, 202, first.text)
        self.assertEqual(first.headers["cache-control"], "no-store")
        app_id = first.json()["item"]["id"]
        self.assertFalse(first.json()["replayed"])
        self.assertEqual(first.json()["item"]["status"], "submitted")
        self.assertEqual(first.json()["item"]["masked_business_number"], "012-**-56789")
        self.assertEqual(len(self.store.store_memberships), 0)

        # Response leak check: never exposes raw BN, ciphertext, HMAC, ref, applicant ID, or internal flags.
        body_text = first.text
        for secret in (SYNTHETIC_BN, ref, str(USER_A), "duplicate_business_detected", "request_hash", "idempotency_key"):
            self.assertNotIn(secret, body_text)

        # Lost commit response replay succeeds even AFTER proof is consumed AND expired!
        self.clock.advance(minutes=30)
        replayed = await self.client.post("/owner/applications", headers=headers, json=payload)
        self.assertEqual(replayed.status_code, 200, replayed.text)
        self.assertTrue(replayed.json()["replayed"])
        self.assertEqual(replayed.json()["item"]["id"], app_id)

        # Same idempotency key with different payload -> 409 IDEMPOTENCY_CONFLICT.
        conflict = await self.client.post(
            "/owner/applications",
            headers=headers,
            json={**payload, "store_name": "다른 트럭 이름"},
        )
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(conflict.json()["error"]["code"], "IDEMPOTENCY_CONFLICT")

        # Different idempotency key reusing consumed ref -> 422 VERIFICATION_REF_USED.
        reused = await self.client.post(
            "/owner/applications",
            headers={**self._auth_header(USER_A), "idempotency-key": "owner-app-submit-0002"},
            json=payload,
        )
        self.assertEqual(reused.status_code, 422)
        self.assertEqual(reused.json()["error"]["code"], "VERIFICATION_REF_USED")

        # Applicant A can list & inspect detail; Applicant B sees empty list and 404 on A's ID.
        list_a = await self.client.get("/owner/applications", headers=self._auth_header(USER_A))
        self.assertEqual(list_a.status_code, 200)
        self.assertEqual([item["id"] for item in list_a.json()["items"]], [app_id])

        detail_a = await self.client.get(f"/owner/applications/{app_id}", headers=self._auth_header(USER_A))
        self.assertEqual(detail_a.status_code, 200)
        self.assertEqual(len(detail_a.json()["events"]), 1)
        self.assertEqual(detail_a.json()["events"][0]["action"], "submitted")

        list_b = await self.client.get("/owner/applications", headers=self._auth_header(USER_B))
        self.assertEqual(list_b.status_code, 200)
        self.assertEqual(list_b.json()["items"], [])

        detail_b = await self.client.get(f"/owner/applications/{app_id}", headers=self._auth_header(USER_B))
        self.assertEqual(detail_b.status_code, 404)
        self.assertEqual(detail_b.json()["error"]["code"], "APPLICATION_NOT_FOUND")

    async def test_ref_security_forged_other_user_expired_and_client_matched_rejected(self):
        ref_a = await self._issue_ref(USER_A, SYNTHETIC_BN)

        # User B trying to use User A's verification_ref -> rejected.
        cross = await self.client.post(
            "/owner/applications",
            headers={**self._auth_header(USER_B), "idempotency-key": "cross-user-ref-0001"},
            json={
                "verification_ref": ref_a,
                "store_name": "탈취 시도 트럭",
                "category_code": "snack",
                "operating_area": "강남",
            },
        )
        self.assertEqual(cross.status_code, 422)
        self.assertEqual(cross.json()["error"]["code"], "VERIFICATION_REF_INVALID")

        # Forged ref -> rejected; client-supplied matched=true or user_id -> rejected (extra="forbid").
        for bad_body in (
            {"verification_ref": "x" * 43, "store_name": "트럭", "category_code": "snack", "operating_area": "서울"},
            {"verification_ref": ref_a, "matched": True, "store_name": "트럭", "category_code": "snack", "operating_area": "서울"},
            {"verification_ref": ref_a, "applicant_user_id": str(USER_A), "store_name": "트럭", "category_code": "snack", "operating_area": "서울"},
        ):
            res = await self.client.post(
                "/owner/applications",
                headers={**self._auth_header(USER_A), "idempotency-key": "bad-input-" + uuid4().hex[:16]},
                json=bad_body,
            )
            self.assertEqual(res.status_code, 422)

        # Expired ref -> VERIFICATION_REF_EXPIRED.
        self.clock.advance(minutes=16)
        expired = await self.client.post(
            "/owner/applications",
            headers={**self._auth_header(USER_A), "idempotency-key": "expired-ref-00001"},
            json={
                "verification_ref": ref_a,
                "store_name": "만료 테스트",
                "category_code": "snack",
                "operating_area": "서울",
            },
        )
        self.assertEqual(expired.status_code, 422)
        self.assertEqual(expired.json()["error"]["code"], "VERIFICATION_REF_EXPIRED")

        # Invalid/forged JWT -> 401 before repository.
        unauth = await self.client.post(
            "/owner/applications",
            headers={"authorization": "Bearer " + token(OTHER_KEY), "idempotency-key": "unauth-req-000001"},
            json={"verification_ref": "x" * 43, "store_name": "트럭", "category_code": "snack", "operating_area": "서울"},
        )
        self.assertEqual(unauth.status_code, 401)

    async def test_concurrent_ref_consumption_allows_exactly_one_application(self):
        ref = await self._issue_ref(USER_A, SYNTHETIC_BN)

        async def attempt(i: int):
            return await self.client.post(
                "/owner/applications",
                headers={**self._auth_header(USER_A), "idempotency-key": f"concurrent-ref-race-{i:04d}"},
                json={
                    "verification_ref": ref,
                    "store_name": f"동시 트럭 {i}",
                    "category_code": "snack",
                    "operating_area": "서울",
                },
            )

        results = await asyncio.gather(*(attempt(i) for i in range(6)))
        statuses = [r.status_code for r in results]
        self.assertEqual(statuses.count(202), 1)
        self.assertEqual(statuses.count(422), 5)
        self.assertEqual(len(self.store.applications), 1)

    async def test_concurrent_approval_deduplication_and_hmac_key_rotation(self):
        # Application 1 issued with HMAC v1.
        ref_v1 = await self._issue_ref(USER_A, SYNTHETIC_BN)
        app1 = (
            await self.client.post(
                "/owner/applications",
                headers={**self._auth_header(USER_A), "idempotency-key": "rot-app-000000001"},
                json={
                    "verification_ref": ref_v1,
                    "application_type": "new_business_store",
                    "store_name": "1호점 트럭",
                    "category_code": "snack",
                    "operating_area": "서울광장",
                },
            )
        ).json()["item"]["id"]

        # Rotate encryption & HMAC keys to v2 (dual-HMAC active=v2, previous=v1).
        crypto_v2 = BusinessCryptoBundle(
            BusinessNumberCipher("enc-v2", {"enc-v1": ENC_V1, "enc-v2": ENC_V2}),
            BusinessNumberHmac("hmac-v2", {"hmac-v1": HMAC_V1, "hmac-v2": HMAC_V2}, previous_version="hmac-v1"),
        )
        issuer_v2 = VerificationProofIssuer(crypto_v2, self.store, ttl_seconds=900, clock=self.clock)
        ref_v2, _ = await issuer_v2.issue(USER_A, SYNTHETIC_BN, "active")

        # Application 2 for same business (additional store) issued during v2 rotation window.
        app2 = (
            await self.client.post(
                "/owner/applications",
                headers={**self._auth_header(USER_A), "idempotency-key": "rot-app-000000002"},
                json={
                    "verification_ref": ref_v2,
                    "application_type": "additional_store",
                    "store_name": "2호점 트럭",
                    "category_code": "dessert",
                    "operating_area": "성수동",
                },
            )
        ).json()["item"]["id"]

        # Activate dual-key rotation window (active=hmac-v2, transition=hmac-v1) before concurrent approvals.
        self.store.active_hmac_key_version = "hmac-v2"
        self.store.transition_hmac_key_versions = frozenset({"hmac-v1"})

        # Approve both concurrently -> MUST yield EXACTLY ONE canonical business record & TWO private stores!
        principal = ReviewerPrincipal(reviewer_id=REVIEWER_1)
        d1 = OwnerReviewDecisionInput(decision_idempotency_key="review-decision-0001", owner_identity_verified=True)
        d2 = OwnerReviewDecisionInput(decision_idempotency_key="review-decision-0002", owner_identity_verified=True)
        res1, res2 = await asyncio.gather(
            self.review_enabled.approve(principal, UUID(app1), d1),
            self.review_enabled.approve(principal, UUID(app2), d2),
        )

        self.assertEqual(len(self.store.businesses), 1, "Same business number MUST deduplicate to 1 record across key rotation")
        self.assertEqual(res1.business_id, res2.business_id)
        self.assertNotEqual(res1.store_id, res2.store_id)
        self.assertEqual(len(self.store.stores), 2)
        # Stores stay private until separate public-eligibility flow.
        for s in self.store.stores.values():
            self.assertFalse(s.is_public)
            self.assertFalse(s.is_public_eligible)
        # Both v1 and v2 HMAC digests now point to the single canonical business.
        self.assertEqual(len(set(self.store.business_hmacs.values())), 1)
        self.assertEqual(len(self.store.business_hmacs), 2)
        self.assertTrue(self.store.has_active_store_membership(USER_A, UUID(res1.store_id)))
        self.assertTrue(self.store.has_active_store_membership(USER_A, UUID(res2.store_id)))

    async def test_other_account_same_business_no_auto_access_and_no_cross_business_takeover(self):
        # User A registers & gets approved for business 1.
        ref_a = await self._issue_ref(USER_A, SYNTHETIC_BN)
        app_a = (
            await self.client.post(
                "/owner/applications",
                headers={**self._auth_header(USER_A), "idempotency-key": "owner-a-store-0001"},
                json={
                    "verification_ref": ref_a,
                    "application_type": "new_business_store",
                    "store_name": "A 점주 트럭",
                    "category_code": "snack",
                    "operating_area": "광화문",
                },
            )
        ).json()["item"]["id"]
        approved_a = await self.review_enabled.approve(
            ReviewerPrincipal(REVIEWER_1),
            UUID(app_a),
            OwnerReviewDecisionInput(decision_idempotency_key="approve-a-00000001", owner_identity_verified=True),
        )
        store_a = UUID(approved_a.store_id)

        # User B submits same business number -> accepted for review, NO automatic permission, NO leakage of A's info.
        ref_b = await self._issue_ref(USER_B, SYNTHETIC_BN)
        resp_b = await self.client.post(
            "/owner/applications",
            headers={**self._auth_header(USER_B), "idempotency-key": "owner-b-same-bn-01"},
            json={
                "verification_ref": ref_b,
                "application_type": "existing_store_access",
                "target_store_id": str(store_a),
                "store_name": "권한 요청",
                "category_code": "snack",
                "operating_area": "광화문",
            },
        )
        self.assertEqual(resp_b.status_code, 202)
        self.assertNotIn("A 점주 트럭", resp_b.text)
        self.assertNotIn("duplicate", resp_b.text.lower())
        self.assertFalse(self.store.has_active_store_membership(USER_B, store_a))

        # Nonexistent target_store_id vs another user's store_id return IDENTICAL 202 on submit (zero store-existence oracle!).
        ref_b_missing = await self._issue_ref(USER_B, SYNTHETIC_BN_OTHER)
        nonexistent_store_id = str(uuid4())
        resp_missing_store = await self.client.post(
            "/owner/applications",
            headers={**self._auth_header(USER_B), "idempotency-key": "owner-b-no-store-01"},
            json={
                "verification_ref": ref_b_missing,
                "application_type": "existing_store_access",
                "target_store_id": nonexistent_store_id,
                "store_name": "미존재 매장 요청",
                "category_code": "snack",
                "operating_area": "광화문",
            },
        )
        self.assertEqual(resp_missing_store.status_code, 202)
        self.assertEqual(resp_missing_store.json()["item"]["status"], resp_b.json()["item"]["status"])

        # User B trying to hijack store_a using a DIFFERENT business number -> blocked at review!
        self.clock.advance(seconds=61)
        ref_b_other = await self._issue_ref(USER_B, SYNTHETIC_BN_OTHER)
        app_hijack = (
            await self.client.post(
                "/owner/applications",
                headers={**self._auth_header(USER_B), "idempotency-key": "owner-b-hijack-001"},
                json={
                    "verification_ref": ref_b_other,
                    "application_type": "existing_store_access",
                    "target_store_id": str(store_a),
                    "store_name": "타 사업자 매장 탈취 시도",
                    "category_code": "snack",
                    "operating_area": "광화문",
                },
            )
        ).json()["item"]["id"]
        with self.assertRaises(OwnerRegistrationError) as caught:
            await self.review_enabled.approve(
                ReviewerPrincipal(REVIEWER_1),
                UUID(app_hijack),
                OwnerReviewDecisionInput(decision_idempotency_key="approve-hijack-001", owner_identity_verified=True),
            )
        self.assertEqual(caught.exception.code, "STORE_NOT_FOUND")
        self.assertFalse(self.store.has_active_store_membership(USER_B, store_a))

    async def test_reviewer_guards_atomicity_rollback_and_membership_revocation(self):
        ref = await self._issue_ref(USER_A, SYNTHETIC_BN)
        app_id = UUID(
            (
                await self.client.post(
                    "/owner/applications",
                    headers={**self._auth_header(USER_A), "idempotency-key": "review-guard-00001"},
                    json={
                        "verification_ref": ref,
                        "store_name": "원자성 테스트 트럭",
                        "category_code": "snack",
                        "operating_area": "잠실",
                    },
                )
            ).json()["item"]["id"]
        )
        decision = OwnerReviewDecisionInput(
            decision_idempotency_key="approve-atomic-001",
            owner_identity_verified=True,
            request_id="req-audit-001",
        )

        # Disabled admin policy blocks approval by default.
        with self.assertRaises(OwnerRegistrationError) as disabled:
            await self.review_disabled.approve(ReviewerPrincipal(REVIEWER_1), app_id, decision)
        self.assertEqual(disabled.exception.code, "ADMIN_POLICY_NOT_ENABLED")

        # Forged reviewer & self-approval blocked.
        with self.assertRaises(OwnerRegistrationError) as forged:
            await self.review_enabled.approve(ReviewerPrincipal(FAKE_REVIEWER), app_id, decision)
        self.assertEqual(forged.exception.code, "REVIEWER_FORBIDDEN")

        self_review = OwnerReviewService(
            self.store, StaticAllowlistReviewerAuthorizer({USER_A}), admin_policy_enabled=True
        )
        with self.assertRaises(OwnerRegistrationError) as self_err:
            await self_review.approve(ReviewerPrincipal(USER_A), app_id, decision)
        self.assertEqual(self_err.exception.code, "REVIEWER_FORBIDDEN")

        # Fault-injected mid-transaction failure MUST roll back businesses, hmacs, stores, memberships, and status!
        self.store._fail_after_business_upsert = True
        with self.assertRaises(RuntimeError):
            await self.review_enabled.approve(ReviewerPrincipal(REVIEWER_1), app_id, decision)
        self.store._fail_after_business_upsert = False
        self.assertEqual(len(self.store.businesses), 0)
        self.assertEqual(len(self.store.business_hmacs), 0)
        self.assertEqual(len(self.store.stores), 0)
        self.assertEqual(len(self.store.store_memberships), 0)
        self.assertEqual(self.store.applications[app_id].status, "submitted")
        self.assertEqual(len(self.store.application_events[app_id]), 1)

        # Succeed cleanly now; replay with same decision key is idempotent; different decision key is blocked!
        approved = await self.review_enabled.approve(ReviewerPrincipal(REVIEWER_1), app_id, decision)
        self.assertFalse(approved.replayed)
        store_id = UUID(approved.store_id)
        self.assertTrue(self.store.has_active_store_membership(USER_A, store_id))

        replayed = await self.review_enabled.approve(ReviewerPrincipal(REVIEWER_1), app_id, decision)
        self.assertTrue(replayed.replayed)
        self.assertEqual(replayed.store_id, approved.store_id)
        self.assertEqual(len(self.store.stores), 1)

        with self.assertRaises(OwnerRegistrationError) as dup:
            await self.review_enabled.approve(
                ReviewerPrincipal(REVIEWER_1),
                app_id,
                OwnerReviewDecisionInput(decision_idempotency_key="approve-duplicate-2", owner_identity_verified=True),
            )
        self.assertEqual(dup.exception.code, "INVALID_STATE_TRANSITION")

        # Revocation immediately blocks owner access and records clean audit event (zero PII).
        revoked = await self.review_enabled.revoke_store_membership(
            ReviewerPrincipal(REVIEWER_1), store_id, USER_A, request_id="req-revoke-001"
        )
        self.assertTrue(revoked)
        self.assertFalse(self.store.has_active_store_membership(USER_A, store_id))
        events_dump = str(self.store.application_events[app_id])
        for forbidden in (SYNTHETIC_BN, SYNTHETIC_REP, SYNTHETIC_OPEN, ref):
            self.assertNotIn(forbidden, events_dump)

        # Rejected application cannot later transition to approved.
        self.clock.advance(seconds=61)
        ref_reject = await self._issue_ref(USER_A, SYNTHETIC_BN_OTHER)
        app_rej = UUID(
            (
                await self.client.post(
                    "/owner/applications",
                    headers={**self._auth_header(USER_A), "idempotency-key": "reject-then-app-01"},
                    json={
                        "verification_ref": ref_reject,
                        "store_name": "반려 테스트 트럭",
                        "category_code": "snack",
                        "operating_area": "홍대",
                    },
                )
            ).json()["item"]["id"]
        )
        rejected = await self.review_enabled.reject(
            ReviewerPrincipal(REVIEWER_1),
            app_rej,
            OwnerReviewDecisionInput(
                decision_idempotency_key="reject-decision-01",
                owner_identity_verified=False,
                safe_reason_code="OWNER_MISMATCH",
            ),
        )
        self.assertEqual(rejected.application.status, "rejected")
        self.assertFalse(rejected.membership_granted)
        with self.assertRaises(OwnerRegistrationError) as after_rej:
            await self.review_enabled.approve(
                ReviewerPrincipal(REVIEWER_1),
                app_rej,
                OwnerReviewDecisionInput(decision_idempotency_key="approve-after-rej1", owner_identity_verified=True),
            )
        self.assertEqual(after_rej.exception.code, "INVALID_STATE_TRANSITION")

    async def test_logs_and_errors_never_leak_pii_tokens_refs_or_keys_and_proof_failure_is_503(self):
        secret_jwt = token(claims={"sub": str(USER_A)})
        ref = await self._issue_ref(USER_A, SYNTHETIC_BN)

        # 1. Unexpected exception carrying PII/secrets MUST NOT leak into logs or HTTP 500 body.
        class ExplodingRepo:
            async def submit_application(self, *args, **kwargs):
                raise RuntimeError(f"boom {SYNTHETIC_BN} {ref} {ENC_V1.hex()} {HMAC_V1.hex()} {secret_jwt}")

        exploding_app = create_app(
            owner_registration_runtime=OwnerRegistrationRuntime(self.verifier, ExplodingRepo())
        )
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=exploding_app), base_url="https://leak.invalid") as c:
            with self.assertLogs("app.api.owner_registration", level="ERROR") as captured:
                res = await c.post(
                    "/owner/applications",
                    headers={"authorization": "Bearer " + secret_jwt, "idempotency-key": "leak-check-000001"},
                    json={
                        "verification_ref": ref,
                        "store_name": "로그 테스트 트럭",
                        "category_code": "snack",
                        "operating_area": "서울",
                    },
                )
            self.assertEqual(res.status_code, 500)
            self.assertEqual(res.headers["cache-control"], "no-store")
            combined = res.text + "\n" + "\n".join(captured.output)
            for secret in (SYNTHETIC_BN, ref, ENC_V1.hex(), HMAC_V1.hex(), secret_jwt):
                self.assertNotIn(secret, combined)

        # 2. Proof persistence failure inside /verification/business/validate returns 503 and never issues ref.
        async def failing_issuer(*args, **kwargs):
            raise OwnerRegistrationError("SERVICE_UNAVAILABLE")

        fail_verif_app = create_app(
            verification_runtime=VerificationRuntime(
                self.verifier,
                self.nts,
                limiter=VerificationLimiter(clock=lambda: self.clock().timestamp()),
                proof_issuer=failing_issuer,
            )
        )
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=fail_verif_app), base_url="https://failv.invalid") as c:
            res = await c.post(
                "/verification/business/validate",
                headers={"authorization": "Bearer " + secret_jwt},
                json={"business_number": SYNTHETIC_BN, "opening_date": SYNTHETIC_OPEN, "representative_name": SYNTHETIC_REP},
            )
            self.assertEqual(res.status_code, 503)
            self.assertEqual(res.json()["error"]["code"], "VERIFICATION_UNAVAILABLE")
            self.assertNotIn("verification_ref", res.text)
            self.assertNotIn(SYNTHETIC_BN, res.text)

    async def test_scoped_role_database_rejects_superuser_bypassrls_wrong_role_and_isolates_pooled_reuse(self):
        for bad_row in (
            {"usr": "postgres", "rolsuper": True, "rolbypassrls": False, "tx_ro": "on"},
            {"usr": "quokka_owner_registration_api_login", "rolsuper": False, "rolbypassrls": True, "tx_ro": "on"},
            {"usr": "service_role", "rolsuper": False, "rolbypassrls": True, "tx_ro": "on"},
            {"usr": "quokka_owner_api_login", "rolsuper": False, "rolbypassrls": False, "tx_ro": "on"},
            {"usr": "quokka_owner_registration_api_login", "rolsuper": False, "rolbypassrls": False, "tx_ro": "off"},
        ):
            conn = AsyncMock()
            tx = AsyncMock()
            tx.__aenter__.return_value = tx
            tx.__aexit__.return_value = None
            conn.transaction = lambda **kw: tx
            conn.fetchrow.return_value = bad_row
            lease = AsyncMock()
            lease.__aenter__.return_value = conn
            lease.__aexit__.return_value = None
            pool = AsyncMock()
            pool.acquire = lambda **kw: lease

            db = ScopedRoleDatabase(pool, "quokka_owner_registration_api_login", timeout=1.0)
            with self.assertRaises(OwnerRegistrationError) as err:
                async with db.transaction(USER_A, write=False):
                    self.fail("Forbidden role or tx mode must be rejected before SQL execution.")
            self.assertEqual(err.exception.code, "SERVICE_UNAVAILABLE")

        # Verify pooled connection reuse sets transaction-local quokka.user_id per actor cleanly.
        reused_conn = AsyncMock()
        tx = AsyncMock()
        tx.__aenter__.return_value = tx
        tx.__aexit__.return_value = None
        reused_conn.transaction = lambda **kw: tx
        reused_conn.fetchrow.return_value = {
            "usr": "quokka_owner_registration_api_login",
            "rolsuper": False,
            "rolbypassrls": False,
            "tx_ro": "on",
        }
        lease = AsyncMock()
        lease.__aenter__.return_value = reused_conn
        lease.__aexit__.return_value = None
        pool = AsyncMock()
        pool.acquire = lambda **kw: lease
        db = ScopedRoleDatabase(pool, "quokka_owner_registration_api_login", timeout=1.0)
        async with db.transaction(USER_A, write=False):
            pass
        async with db.transaction(USER_B, write=False):
            pass
        set_calls = [call.args for call in reused_conn.fetchval.await_args_list]
        self.assertEqual(
            set_calls,
            [
                ("SELECT set_config('quokka.user_id', $1, true)", str(USER_A)),
                ("SELECT set_config('quokka.user_id', $1, true)", str(USER_B)),
            ],
        )

    def test_migration_sql_enforces_force_rls_least_privilege_and_zero_service_role_grants(self):
        sql = (ROOT / "supabase/migrations/202612150002_owner_registration_deduplication_candidate.sql").read_text("utf-8")
        self.assertTrue(sql.strip().endswith("COMMIT;"))
        for table in (
            "public.businesses",
            "public.business_number_hmacs",
            "public.business_verification_proofs",
            "public.business_stores",
            "public.business_memberships",
            "public.owner_applications",
            "public.owner_application_events",
        ):
            self.assertIn(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;", sql)
            self.assertIn(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;", sql)
        sql_no_comments = "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--"))
        self.assertNotIn("BYPASSRLS", sql_no_comments.replace("NOBYPASSRLS", ""))
        self.assertNotIn("SECURITY DEFINER", sql_no_comments)
        self.assertNotIn("GRANT ALL", sql_no_comments)
        self.assertIsNone(re.search(r"GRANT\b[^\n;]*\bTO\b[^\n;]*\bservice_role\b", sql_no_comments))
        # Ensure no combined multi-privilege column-list GRANT syntax bugs exist.
        self.assertIsNone(re.search(r"GRANT\s+SELECT\s*,\s*(INSERT|UPDATE)\s*\(", sql_no_comments))
        # Registration API must NEVER be granted ciphertext, HMAC, businesses, or business_number_hmacs!
        self.assertNotIn("ON public.businesses TO quokka_owner_registration_api", sql_no_comments)
        self.assertNotIn("ON public.business_number_hmacs TO quokka_owner_registration_api", sql_no_comments)
        self.assertNotIn("ON public.store_memberships TO quokka_owner_registration_api", sql_no_comments)
        reg_grants = re.findall(
            r"GRANT\s+SELECT\s*\(([^)]+)\)\s+ON\s+public\.business_verification_proofs\s+TO\s+quokka_owner_registration_api",
            sql_no_comments,
            re.S,
        )
        self.assertEqual(len(reg_grants), 1)
        self.assertNotIn("business_number_ciphertext", reg_grants[0])
        self.assertNotIn("business_number_hmac", reg_grants[0])
        # DB trigger must block self-approval directly, and target_store_id must NOT have submission-time FK oracle.
        self.assertIn("NEW.reviewed_by = OLD.applicant_user_id", sql_no_comments)
        self.assertNotIn("target_store_id uuid REFERENCES public.stores", sql_no_comments)
        # P0: Reviewer membership RLS must NOT permit arbitrary/unapproved insert or revocation resurrection!
        self.assertNotIn("FOR INSERT TO quokka_owner_reviewer WITH CHECK (revoked_at IS NULL);", sql_no_comments)
        self.assertNotIn(
            "CREATE POLICY reviewer_store_memberships_update ON public.store_memberships\n    FOR UPDATE TO quokka_owner_reviewer USING (true) WITH CHECK (true);",
            sql_no_comments,
        )
        self.assertNotIn(
            "CREATE POLICY reviewer_business_memberships_update ON public.business_memberships\n    FOR UPDATE TO quokka_owner_reviewer USING (true) WITH CHECK (true);",
            sql_no_comments,
        )
        self.assertIn("CONSTRAINT TRIGGER require_owner_application_audit_event", sql_no_comments)
        # Final check 1: DB trigger must bind approved business to proof HMAC, store to business_stores, and existing_store_access to target_store_id.
        self.assertIn("Approved business must match application verification proof HMAC", sql_no_comments)
        self.assertIn("Approved store must be actively linked to approved business", sql_no_comments)
        self.assertIn("Existing-store approval must match requested target_store_id", sql_no_comments)

    async def test_p1_delayed_approval_after_hmac_v1_retirement_never_creates_duplicate_business(self):
        # 1. App 1 (v1) submitted and approved -> canonical business B1 created under hmac-v1.
        ref_v1_a = await self._issue_ref(USER_A, SYNTHETIC_BN)
        app1_id = UUID(
            (
                await self.client.post(
                    "/owner/applications",
                    headers={**self._auth_header(USER_A), "idempotency-key": "retire-v1-app-0001"},
                    json={
                        "verification_ref": ref_v1_a,
                        "application_type": "new_business_store",
                        "store_name": "회전전 1호점",
                        "category_code": "snack",
                        "operating_area": "서울광장",
                    },
                )
            ).json()["item"]["id"]
        )
        approved1 = await self.review_enabled.approve(
            ReviewerPrincipal(REVIEWER_1),
            app1_id,
            OwnerReviewDecisionInput(decision_idempotency_key="retire-approve-001", owner_identity_verified=True),
        )

        # 2. App 2 (also v1) submitted BEFORE rotation finishes, left unreviewed.
        ref_v1_b = await self._issue_ref(USER_A, SYNTHETIC_BN)
        app2_id = UUID(
            (
                await self.client.post(
                    "/owner/applications",
                    headers={**self._auth_header(USER_A), "idempotency-key": "retire-v1-app-0002"},
                    json={
                        "verification_ref": ref_v1_b,
                        "application_type": "additional_store",
                        "store_name": "지연승인 2호점",
                        "category_code": "dessert",
                        "operating_area": "성수동",
                    },
                )
            ).json()["item"]["id"]
        )

        # 3. Rotate to hmac-v2: backfill businesses with hmac-v2 and retire hmac-v1 from business_number_hmacs!
        hmac_v2 = BusinessNumberHmac("hmac-v2", {"hmac-v1": HMAC_V1, "hmac-v2": HMAC_V2}, previous_version="hmac-v1")
        v2_digest = hmac_v2.digest_for_version(SYNTHETIC_BN, "hmac-v2")
        self.store.business_hmacs[("hmac-v2", v2_digest.digest)] = UUID(approved1.business_id)
        # Retire hmac-v1!
        for k in [key for key in list(self.store.business_hmacs) if key[0] == "hmac-v1"]:
            del self.store.business_hmacs[k]

        # 4. Configure reviewer with active_hmac_key_version='hmac-v2'.
        #    Unbackfilled v1-only proof MUST FAIL CLOSED (HMAC_KEY_VERSION_STALE) rather than create duplicate business!
        self.store.active_hmac_key_version = "hmac-v2"
        with self.assertRaises(OwnerRegistrationError) as stale:
            await self.review_enabled.approve(
                ReviewerPrincipal(REVIEWER_1),
                app2_id,
                OwnerReviewDecisionInput(decision_idempotency_key="retire-approve-002", owner_identity_verified=True),
            )
        self.assertEqual(stale.exception.code, "HMAC_KEY_VERSION_STALE")
        self.assertEqual(len(self.store.businesses), 1)

        # 5. Backfill unreviewed proof with hmac-v2 -> delayed approval now resolves existing B1 (0 duplicate businesses)!
        proof2_id = self.store.applications[app2_id].verification_proof_id
        await self.store.backfill_proof_secondary_hmac(proof2_id, v2_digest)
        approved2 = await self.review_enabled.approve(
            ReviewerPrincipal(REVIEWER_1),
            app2_id,
            OwnerReviewDecisionInput(decision_idempotency_key="retire-approve-002", owner_identity_verified=True),
        )
        self.assertEqual(len(self.store.businesses), 1)
        self.assertEqual(approved2.business_id, approved1.business_id)
        self.assertNotEqual(approved2.store_id, approved1.store_id)
        # Final check 3: Retired hmac-v1 digest MUST NOT be re-persisted into business_number_hmacs after delayed approval!
        self.assertEqual([k for k in self.store.business_hmacs if k[0] == "hmac-v1"], [])

    async def test_retired_proof_is_not_consumed_before_backfill(self):
        ref, _ = await self.proof_issuer.issue(USER_A, SYNTHETIC_BN, "active")
        proof = next(iter(self.store.proofs_by_id.values()))
        self.store.active_hmac_key_version = "hmac-v2"
        headers = {**self._auth_header(), "idempotency-key": "retired-unused-proof-01"}
        payload = {
            "verification_ref": ref,
            "store_name": "합성 테스트 매장",
            "category_code": "snack",
            "operating_area": "서울광장",
        }

        rejected = await self.client.post("/owner/applications", headers=headers, json=payload)
        self.assertEqual(rejected.status_code, 422)
        self.assertEqual(rejected.json()["error"]["code"], "VERIFICATION_REF_INVALID")
        self.assertIsNone(self.store.proofs_by_id[proof.id].consumed_at)
        self.assertEqual(len(self.store.applications), 0)

        hmac_v2 = BusinessNumberHmac("hmac-v2", {"hmac-v2": HMAC_V2})
        await self.store.backfill_proof_secondary_hmac(
            proof.id, hmac_v2.digest_for_version(SYNTHETIC_BN, "hmac-v2")
        )
        accepted = await self.client.post("/owner/applications", headers=headers, json=payload)
        self.assertEqual(accepted.status_code, 202)
        self.assertIsNotNone(self.store.proofs_by_id[proof.id].consumed_at)

    async def test_final_check2_active_hmac_key_version_fail_closed_on_runtime_activation(self):
        # Missing or invalid active_hmac_key_version MUST fail closed when activating OwnerReviewService or SQLOwnerReviewRepository!
        unconfigured_store = InMemoryOwnerRegistrationStore(clock=self.clock)
        with self.assertRaises(ValueError):
            OwnerReviewService(unconfigured_store, self.authorizer, admin_policy_enabled=True)
        for bad_version in ("", "   ", "hmac v2", "hmac;v2", "v" * 33, 123):
            with self.assertRaises(ValueError):
                InMemoryOwnerRegistrationStore(clock=self.clock, active_hmac_key_version=bad_version)  # type: ignore[arg-type]
            with self.assertRaises(ValueError):
                OwnerReviewService(
                    self.store,
                    self.authorizer,
                    admin_policy_enabled=True,
                    active_hmac_key_version=bad_version,  # type: ignore[arg-type]
                )
        # Mismatched service vs repository active_hmac_key_version fails closed.
        with self.assertRaises(ValueError):
            OwnerReviewService(
                self.store,
                self.authorizer,
                admin_policy_enabled=True,
                active_hmac_key_version="hmac-v99",
            )
        # SQLOwnerReviewRepository also rejects missing/invalid active_hmac_key_version at init.
        from app.services.owner_registration_sql import SQLOwnerReviewRepository
        dummy_db = ScopedRoleDatabase(AsyncMock(), "quokka_owner_reviewer_login", timeout=1.0)
        for bad_version in (None, "", "  ", "hmac v2", 123):
            with self.assertRaises(ValueError):
                SQLOwnerReviewRepository(dummy_db, active_hmac_key_version=bad_version)  # type: ignore[arg-type]
        # Post-init mutation to invalid/missing active_hmac_key_version fails closed at runtime (SERVICE_UNAVAILABLE).
        ref = await self._issue_ref(USER_A, SYNTHETIC_BN)
        app_id = UUID(
            (
                await self.client.post(
                    "/owner/applications",
                    headers={**self._auth_header(USER_A), "idempotency-key": "fc2-runtime-mut-1"},
                    json={
                        "verification_ref": ref,
                        "store_name": "런타임실패닫힘 트럭",
                        "category_code": "snack",
                        "operating_area": "서울",
                    },
                )
            ).json()["item"]["id"]
        )
        self.store.active_hmac_key_version = None
        with self.assertRaises(OwnerRegistrationError) as err:
            await self.review_enabled.approve(
                ReviewerPrincipal(REVIEWER_1),
                app_id,
                OwnerReviewDecisionInput(decision_idempotency_key="fc2-decision-0001", owner_identity_verified=True),
            )
        self.assertEqual(err.exception.code, "SERVICE_UNAVAILABLE")
        self.store.active_hmac_key_version = "hmac-v1"

    async def test_p1_concurrent_identical_idempotent_submissions_and_conflict(self):
        ref = await self._issue_ref(USER_A, SYNTHETIC_BN)
        headers = {**self._auth_header(USER_A), "idempotency-key": "same-idem-concurrent-01"}
        payload = {
            "verification_ref": ref,
            "application_type": "new_business_store",
            "store_name": "동시 멱등 트럭",
            "category_code": "snack",
            "operating_area": "서울광장",
        }
        results = await asyncio.gather(*(self.client.post("/owner/applications", headers=headers, json=payload) for _ in range(5)))
        codes = sorted(r.status_code for r in results)
        self.assertEqual(codes, [200, 200, 200, 200, 202])
        ids = {r.json()["item"]["id"] for r in results}
        self.assertEqual(len(ids), 1)
        self.assertEqual(sum(1 for r in results if r.json()["replayed"] is False), 1)
        self.assertEqual(sum(1 for r in results if r.json()["replayed"] is True), 4)

        # Same idempotency key with different input returns consistent 409.
        conflicts = await asyncio.gather(
            *(
                self.client.post("/owner/applications", headers=headers, json={**payload, "store_name": f"충돌 {i}"})
                for i in range(3)
            )
        )
        for res in conflicts:
            self.assertEqual(res.status_code, 409)
            self.assertEqual(res.json()["error"]["code"], "IDEMPOTENCY_CONFLICT")

    async def test_p1_approval_replay_after_revocation_does_not_resurrect_and_reports_inactive(self):
        ref = await self._issue_ref(USER_A, SYNTHETIC_BN)
        app_id = UUID(
            (
                await self.client.post(
                    "/owner/applications",
                    headers={**self._auth_header(USER_A), "idempotency-key": "revoke-replay-app-1"},
                    json={
                        "verification_ref": ref,
                        "store_name": "회수재실행 트럭",
                        "category_code": "snack",
                        "operating_area": "서울광장",
                    },
                )
            ).json()["item"]["id"]
        )
        decision = OwnerReviewDecisionInput(decision_idempotency_key="revoke-replay-dec-1", owner_identity_verified=True)
        approved = await self.review_enabled.approve(ReviewerPrincipal(REVIEWER_1), app_id, decision)
        store_id = UUID(approved.store_id)
        self.assertTrue(approved.membership_granted)
        self.assertTrue(approved.membership_active)
        self.assertFalse(approved.membership_revoked)

        # Revoke membership.
        self.assertTrue(await self.review_enabled.revoke_store_membership(ReviewerPrincipal(REVIEWER_1), store_id, USER_A))
        self.assertFalse(self.store.has_active_store_membership(USER_A, store_id))

        # Replay the exact same approval idempotency key -> MUST NOT resurrect membership AND MUST report inactive/revoked!
        replayed = await self.review_enabled.approve(ReviewerPrincipal(REVIEWER_1), app_id, decision)
        self.assertTrue(replayed.replayed)
        self.assertFalse(replayed.membership_granted)
        self.assertFalse(replayed.membership_active)
        self.assertTrue(replayed.membership_revoked)
        self.assertFalse(self.store.has_active_store_membership(USER_A, store_id))
