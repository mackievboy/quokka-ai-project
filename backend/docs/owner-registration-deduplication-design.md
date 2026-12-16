# 트럭세권 점주 등록 및 사업자등록번호 중복 방지 설계안 (협의·구현 후보)

- 작성일: 2026-12-15
- 기준 브랜치: `feat/owner-registration-deduplication-20261215` (기준 `origin/main` `385685a`)
- 참조 PR: PR #82 (`docs/backend-owner-registration`), PR #97, PR #70
- 상태: **협의·구현 후보(Draft Candidate)** — 미확정 정책(승인자 인증/권한, 보관·삭제, 키 공급·회전 운영, 공통 계약·Migration 공유 DB 적용)을 임의로 확정하거나 활성화하지 않음.

---

## 1. 목적 및 보안 원칙

1. **책임 단계 분리**: `카카오 로그인` ≠ `국세청 사업자 진위확인` ≠ `실제 사업주 확인` ≠ `점주 승인` ≠ `특정 매장 관리 권한(store_memberships)`.
2. **클라이언트 신뢰 금지**: 클라이언트가 보낸 `matched=true`, 사용자 ID, 매장 권한 플래그, 수정 가능한 `user_metadata`를 승인·인가 근거로 사용하지 않는다.
3. **최소 개인정보 보관**:
   - 사업자등록번호: 하이픈 없는 숫자 10자리 정규화(선행 0 보존) → **AES-256-GCM(AEAD)** 복원 가능 암호문 저장 + 분리된 키의 **HMAC-SHA256** 중복 검색값 저장. 평문·단순 SHA-256 단독 저장 금지.
   - 대표자명·개업일자·원시 국세청 응답: 검증 요청 시에만 사용하고 영구 저장하지 않는다.
   - 사업자등록증 원본 파일 수집 기능을 추가하지 않는다.
4. **기본 비활성화**: 신규 HTTP 라우터 및 관리자 승인 경로는 기본 `app = create_app()`에 자동 연결하지 않으며, 관리자 인증 정책 확정 전까지 승인 HTTP 라우트는 노출하지 않는다.

---

## 2. 데이터 모델 및 ERD 후보

```mermaid
erDiagram
    AUTH_USERS ||--o{ BUSINESS_VERIFICATION_PROOFS : "issues (user_id)"
    AUTH_USERS ||--o{ OWNER_APPLICATIONS : "submits (applicant_user_id)"
    BUSINESS_VERIFICATION_PROOFS ||--o| OWNER_APPLICATIONS : "consumed_by (1:1 UNIQUE)"
    BUSINESSES ||--o{ BUSINESS_NUMBER_HMACS : "indexed_by (key rotation)"
    BUSINESSES ||--o{ BUSINESS_STORES : "operates (1:N multi-store)"
    STORES ||--o| BUSINESS_STORES : "belongs_to"
    BUSINESSES ||--o{ BUSINESS_MEMBERSHIPS : "managed_by"
    AUTH_USERS ||--o{ BUSINESS_MEMBERSHIPS : "role (owner/manager)"
    STORES ||--o{ STORE_MEMBERSHIPS : "grants_api_access"
    AUTH_USERS ||--o{ STORE_MEMBERSHIPS : "active_when_revoked_at_null"
    OWNER_APPLICATIONS ||--o{ OWNER_APPLICATION_EVENTS : "audit_trail (append-only)"
    BUSINESSES ||--o{ OWNER_APPLICATIONS : "matched_or_approved"
    STORES ||--o{ OWNER_APPLICATIONS : "target_or_approved_store"
```

### 테이블별 책임

