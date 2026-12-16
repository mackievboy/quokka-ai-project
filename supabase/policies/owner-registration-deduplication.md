# 점주 등록 신청·사업자 중복 방지 DB/RLS 정책 후보

- 대상 Migration: `supabase/migrations/202612150002_owner_registration_deduplication_candidate.sql`
- 상태: **검토 후보 (공유/운영 DB 미적용)**
- 선행 Migration: `202612020001_public_read_candidate.sql`, `202612080001_owner_ad_jobs.sql`

## 1. DB 역할 분리 (최소 권한 · `NOBYPASSRLS`)

| 역할 (`NOLOGIN` / `LOGIN`) | 기본 트랜잭션 | 허용 테이블·컬럼 | 금지 사항 |
|---|---|---|---|
| `quokka_verification_api` / `quokka_verification_api_login` | `default_transaction_read_only = on` | `business_verification_proofs` (본인 `user_id = quokka_actor_id()` INSERT/SELECT) | `businesses`, `owner_applications`, `stores`, `store_memberships` 접근 금지 |
| `quokka_owner_registration_api` / `quokka_owner_registration_api_login` | `default_transaction_read_only = on` | `business_verification_proofs` (본인 비민감 컬럼 SELECT + 소비 컬럼 `consumed_at`, `consumed_by_application_id` UPDATE), `owner_applications` (본인 INSERT/SELECT), `owner_application_events` (본인 신청 SELECT/submitted INSERT), `store_categories` (SELECT) | `business_number_ciphertext`·`business_number_hmac` 컬럼 접근 금지, `businesses`·`business_number_hmacs` 접근 금지, `stores`/`store_memberships` 쓰기 금지 |
| `quokka_owner_reviewer` / `quokka_owner_reviewer_login` | `default_transaction_read_only = on` | 심사 대상 `owner_applications`·`business_verification_proofs`·`businesses`·`business_number_hmacs`·`stores`·`business_stores`·`business_memberships`·`store_memberships`·`owner_application_events` 최소 필요 컬럼 | `service_role`/`BYPASSRLS` 미사용, `owner_application_events` UPDATE/DELETE 불가(트리거 차단), `stores.is_public`/`is_public_eligible` 임의 활성화 금지 |

- `PUBLIC`, `anon`, `authenticated`, `service_role`에는 모든 신규 테이블 및 함수 권한을 명시적으로 `REVOKE`한다.
- 모든 신규 테이블에 `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY`를 적용한다.
- 기존 `quokka_owner_api` 및 `quokka_public_read` 역할에는 사업자번호 암호문·HMAC·신청 증빙 접근 권한을 부여하지 않는다.
- 신청 접수 역할은 본인 증빙의 키 버전 이름을 읽어 소비 전 허용 여부를 확인한다. HMAC 다이제스트 및 암호문 접근은 계속 차단한다.
- 매장 권한 회수 감사 테이블 `owner_store_membership_revocations`에는 심사 역할의 제한된 INSERT만 허용한다. RLS는 현재 심사자와 실제 회수된 매장·사용자·시각이 일치하는지 확인한다.

## 2. 원자성·불변성 트리거

1. `quokka_guard_owner_application()`:
   - `DELETE` 차단(이력 보존).
   - `INSERT` 시 `status = 'submitted'`, `version = 0` 강제.
   - `UPDATE` 시 불변 신청 입력(`applicant_user_id`, `verification_proof_id`, `idempotency_key`, `request_hash`, `application_type`, `requested_*`) 변경 차단, `version = OLD.version + 1` 강제, 허용 전이(`submitted -> under_review|approved|rejected|withdrawn`, `under_review -> approved|rejected|withdrawn`)만 허용(`rejected -> approved` 및 `approved -> approved` 중복 승인 차단).
   - `NEW.status = 'approved'` 시: (a) `NEW.business_id`가 신청의 `verification_proof_id` HMAC(`business_number_hmac` 또는 `secondary_business_number_hmac`, `user_id = applicant_user_id`, `verified_state = 'active'`)과 `business_number_hmacs`에서 일치할 것, (b) `NEW.approved_store_id`가 `business_stores(unlinked_at IS NULL)` 및 `stores(deleted_at IS NULL)`로 `NEW.business_id`에 활성 연결되어 있을 것, (c) `existing_store_access`인 경우 `NEW.approved_store_id = OLD.target_store_id`일 것을 DB 계층에서 강제한다.
2. `quokka_require_owner_application_audit()` (`DEFERRABLE INITIALLY DEFERRED` 제약 트리거):
   - `owner_applications`가 `approved`/`rejected`로 전이될 때 동일 트랜잭션 커밋 시점에 일치하는 `owner_application_events` 감사 레코드(`actor_type='reviewer'`, `actor_id=reviewed_by`)가 없으면 커밋을 거부한다.
3. `quokka_keep_owner_application_event()`:
   - `owner_application_events`의 `UPDATE`/`DELETE`를 무조건 차단(append-only 감사 이력).
4. `quokka_guard_verification_proof()`:
   - `DELETE` 차단, 이미 소비된 증빙의 재소비·수정 차단(단, 오프라인 HMAC 키 회전 백필의 `secondary_*` 1회 보완만 소비 상태 무변경 조건으로 허용).
5. 심사자 신뢰 경계 (DB 강제 vs 신뢰된 심사자 서비스):
   - **DB 계층 강제**: 증빙↔사업자 HMAC 일치, 사업자↔매장 활성 연결, `existing_store_access`의 `target_store_id` 일치, `reviewer_store_memberships_insert`/`reviewer_business_memberships_insert`의 승인 신청 존재 및 비자가(`user_id <> quokka_actor_id()`) 검증, `UPDATE` 회수 전용(`USING (revoked_at IS NULL) WITH CHECK (revoked_at IS NOT NULL)`), 커밋 시 감사 이력 필수.
   - **신뢰된 심사자 서비스 전용**: 관리자 신원·권한 검증 및 `quokka.user_id` 설정, 실제 사업주 확인(`owner_identity_verified`), `active_hmac_key_version` Fail-Closed 검증 및 폐기 키 버전 `business_number_hmacs` 재저장 차단. 따라서 `quokka_owner_reviewer_login`은 신뢰된 심사자 서비스 외 직접 SQL 노출을 금지한다.
   - 심사자 서비스는 신청 연결이 없는 기존 매장 권한도 회수와 감사 INSERT를 한 트랜잭션에 묶는다. 신청과 연결된 권한은 점주용 신청 이력에도 회수를 기록한다.

## 3. 롤백 및 적용 전 검증 절차

- 공유 DB 적용 전 반드시 격리 PostgreSQL에서 `202612020001` → `202612070001` → `202612080001` → `202612150002` 순차 적용, `SELECT 1/0` 실패 주입 롤백, RLS 교차 사용자 격리, 동시 `UNIQUE` 중복 방지, 키 회전 시나리오를 `backend/scripts/test_owner_registration_postgres.py`로 검증한다.
