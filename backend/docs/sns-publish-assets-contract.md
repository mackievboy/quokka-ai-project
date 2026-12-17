# Instagram Publish JPEG / R2 Asset Layer — Interface Contract

본 문서는 `feat/backend-instagram-publish-integration-20261217` 브랜치의 **실제 구현**을 기준으로 정리한 Backend 게시용 JPEG 변환·검증·R2 저장·서명 URL 어댑터 계약입니다.
승인 발급·조회·철회·만료, `sns_publish.publish_assets` Migration/RLS, `PublishAssetDBSession`·`publisher_pool` 구현은 Backend 승인/DB 담당자(유찬혁) 영역으로 분리되어 있습니다.

---

## 1. 구현 완료 모듈

- `backend/app/services/sns_publish_jpeg.py`
  - `inspect_source_png(png_bytes, *, expected_png_sha256) -> SourcePNGInfo` — 원본 PNG SHA-256·`<= 4096px`·`<= 12MP`·`4:5~1.91:1` 비율 검증
  - `verify_publish_jpeg_bytes(jpeg_bytes, *, source_width, source_height, max_bytes=8_000_000) -> ConvertedPublishJPEG` — SOI(`FF D8 FF`)/EOI(`FF D9`), Pillow RGB 재디코딩, sRGB ICC(존재 시), EXIF orientation `1`, `4:5~1.91:1`, 무크롭·무여백·무업스케일, 서버 단독 `asset_sha256` 계산
  - `decode_base64_jpeg_payload(payload, *, max_bytes=8_000_000) -> bytes` — Base64 디코딩 전후 크기·형식 Fail-Closed 검증
  - `LLMPublishJPEGClient` — 환경설정 가능한(`LLM_PUBLISH_JPEG_ORIGIN`, `LLM_PUBLISH_JPEG_CONVERT_PATH`) JSON+Base64 HTTP 어댑터 (미확정 경로 하드코딩 금지)
  - `PublishJPEGProcessor` — 동시성 슬롯 제한(`1..4`) + `asyncio.to_thread` + `asyncio.shield`
- `backend/app/services/sns_publish_asset_store.py`
  - `PublishAssetDBSession` (Protocol) — `transaction(actor: UUID, store_id: UUID, *, readonly: bool = False) -> AbstractAsyncContextManager[object]`
  - `PublishAssetRecord` — 불변 자산 DTO (`to_api_dict(caption_sha256=...)` 제공)
  - `PublishAssetBinding`, `PublishAssetArtifact` — 콘텐츠 주소형 키(`stores/{store_id}/publish-jpegs/{asset_id}/{asset_sha256}.jpg`) 및 바이트·SHA-256 검증기
  - `SNSPublishR2IssuerSettings`, `SNSPublishR2WriteIssuerClient` — 업로드용 단기 `WriteCredentials` 발급 클라이언트
  - `PublishJpegR2Settings`, `load_publish_jpeg_r2_settings`, `open_publish_jpeg_r2_components` — JPEG/R2 전용 환경변수 Fail-Closed 로더 및 조립 (`SNS_PUBLISH_JPEG_CONCURRENCY`: `1..4`, 기본 `2`)
  - `PublishAssetRepository` — `get_current`, `verify_completed`, `reserve`, `complete`
  - `PublishAssetStoreService` — `ensure_publish_asset(..., recheck_access=None, verify_existing_bytes=True)`, `read_verified_jpeg(..., recheck_access=None)`
- `backend/app/services/sns_publish_signer.py`
  - `R2PublishJpegSignerSettings`, `load_publish_jpeg_signer_settings`, `open_publish_jpeg_signer`, `R2PublishJpegSigner`
  - PR #117(`724d260`: `infrastructure/cloudflare/r2_issuer/publish_jpeg.py`) 읽기 전용 presigned GET 발급기(`POST /internal/r2/publish-jpeg-get-url`) 계약 일치: HS256 JWT(`iss="quokka-backend-sns"`, `aud="quokka-r2-publish-jpeg"`, `exp-iat=60`), 식별자 4개 대조, HTTPS URL·경로·쿼리·만료(`<= 1805s`) 검증