| 테이블 | 핵심 컬럼 | 제약·인덱스 | 비고 |
|---|---|---|---|
| `public.businesses` | `id`, `business_number_ciphertext`, `enc_key_version`, `masked_business_number`, `verified_state`, `verified_at` | `PK(id)` | 동일 사업자번호당 레코드 1건. 원문 PK/FK 금지 |
| `public.business_number_hmacs` | `hmac_key_version`, `hmac_digest`, `business_id` | `PK(hmac_key_version, hmac_digest)`, `UNIQUE(business_id, hmac_key_version)` | 키 회전 기간 구/신 버전 병행 기록·동시 중복 방지 |
| `public.business_verification_proofs` | `id`, `ref_hash`, `user_id`, `purpose`, `idempotency_key`, `request_hash`, `business_number_ciphertext`, `enc_key_version`, `business_number_hmac`, `hmac_key_version`, `secondary_business_number_hmac`, `secondary_hmac_key_version`, `masked_business_number`, `verified_state`, `verified_at`, `expires_at`, `consumed_at`, `consumed_by_application_id` | `UNIQUE(ref_hash)`, `UNIQUE(user_id, idempotency_key)`(partial) | 원시 `verification_ref` 미보관(SHA-256 해시만 저장). 대표자명·개업일자·원시 NTS 응답 미보관 |
| `public.business_stores` | `business_id`, `store_id`, `linked_at`, `unlinked_at` | `PK(business_id, store_id)`, `UNIQUE(store_id) WHERE unlinked_at IS NULL` | 동일 사업자 아래 **복수 매장(1:N)** 정상 운영 허용 |
| `public.business_memberships` | `business_id`, `user_id`, `role`, `granted_at`, `revoked_at` | `PK(business_id, user_id)` | 사업자 단위 관계. 생성만으로 전체 매장 권한 자동 부여 금지 |
| `public.owner_applications` | `id`, `applicant_user_id`, `verification_proof_id`, `idempotency_key`, `request_hash`, `application_type`, `target_store_id`, `business_id`, `duplicate_business_detected`, `requested_store_name`, `requested_category_code`, `requested_operating_area`, `requested_description`, `masked_business_number`, `status`, `version`, `safe_reason_code`, `approved_store_id`, `reviewed_by`, `reviewed_at`, `review_idempotency_key` | `UNIQUE(applicant_user_id, idempotency_key)`, `UNIQUE(verification_proof_id)` | 신청자 본인 RLS 강제. `duplicate_business_detected`는 심사 참고용이며 신청자 응답에 타인 정보 미노출 |
| `public.owner_application_events` | `application_id`, `version`, `previous_status`, `status`, `actor_type`, `actor_id`, `action`, `safe_reason_code`, `request_id`, `happened_at` | `PK(application_id, version)` | 트리거로 `UPDATE`/`DELETE` 차단(append-only). 원문·암호문·HMAC·참조 미기록 |
| `public.store_memberships` (기존) | `store_id`, `user_id`, `granted_at`, `revoked_at` | 기존 Migration 유지 | 실제 점주 API 인가·RLS 근거. 승인 시 원자 부여, 회수 시 즉시 차단 |
| `public.owner_store_membership_revocations` | `store_id`, `user_id`, `reviewer_id`, `revoked_at`, `safe_reason_code`, `request_id` | `PK(store_id, user_id, revoked_at)` | 신청 이력 유무와 관계없이 매장 권한 회수와 같은 트랜잭션에 기록한다. |

---

## 3. 암호화·HMAC 분리 및 키 회전 중복 방지 설계

1. **암호화 (복원 가능 AEAD)**:
   - 알고리즘: **AES-256-GCM** (`cryptography.hazmat.primitives.ciphers.aead.AESGCM`, 기존 `PyJWT[crypto]` 의존성 활용, 신규 패키지 추가 불필요).
   - 32바이트(256-bit) 비밀키, 암호화마다 CSPRNG 12바이트 Nonce 생성, 저장 형식 `nonce(12B) || ciphertext || tag(16B)`.
   - AAD(Associated Data): `f"quokka:business_number:{key_version}"` 바인딩으로 키 버전·용도 변조 및 암호문 치환 탐지.
2. **중복 검색값 (분리된 HMAC-SHA256)**:
   - 암호화 키와 **반드시 다른** 32바이트 비밀키(런타임 초기화 시 동일 바이트 거부).
   - 메시지: `f"quokka:business_number_lookup:{normalized_10_digits}"`의 32바이트 HMAC-SHA256 다이제스트.
3. **키 회전 중 중복 방지 절차 (`v1` → `v2`)**:
   - 단순 `UNIQUE(hmac_key_version, hmac_digest)`만 두고 `v2`만 기록하면 `v1` 기존 사업자와 `v2` 신규 요청이 충돌하지 않아 중복 레코드가 생긴다.
   - 해결: 회전 기간 동안 런타임은 `(active=v2, previous=v1)` **이중 HMAC**을 계산해 `business_number_hmacs`에 결정적 순서(`previous` → `active`)로 대조·삽입한다.
   - `v1` 또는 `v2` 중 하나라도 기존 `business_id`와 충돌하면 신규 `businesses` 행을 생성하지 않고 기존 `business_id`에 `v2` 다이제스트를 연결한다.
   - 백필 완료 게이트 및 이전 키 제거 절차:
     1. **이중 기록 시작**. 발급 런타임을 `active=v2, previous=v1`로 전환하고 이전 버전만 발급하는 진행 중 요청까지 종료됐는지 확인한다. 전환 기간에는 신청 접수와 심사 런타임 모두 `active=v2, transition=(v1,)`을 사용한다.
     2. **오프라인 백필**. 한시적 복호화·신규 HMAC 키를 부여받은 회전 작업이 기존 `businesses`, 미심사(`submitted`/`under_review`) 신청의 증빙과 **아직 사용되지 않은 유효 증빙**의 누락된 `hmac-v2` 다이제스트를 채운다. `quokka_guard_verification_proof` 트리거는 소비 상태 변경 없이 `secondary_*` 1회 백필을 허용한다.
     3. **백필 완료 게이트 (두 쿼리 모두 필수 `0` 확인)**:
        ```sql
        -- (a) businesses 백필 완료
        SELECT count(*) FROM public.businesses b
        WHERE NOT EXISTS (
            SELECT 1 FROM public.business_number_hmacs h
            WHERE h.business_id = b.id AND h.hmac_key_version = 'hmac-v2'
        );
        -- (b) 미심사 신청의 증빙과 미사용 유효 증빙 백필 완료
        SELECT count(*) FROM public.business_verification_proofs p
        WHERE p.hmac_key_version <> 'hmac-v2'
          AND p.secondary_hmac_key_version IS DISTINCT FROM 'hmac-v2'
          AND (
              (p.consumed_at IS NULL AND p.expires_at > CURRENT_TIMESTAMP AND p.verified_state = 'active')
              OR EXISTS (
                  SELECT 1 FROM public.owner_applications a
                  WHERE a.verification_proof_id = p.id
                    AND a.status IN ('submitted', 'under_review')
              )
          );
        ```
     4. **전환·실패 안전 차단 및 구버전 제거**. 두 점검값이 모두 0이면 접수와 심사를 `active_hmac_key_version='hmac-v2', transition_hmac_key_versions=()`으로 함께 전환한다. 미백필된 v1 전용 증빙은 접수에서 소비 전에 `VERIFICATION_REF_INVALID`로 거절하고, 이미 접수된 과거 신청은 승인 시 `HMAC_KEY_VERSION_STALE`로 차단한다. 이후 기존 v1 전용 증빙 TTL 경과를 확인한 뒤 구버전 검색값을 삭제하고 키를 폐기한다.
   - 실제 키 공급(Secret Manager/KMS), 회전 주기, 폐기·백업 복구 정책은 **Infra 검토·확정 대상**으로 남긴다.

---

## 4. 중복 등록 처리 정책 후보

| 시나리오 | 처리 정책 (구현 후보) | 비고 |
|---|---|---|
| 동일 계정 + 동일 멱등 키 + 동일 입력 | 기존 신청 반환 (`200 OK`, `replayed: true`) | 커밋 응답 유실 시 참조 소비/만료와 무관하게 성공 반환 |
| 동일 계정 + 동일 멱등 키 + 다른 입력 | 충돌 거부 (`409 IDEMPOTENCY_CONFLICT`) | `request_hash` 불일치 |
| 동일 사업자 + 동일 계정 + 새 매장 (`additional_store`) | 정상 신청 접수 → 심사 승인 시 **기존 `businesses` 1건 유지 + 새 `stores` 생성·연결** | 정상적인 다중 푸드트럭 운영 허용 |
| 동일 사업자 + 다른 계정 | 신청은 접수하되 **자동 권한 부여 금지**, 내부 `duplicate_business_detected=true`로 별도 심사 분기 | 신청자 응답에 타인의 등록 여부·상호·소유자 정보 미노출 |
| 기존 매장 권한 요청 (`existing_store_access`) | 대상 매장이 동일 사업자 소속인지 심사 단계에서 검증 후 명시적 승인 시에만 `store_memberships` 부여 | 타 사업자 매장 탈취 차단 |
| 반려 후 재신청 / 사업주 변경 / 공동대표 / 권한 이전·회수 | 별도 정책 확정 필요 (임의 자동 전이 미구현) | 운영 책임자 정책 확정 후 후속 반영 |