- `backend/app/api/sns_owner.py`, `backend/app/services/sns_owner.py`, `backend/app/services/ad_result_read_sql.py`, `backend/app/owner_result_dev.py`
  - `attach_instagram(..., publish_asset_store=...)` 필수 주입(Fail-Closed)
  - `read_owner_status()` 일반 비-archive 결과 `publish_eligible=True` 명시 + `approved_input()` 엄격한 `view.get("publish_eligible") is True`
  - `OwnerInstagram.prepare()` 사전·재검증(`recheck`)에서 `_verify_completed_asset()` TOCTOU 방어
  - `mount_instagram_if_enabled()`: `SNS_INSTAGRAM_ENABLED=1/true`일 때만 마운트, `sign_jpeg` 미주입 시 `R2_PUBLISH_JPEG_*` 환경변수로 `open_publish_jpeg_signer()` 자동 조립

---

## 2. 실제 함수 시그니처 및 최소 연동 코드

```python
# 1) 런타임 조립 (owner_result_dev.py:development_lifespan)
#    sign_jpeg는 R2_PUBLISH_JPEG_* 환경변수 설정 시 자동 조립됨
await mount_instagram_if_enabled(
    app,
    resources,                          # AsyncExitStack
    publisher_pool=publisher_pool,      # quokka_sns_publisher 풀 (외부 주입 필수)
    asset_db_session=approver_db,       # PublishAssetDBSession 구현체 (외부 주입 필수)
    clock_policy=clock_policy,          # async def (lease, evidence) -> Literal[True] (외부 주입 필수)
)

# 2) 게시용 JPEG 등록 (소유권·확정 PNG 검증 직후)
record, replayed = await app.state.publish_asset_store.ensure_publish_asset(
    actor=actor,
    store_id=store_id,
    job_id=job_id,
    revision=confirmed_revision,
    sns_attempt=sns_attempt,
    png_bytes=png_bytes,
    expected_png_sha256=sns_final.sha256,
    recheck_access=recheck_owner_membership_and_revision,  # optional async () -> bool
    verify_existing_bytes=True,                            # 기본값: 재사용 시에도 R2 GET 바이트 검증
)
api_item = record.to_api_dict(caption_sha256=server_computed_caption_sha256)

# 3) 미리보기 JPEG 바이트 조회 (응답 시 X-Content-Type-Options: nosniff, Cache-Control: no-store)
jpeg_bytes = await app.state.publish_asset_store.read_verified_jpeg(
    actor=actor,
    store_id=store_id,
    job_id=job_id,
    revision=confirmed_revision,
    sns_attempt=sns_attempt,
    source_png_sha256=sns_final.sha256,
    recheck_access=recheck_owner_membership_and_revision,
)
```

---

## 3. DTO 및 정상 응답 JSON 예시 (`PublishAssetRecord.to_api_dict`)

```json
{
  "id": "11111111-1111-4111-8111-111111111111",
  "store_id": "22222222-2222-4222-8222-222222222222",
  "job_id": "33333333-3333-4333-8333-333333333333",
  "revision": 1,
  "sns_attempt": 1,
  "source_png_sha256": "<64자 소문자 hex>",
  "asset_sha256": "<64자 소문자 hex>",
  "content_type": "image/jpeg",
  "byte_length": 412345,
  "width": 1080,
  "height": 1350,
  "preview_uri": "/owner/stores/22222222-2222-4222-8222-222222222222/ad-jobs/33333333-3333-4333-8333-333333333333/instagram/publish-asset/content",
  "stored_at": "2026-12-17T16:30:00Z",
  "caption_sha256": "<서버 계산 64자 소문자 hex (전달 시 포함)>"
}
```

- `object_key`는 내부 전용 필드이며 API 응답에서 제외됩니다.
- `source_png_asset_id`는 기존 승인 계약(`PublicationItem`, `sns_owner.py`)에 없으며 `source_png_sha256`과 `view["assets"]["sns_final"]`로 식별합니다.

---

## 4. 멱등성·무결성·승인 불변조건 및 오류 코드