---

## 5. API 계약 후보

### 5-1. 기존 `POST /verification/business/validate` 하위 호환 확장
- **기존 동작 유지**: `proof_issuer`가 비활성일 때는 기존과 완전히 동일한 `{"item": {"matched": bool, "business_state": "active"|"suspended"|"closed"|null}}` 반환.
- **확장 동작 (`proof_issuer` 활성 시)**:
  - `matched == true` 이고 `business_state`가 허용 상태(`{"active"}`)일 때만 서버가 증빙을 DB에 저장한 뒤 선택 필드 2개 추가:
    ```json
    {
      "item": {
        "matched": true,
        "business_state": "active",
        "verification_ref": "<opaque-256bit-url-safe-token>",
        "expires_at": "2026-12-15T09:15:00Z"
      }
    }
    ```
  - `matched == false` 또는 `suspended`/`closed`인 경우 `verification_ref`를 발급하지 않는다.
  - 선택 헤더 `Idempotency-Key` 지원(검증 재시도 시 동일 사용자·동일 입력이면 중복 NTS 호출 최소화).
  - **최초 발급 응답 유실 시 복구 정책**: DB에는 `verification_ref` 원문을 저장하지 않고 `SHA-256(ref)`만 저장하므로, `POST /verification/business/validate` 응답이 유실되면 서버가 이전 원문을 재전송하지 않는다. 대신 클라이언트는 새 요청(새 멱등 키 또는 미지정)으로 재검증해 새 `verification_ref`를 발급받으며, 미소비 고아 증빙은 TTL(후보 15분) 후 자동 만료된다. 반면 `POST /owner/applications`는 `(applicant_user_id, idempotency_key)`로 완전한 멱등 재반환(`200 replayed: true`)을 보장하므로 신청 커밋 응답 유실 시에는 참조 소비·만료 여부와 무관하게 기존 신청을 안전하게 돌려받는다.
  - **`target_store_id` 존재 여부 추론 차단**: `owner_applications.target_store_id`에는 접수 시점 `public.stores` FK를 두지 않아 존재하지 않는 매장 UUID와 타인 소유 매장 UUID 모두 동일한 `202 Accepted`를 반환하며(정보 추론 오라클 차단), 심사 승인 시점에 `quokka_owner_reviewer`가 매장 존재·미삭제·동일 사업자 소유를 원자적으로 검증하고 `approved_store_id` FK로 연결한다.
  - 기존 Backend 전체 **12초 예산** 안에 JWT 검증 + NTS 호출 + 증빙 저장 + 응답 준비를 모두 포함한다(별도 12초 추가 금지).

### 5-2. 점주 등록 신청 API 후보 (Opt-in 라우터, `Cache-Control: no-store`)
- `POST /owner/applications`
  - 헤더: `Authorization: Bearer <Supabase JWT>`, `Idempotency-Key: <16..128 chars>`
  - 본문(최대 8KiB, `extra="forbid"`, 중복 JSON 키 금지):
    ```json
    {
      "verification_ref": "<opaque-token>",
      "application_type": "new_business_store | additional_store | existing_store_access",
      "store_name": "행복 붕어빵 트럭",
      "category_code": "snack",
      "operating_area": "서울숲·성수동 일대",
      "description": "따뜻한 붕어빵과 어묵을 판매해요.",
      "target_store_id": null
    }
    ```
  - 응답: 신규 `202 Accepted` (`replayed: false`), 동일 멱등 재시도 `200 OK` (`replayed: true`). **접수는 승인/권한 부여가 아님**.
  - 오류: `401 AUTHENTICATION_REQUIRED`, `409 IDEMPOTENCY_CONFLICT`, `413 REQUEST_TOO_LARGE`, `422 VALIDATION_ERROR | VERIFICATION_REF_INVALID | VERIFICATION_REF_EXPIRED | VERIFICATION_REF_USED`, `503 SERVICE_UNAVAILABLE`.
- `GET /owner/applications?limit=20&after=<uuid>`
  - 인증 사용자 본인 신청 목록만 반환(`Cache-Control: no-store`).
- `GET /owner/applications/{application_id}`
  - 인증 사용자 본인 신청 상세와 처리 이력(`events`)을 같은 읽기 전용 스냅샷에서 반환한다. 타인 신청 또는 미존재 ID는 일관되게 `404 APPLICATION_NOT_FOUND`.
- 응답 비노출 필드: `business_number` 원문, `ciphertext`, `hmac`, `verification_ref`, `applicant_user_id`, `reviewed_by`, `duplicate_business_detected` 내부 플래그, `request_hash`, `idempotency_key`.

### 5-3. 관리자 승인·반려·권한 회수 경계 (HTTP 미노출, 내부 서비스 후보)
- `OwnerReviewService` (`approve_application`, `reject_application`, `revoke_store_membership`):
  - **관리자 인증 정책 확정 전까지 HTTP 라우터 미활성화** (`admin_policy_enabled=False` 기본 차단).
  - `ReviewerAuthorizer`로 서버 측 승인자 신원·권한 검증(신청자 자가 승인 차단, 위조된 승인자 ID 차단).
  - 승인 시 `businesses` + `business_number_hmacs` + `stores`(신규 `is_public=false, is_public_eligible=false`) + `business_stores` + `owner_applications(approved)` + `business_memberships` + `store_memberships`(`ON CONFLICT DO NOTHING`) + `owner_application_events`를 **단일 트랜잭션으로 원자 커밋**.
  - 매장 권한 회수 시 `owner_store_membership_revocations`에 수행자, 대상, 시각, 사유와 요청 식별자를 같은 트랜잭션에서 기록한다. 연결된 신청의 점주용 이력도 함께 갱신한다.
  - **심사자 신뢰 경계 (DB 계층 vs 신뢰된 심사자 서비스)**:
    - **DB 계층(`quokka_guard_owner_application` + `require_owner_application_audit_event` + FORCE RLS) 강제 보장**:
      1. 승인 대상 `business_id`는 반드시 해당 신청의 `verification_proof_id`가 가진 `business_number_hmac` 또는 `secondary_business_number_hmac`과 `public.business_number_hmacs`에서 일치해야 한다(`user_id = applicant_user_id`, `verified_state = 'active'`). 증빙과 무관한 타 사업자 연결을 DB 트리거로 원천 차단한다.
      2. 승인 대상 `approved_store_id`는 반드시 승인된 `business_id`에 `public.business_stores(unlinked_at IS NULL)` 및 `public.stores(deleted_at IS NULL)`로 활성 연결된 매장이어야 한다.
      3. `existing_store_access` 신청은 `approved_store_id = OLD.target_store_id` 일치를 DB 트리거로 강제한다.
      4. `store_memberships`/`business_memberships` `INSERT` RLS는 `user_id <> quokka_actor_id()` 및 동일 심사자가 승인한 `owner_applications(status='approved')` 존재를 강제하며, `UPDATE` RLS는 회수 전용(`USING (revoked_at IS NULL) WITH CHECK (revoked_at IS NOT NULL)`)으로 복구(`revoked_at = NULL`)를 차단한다.
      5. `DEFERRABLE INITIALLY DEFERRED` 제약 트리거(`require_owner_application_audit_event`)가 `approved`/`rejected` 커밋 시 동일 트랜잭션 내 대응 `owner_application_events` 존재를 강제한다.
    - **신뢰된 심사자 서비스(`OwnerReviewService` + `SQLOwnerReviewRepository`) 전용 보장 (직접 SQL로 대체 불가)**:
      1. 관리자 신원 인증·권한 정책(`admin_policy_enabled`, `ReviewerAuthorizer`) 및 서버 검증된 심사자 ID로만 트랜잭션 로컬 `quokka.user_id` 설정.
      2. 국세청 진위확인과 별도인 실제 사업주 확인 여부(`owner_identity_verified=True`) 검증.
      3. `active_hmac_key_version`(및 회전 전환기 `transition_hmac_key_versions`) Fail-Closed 검증과 폐기된 HMAC 키 버전의 `business_number_hmacs` 재저장 차단.
    - 따라서 `quokka_owner_reviewer_login` DB 자격증명은 **신뢰된 서버 측 심사 서비스 전용**이며, 클라이언트·신청자·임의 Ad-hoc SQL 콘솔에 노출하지 않는다.
    - 승인 후 권한이 회수된 상태에서 동일 `decision_idempotency_key`로 재실행하면 권한을 부활시키지 않고 `replayed=true, membership_granted=false, membership_active=false, membership_revoked=true`를 반환한다.
  - **HMAC 키 회전 및 폐기 정책 정합성**:
    - `SQLOwnerReviewRepository`와 `OwnerReviewService(admin_policy_enabled=True)`는 유효한 `active_hmac_key_version`이 누락되거나 잘못된 경우 초기화 시점(`ValueError`) 및 런타임(`SERVICE_UNAVAILABLE`) 모두 **Fail-Closed**로 차단한다.
    - 이중 키 회전 기간에만 `transition_hmac_key_versions`에 구버전을 명시해 동시 중복 방지를 유지하고, 구버전 폐기(cutover) 시 `transition_hmac_key_versions=()`로 전환한다.
    - 폐기 이후에는 백필된 구버전 증빙을 지연 승인하더라도 **폐기된 키 버전의 다이제스트를 `public.business_number_hmacs`에 다시 저장하지 않는다**.