- **최초 저장 및 412 충돌**: `R2PrivateStore.ensure()`가 `If-None-Match: *` 조건부 `PUT` 1회 후 **항상** 인증된 `GET` 재조회로 `byte_length`, `SOI/EOI`, `SHA-256` 일치를 검증합니다. PUT 응답 유실 시에도 재-PUT 없이 `GET`으로만 확인합니다.
- **완료 자산 재사용**: `ensure_publish_asset()`은 `get_current()`에 완료 행이 있으면 재변환하지 않고 반환하되, 기본(`verify_existing_bytes=True`)으로 R2 `GET` 바이트 검증 + 사후 `verify_completed()` + `recheck_access()`를 수행합니다.
- **동시 예약**: `reserve()`가 `pg_advisory_xact_lock('sns_publish_asset:' || store_id || ':' || job_id)` + `FOR UPDATE`로 직렬화합니다. 만료 전 동일 메타 예약은 재사용하고, 만료/불일치 예약은 `revoked_at` 처리 후 새 UUID로 예약합니다.
- **승인·게시 불변성**: 승인 이후 `prepare()`/`approve()`는 재변환·교체 없이 동일 `(asset_id, asset_sha256, source_png_sha256)`과 불변 `PreparedPublication`(`plan_hash`)만 검증·전송합니다.
- **실제 오류 코드**:
  - JPEG/R2 계층: `PUBLISH_IMAGE_UNSUPPORTED`, `INPUT_CHANGED`, `PUBLISH_CONVERSION_BUSY`, `PUBLICATION_NOT_FOUND`, `PUBLICATION_UNAVAILABLE`, `INVALID_PUBLICATION_CONFIGURATION`
  - `api/sns_owner.py` HTTP 매핑: `NOT_AUTHORIZED`/`PUBLICATION_NOT_FOUND`(404), `PUBLICATION_RESULT_UNKNOWN`/`PREPARATION_RESULT_UNCONFIRMED`(409 `PUBLICATION_CONFIRMATION_PENDING`), `INPUT_CHANGED`/`EXPIRED`/`PREPARATION_RESTART_FORBIDDEN`/`PUBLICATION_LIMIT`/`APPROVAL_REVOKED`/`STALE_APPROVAL`(409), 그 외(503 `PUBLICATION_UNAVAILABLE`)

---

## 5. 환경변수 계약 (비밀값 미기재)

### A. JPEG 변환 및 업로드용 R2 저장 (`load_publish_jpeg_r2_settings`)

| 변수명 | 용도 | 필수 여부 |
|---|---|---|
| `LLM_PUBLISH_JPEG_ORIGIN` | JPEG 변환 LLM HTTPS Origin | 필수 |
| `LLM_PUBLISH_JPEG_CONVERT_PATH` | 미확정 설정 경로 (하드코딩 금지) | 필수 |
| `LLM_SERVICE_TOKEN` | LLM 내부 서비스 Bearer 토큰 (32자 이상) | 필수 |
| `LLM_PUBLISH_JPEG_CA_FILE` | LLM TLS CA 인증서 절대 경로 (`SNS_LLM_CA_FILE` 대체 가능) | 필수 |
| `LLM_PUBLISH_JPEG_TIMEOUT_SECONDS` | 변환 요청 타임아웃(초, `1..120`, 기본 `30`) | 선택 |
| `SNS_PUBLISH_JPEG_CONCURRENCY` | Backend 변환 동시 슬롯(`1..4`, 기본 `2`) | 선택 |
| `SNS_PUBLISH_R2_ENDPOINT` | R2 S3 호환 HTTPS 엔드포인트 (`https://<32hex>.r2.cloudflarestorage.com`) | 필수 |
| `SNS_PUBLISH_R2_BUCKET` | 게시용 JPEG 전용 버킷 (썸네일 버킷 분리 필수) | 필수 |
| `SNS_PUBLISH_R2_ISSUER_URL` | 업로드용 **쓰기 자격증명** 발급기 HTTPS URL (`{bucket, object_key}` → `WriteCredentials`) | 필수 |
| `SNS_PUBLISH_R2_ISSUER_CA_CERT` | 쓰기 자격증명 발급기 TLS CA 인증서 절대 경로 | 필수 |
| `SNS_PUBLISH_R2_ISSUER_SERVICE_BEARER` | 쓰기 자격증명 발급기 Bearer 토큰 | 필수 |
| `SNS_PUBLISH_RESERVATION_SECONDS` | 미완료 업로드 예약 만료(초, `30..1800`, 기본 `300`) | 선택 |