---

## 6. Frontend 연동 준비 명세 (코드 미수정 — DTO·흐름·변경 목록)

> Codex가 PR #70을 작업 중이므로 이번 작업에서는 `frontend/` 코드를 수정하지 않고, 연동에 필요한 DTO·보안 규칙·변경 지점을 정리합니다.

### 기존 구현 분석
- [OwnerRegistrationScreen.tsx](file:///Users/yoonhwivincent/.codex/worktrees/final-integration-candidate/quokka-ai-project/frontend/src/pages/auth/OwnerRegistrationScreen.tsx):
  - 현재 `ownerApiMode === 'backend'`에서 Step 0에 `validateBusinessWithBackend` 호출 후 `matched && businessState === 'active'`만 확인하며, Step 2에서는 `점주 등록 신청 API가 아직 연결되지 않았어요`로 비활성화되어 있음.
  - `maskBusinessNumber()`는 `123-**-67890` 마스킹을 이미 제공하며, `account?.id` 변경 시 입력을 초기화함.
- [businessVerification.ts](file:///Users/yoonhwivincent/.codex/worktrees/final-integration-candidate/quokka-ai-project/frontend/src/api/businessVerification.ts):
  - `parseBusinessVerificationResponse`가 `exactKeys(value.item, ['matched', 'business_state'])`로 **정확히 2개 키만 허용**함!
  - 따라서 Backend가 `verification_ref`·`expires_at`을 반환하기 시작할 때 Frontend 파서도 선택 필드를 허용하도록 함께 업데이트해야 함(그 전까지 Backend는 `proof_issuer` 미활성 기본값으로 2개 키 하위 호환 유지).

### Frontend 연동 DTO 초안 (TypeScript)
```ts
export interface BusinessVerificationResultV2 {
  matched: boolean
  businessState: 'active' | 'suspended' | 'closed' | null
  verificationRef?: string | null // 메모리 state 전용, AsyncStorage·로그·URL 저장 금지
  expiresAt?: string | null
}

export type OwnerApplicationType = 'new_business_store' | 'additional_store' | 'existing_store_access'
export type OwnerApplicationStatus = 'submitted' | 'under_review' | 'approved' | 'rejected' | 'withdrawn'

export interface OwnerApplicationCreateRequest {
  verification_ref: string
  application_type: OwnerApplicationType
  store_name: string
  category_code: string
  operating_area: string
  description: string | null // 최대 50자 (LLM_AD_LIMITS.storeIntro 일치)
  target_store_id?: string | null
}

export interface OwnerApplicationItem {
  id: string
  application_type: OwnerApplicationType
  status: OwnerApplicationStatus
  version: number
  requested_store_name: string
  requested_category_code: string
  requested_operating_area: string
  requested_description: string | null
  masked_business_number: string // 예: 123-**-67890 (원문 미반환)
  safe_reason_code: string | null
  approved_store_id: string | null
  created_at: string
  updated_at: string
}
```

### Frontend 필요 변경 목록 (후속 PR에서 적용)
1. `frontend/src/api/businessVerification.ts`: `verification_ref`·`expires_at` 선택 필드 파싱 허용(비어 있거나 누락 시 `null`), 선택 `Idempotency-Key` 헤더 전달.
2. `frontend/src/api/ownerApplications.ts` (신규): `submitOwnerApplication(input, idempotencyKey, token, signal)`, `listOwnerApplications(token, options)`, `getOwnerApplicationDetail(id, token, signal)`.
3. `frontend/src/pages/auth/OwnerRegistrationScreen.tsx`:
   - `verification_ref`·`expires_at`·신청용 `idempotencyKey`(UUID)를 컴포넌트 **메모리 state/ref에만** 유지(AsyncStorage 영구 저장 금지, 계정 변경·로그아웃·이탈 시 즉시 폐기).
   - 사업자 입력값 수정 시 기존 `verification_ref` 즉시 폐기 및 재검증 유도.
   - `422 VERIFICATION_REF_EXPIRED`/`USED` 시 Step 0 재검증 안내, 네트워크 오류·응답 유실 시 **동일 `idempotencyKey`로 수동 재시도**(`200 replayed: true` 정상 처리).
   - 중복 사업자 안내 시 타인의 존재·정보를 추정하는 문구 금지("동일 사업자 추가 매장 또는 운영 심사 대상" 등 안전한 일반 안내만 사용).
   - 신청 접수(`202`) 후 자동 승인/점주 대시보드 이동 금지 → `OwnerApplicationStatus`로 이동하고, 실제 점주 화면 진입은 기존처럼 `GET /owner/stores` 활성 membership 확인 후에만 허용.
4. `frontend/src/pages/auth/OwnerApplicationStatusScreen.tsx`:
   - Backend 모드에서 `GET /owner/applications` + `GET /owner/applications/{id}` 연결(접수·심사중·승인·반려·권한 회수 상태 구분, Mock 모드와 완전 분리, 실패 시 Mock 자동 전환 금지).

---

## 7. 미확정 사항 (담당자 협의·승인 필요)

| 항목 | 필요한 결정 | 검토 담당 |
|---|---|---|
| 관리자 인증·승인 주체 | 실제 승인자 신원 출처(별도 admin role/CLI/OAuth claim) 및 실제 사업주 확인 증빙 기준 | 운영 책임자 · Backend · Infra |
| 암호화·HMAC 키 공급 및 회전 | Secret Manager/KMS 주입 경로, 키 회전 주기, 회전 완료 후 구버전 정리·백업 복구 절차 | Infra · Backend |
| 개인정보 보관·삭제 정책 | 반려/철회 신청 및 미소비/소비 완료 `business_verification_proofs` 보관 기간·자동 파기 기준 | 운영 책임자 · Backend |
| 참조 TTL 및 허용 상태 | `verification_ref` 유효기간(현재 후보 15분), 휴업/폐업 사업자 처리 정책 | Backend · Frontend · 운영 |
| 반려 후 재신청·권한 이전/회수 | 반려 후 재신청 횟수/쿨다운, 공동대표·사업주 변경·권한 회수 시 전파 범위 | 운영 책임자 · Backend · Frontend |
| 공통 계약 및 공유 DB 적용 | `docs/API_SPEC.md`, `docs/ERD.md`, `docs/SECURITY.md`, `shared/contracts/` 반영 및 Migration `202612150002` 공유 DB 적용 승인 | 전체 팀 합의 |

---

## 8. Frontend `exactKeys` 호환 전환 전략

현재 Frontend [businessVerification.ts](../../frontend/src/api/businessVerification.ts)는 `exactKeys(value.item, ['matched', 'business_state'])`로 2개 키만 허용한다.

1. **1단계 (현재 — 무중단 하위 호환)**: Backend는 `VerificationRuntime(proof_issuer=None)`이 기본값이며, `VerificationResult` 직렬화기가 `verification_ref is None`일 때 정확히 `{"matched": ..., "business_state": ...}` 2개 키만 반환하므로 기존 앱/APK가 100% 그대로 동작한다.
2. **2단계 (Frontend 파서 선배포)**: 후속 PR에서 Frontend 파서가 `verification_ref?: string | null`, `expires_at?: string | null` 선택 필드를 허용하되 미포함 시 `null`로 처리하도록 먼저 업데이트한다.
3. **3단계 (Backend `proof_issuer` 및 신청 라우터 활성화)**: 모든 대상 클라이언트가 선택 필드를 수용한 뒤 개발/운영 환경에 `proof_issuer`와 `/owner/applications`를 Opt-in으로 활성화한다. (또는 구버전 APK 공존 기간에는 클라이언트가 `X-Verification-Proof: v1` 등 명시적 Opt-in 헤더를 보낼 때만 `verification_ref`를 발급하는 방안으로 병행 운영 가능)

---

## 9. Backend·Infra 재현용 격리 PostgreSQL 실행 절차

공유 DB·운영 DB를 사용하지 않고 로컬 임시 TLS PostgreSQL 클러스터에서 전체 Migration(`202612020001` → `202612070001` → `202612080001` → `202612150002`), `FORCE RLS`, 컬럼 권한, 키 회전 동시 중복 방지, 연결 풀 재사용 격리, 권한 회수를 재현할 수 있다.

### 방법 A — 휴대용/로컬 PostgreSQL 바이너리 (`initdb`, `pg_ctl`, `postgres` 설치 환경)
```bash
cd backend
PYTHONPATH=.:tests uv run --python 3.12 --with-requirements requirements-dev.txt \
  python scripts/test_owner_registration_postgres.py --bin-dir /usr/lib/postgresql/16/bin
```

### 방법 B — 격리 Docker PostgreSQL 컨테이너 (임시 루프백 전용, 공유 DB 금지)
```bash
docker run --rm --name quokka-pg-isolated \
  -e POSTGRES_PASSWORD=isolated-local-test-pw \
  -p 127.0.0.1:55432:5432 -d postgres:16-alpine

# 1) auth.users 임시 스키마 + 기존/신규 Migration 순차 적용 및 롤백 확인
# 2) test_owner_registration_postgres.py의 run() 시나리오를 127.0.0.1:55432 대상으로 실행
docker stop quokka-pg-isolated
```

---

## 10. Backend · Infra 담당자 인계 체크리스트 (개발 동결 기준)

### Backend 담당자 (`@jins091125-gif`) 확인·결정 사항
1. **관리자 인증 및 심사자 정책 확정**: `ReviewerAuthorizer` 실제 구현(운영 admin 인증·권한 출처)과 실제 사업주 확인 증빙 기준(`owner_identity_verified`) 확정 전까지 `admin_policy_enabled=False` 및 관리자 HTTP 라우터 비활성 유지.
2. **런타임 활성화 조건**:
   - `OwnerReviewService(admin_policy_enabled=True)` 및 `SQLOwnerReviewRepository` 활성화 시 `active_hmac_key_version` 필수 주입(누락·형식 오류·런타임 불일치 시 Fail-Closed).
   - `VerificationRuntime(proof_issuer=...)` 활성화 전 Frontend `businessVerification.ts` `exactKeys` 파서 선배포(8절) 일정 조율.
3. **공통 계약 문서 반영**: 합의 확정 후 `docs/API_SPEC.md`, `docs/ERD.md`, `docs/SECURITY.md`, `shared/contracts/` 정식 반영.
4. **보관·파기 정책**: `business_verification_proofs` 및 반려/철회 신청 보관 기간·파기 배치 정책 확정.

### Infra 담당자 (`@seolwoom`) 확인·결정 사항
1. **DB 역할 및 자격증명 분리**: Migration `202612150002` 적용 승인 시 3개 최소 권한 로그인 역할(`quokka_verification_api_login`, `quokka_owner_registration_api_login`, `quokka_owner_reviewer_login`, 전원 `NOBYPASSRLS`, `default_transaction_read_only=on`)에 서로 다른 고엔트로피 SCRAM-SHA-256 비밀번호를 Secret Manager/KMS로 분리 공급. 특히 `quokka_owner_reviewer_login`은 신뢰된 심사자 서비스 전용으로 격리하고 Ad-hoc SQL 접속 차단.
2. **암호화 키·HMAC 키 분리 및 회전 절차**:
   - `ENC_KEYS`(AES-256-GCM 32B)와 `HMAC_KEYS`(HMAC-SHA256 32B)는 반드시 서로 다른 바이트의 분리 Secret으로 공급.
   - 회전 시: (a) 이중 키 기간(`active=v2`, `transition=(v1,)`), (b) 기존 `businesses` 및 미심사 `business_verification_proofs`의 `v2` 백필 완료 게이트 모두 `0` 확인, (c) `transition=()` cutover 후 `business_number_hmacs`에서 `v1` 삭제 및 구버전 키 폐기(지연 승인 시 `v1` 재저장 0건 검증 완료).
3. **CI 및 공유 DB 적용**: 전용 격리 PostgreSQL 18 CI(`.github/workflows/owner-registration-candidate-ci.yml`) 통과 결과 검토 후, 팀 합의 시점에만 공유 DB Migration 적용 진행.