### B. 읽기 전용 서명 URL 발급기 (`load_publish_jpeg_signer_settings`, PR #117)

| 변수명 | 용도 | 필수 여부 |
|---|---|---|
| `R2_PUBLISH_JPEG_ISSUER_URL` | `https://<host>/internal/r2/publish-jpeg-get-url` | `sign_jpeg` 미주입 시 필수 |
| `R2_PUBLISH_JPEG_ISSUER_CA_CERT` | 발급기 TLS CA 인증서 절대 경로 | `sign_jpeg` 미주입 시 필수 |
| `R2_PUBLISH_JPEG_APPROVAL_SECRET` | HS256 키 (`32..128`자 safe ASCII) | `sign_jpeg` 미주입 시 필수 |
| `R2_PUBLISH_JPEG_BUCKET` | 버킷명 (기본 `quokka-dev-sns-publish-jpegs`) | 선택 |
| `R2_PUBLISH_JPEG_ISSUER_TIMEOUT_SECONDS` | 발급기 타임아웃(초, `1..30`, 기본 `15`) | 선택 |

---

## 6. 미완료 외부 의존성 (Fail-Closed 유지)

| 담당 | 미완료 항목 |
|---|---|
| 찬혁님(DB/승인 API) | `sns_publish.publish_assets` Migration·`quokka_sns_approver` 최소 권한/FORCE RLS 적용(`quokka_sns_publisher` 권한 무확대 유지), `PublishAssetDBSession`·`publisher_pool` 주입, `POST .../publish-asset` 및 `GET .../publish-asset/content` HTTP 라우터 구현, 업로드용 쓰기 자격증명 발급기 경로 확정 |
| 현경님(LLM) | `LLM_PUBLISH_JPEG_CONVERT_PATH` 최종 경로·JSON+Base64 계약 확정, `meta_attempted` 삼상태와 기존 `media_publish_sent` 매핑 합의 |
| Infra | PR #117 `r2_issuer` 배포 및 `R2_PUBLISH_JPEG_*` 비밀 주입, Backend–LLM NTP 실측 기반 `clock_policy` 확정 |

---

## 7. `sns_publish.publish_assets` SQL 계약 초안 (찬혁님 Migration 병합용)

> 본 브랜치는 `supabase/migrations/` 파일을 추가하지 않습니다.

```sql
CREATE TABLE sns_publish.publish_assets (
 id uuid PRIMARY KEY,
 store_id uuid NOT NULL,
 job_id uuid NOT NULL,
 revision integer NOT NULL CHECK(revision > 0),
 sns_attempt integer NOT NULL CHECK(sns_attempt > 0),
 source_png_sha256 text NOT NULL CHECK(source_png_sha256 ~ '^[0-9a-f]{64}$'),
 asset_sha256 text NOT NULL CHECK(asset_sha256 ~ '^[0-9a-f]{64}$'),
 object_key text GENERATED ALWAYS AS (
  'stores/' || store_id::text || '/publish-jpegs/' || id::text || '/' || asset_sha256 || '.jpg'
 ) STORED,
 content_type text NOT NULL CHECK(content_type = 'image/jpeg'),
 byte_length integer NOT NULL CHECK(byte_length BETWEEN 1 AND 8000000),
 width integer NOT NULL CHECK(width > 0),
 height integer NOT NULL CHECK(height > 0),
 reservation_expires_at timestamptz NOT NULL,
 stored_at timestamptz,
 state text GENERATED ALWAYS AS (
  CASE WHEN stored_at IS NULL THEN 'pending' ELSE 'completed' END
 ) STORED,
 revoked_at timestamptz,
 created_by uuid NOT NULL REFERENCES auth.users(id) ON DELETE RESTRICT,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CHECK(width::bigint * 5 >= height::bigint * 4 AND width::bigint * 100 <= height::bigint * 191),
 CHECK(reservation_expires_at > created_at),
 CHECK(stored_at IS NULL OR stored_at >= created_at),
 CHECK(revoked_at IS NULL OR revoked_at >= created_at),
 FOREIGN KEY(store_id, job_id) REFERENCES public.ad_jobs(store_id, id) ON DELETE RESTRICT,
 UNIQUE(id, store_id, job_id, revision, sns_attempt, asset_sha256, source_png_sha256)
);

CREATE UNIQUE INDEX sns_publish_assets_one_active
 ON sns_publish.publish_assets(store_id, job_id, revision, sns_attempt, source_png_sha256)
 WHERE revoked_at IS NULL;

CREATE FUNCTION sns_publish.publish_asset_guard() RETURNS trigger
 LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog AS $$
BEGIN
 IF TG_OP = 'DELETE' THEN
  RAISE EXCEPTION 'SNS_PUBLISH_ASSET_IMMUTABLE';
 END IF;
 IF TG_OP = 'INSERT' THEN
  PERFORM pg_advisory_xact_lock(
   hashtextextended('sns_publish_asset:' || NEW.store_id::text || ':' || NEW.job_id::text, 0)
  );
  IF NEW.stored_at IS NOT NULL OR NEW.revoked_at IS NOT NULL THEN
   RAISE EXCEPTION 'SNS_PUBLISH_ASSET_REJECTED';
  END IF;
  RETURN NEW;
 END IF;
 IF (to_jsonb(NEW) - ARRAY['object_key', 'stored_at', 'state', 'revoked_at', 'updated_at'])
    IS DISTINCT FROM
    (to_jsonb(OLD) - ARRAY['object_key', 'stored_at', 'state', 'revoked_at', 'updated_at']) THEN
  RAISE EXCEPTION 'SNS_PUBLISH_ASSET_IMMUTABLE';
 END IF;
 IF OLD.stored_at IS NOT NULL AND NEW.stored_at IS DISTINCT FROM OLD.stored_at THEN
  RAISE EXCEPTION 'SNS_PUBLISH_ASSET_IMMUTABLE';
 END IF;
 IF OLD.revoked_at IS NOT NULL AND NEW.revoked_at IS DISTINCT FROM OLD.revoked_at THEN
  RAISE EXCEPTION 'SNS_PUBLISH_ASSET_IMMUTABLE';
 END IF;
 IF OLD.stored_at IS NULL AND NEW.stored_at IS NOT NULL THEN
  IF OLD.revoked_at IS NOT NULL OR NEW.revoked_at IS NOT NULL
     OR clock_timestamp() > OLD.reservation_expires_at THEN
   RAISE EXCEPTION 'SNS_PUBLISH_ASSET_EXPIRED';
  END IF;
 END IF;
 NEW.updated_at := clock_timestamp();
 RETURN NEW;
END $$;

CREATE TRIGGER sns_publish_asset_guard
 BEFORE INSERT OR UPDATE OR DELETE ON sns_publish.publish_assets
 FOR EACH ROW EXECUTE FUNCTION sns_publish.publish_asset_guard();

REVOKE ALL ON TABLE sns_publish.publish_assets FROM PUBLIC, anon, authenticated, service_role, quokka_sns_publisher;
REVOKE ALL ON FUNCTION sns_publish.publish_asset_guard() FROM PUBLIC, anon, authenticated, service_role, quokka_sns_publisher;

GRANT SELECT (id, store_id, job_id, revision, sns_attempt, source_png_sha256, asset_sha256,
              object_key, content_type, byte_length, width, height, reservation_expires_at,
              stored_at, state, revoked_at, created_by, created_at, updated_at),
      INSERT (id, store_id, job_id, revision, sns_attempt, source_png_sha256, asset_sha256,
              content_type, byte_length, width, height, reservation_expires_at, created_by),
      UPDATE (stored_at, revoked_at, updated_at)
 ON sns_publish.publish_assets TO quokka_sns_approver;

ALTER TABLE sns_publish.publish_assets ENABLE ROW LEVEL SECURITY;
ALTER TABLE sns_publish.publish_assets FORCE ROW LEVEL SECURITY;
```
