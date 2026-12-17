# Owner management and original upload: Backend proposal

Status: initial proposal/history. The implemented follow-up is documented in
`owner-management-upload-api.md`; resolved decisions there supersede this draft.
Base: PR #113 `279fa5c`, Backend main `0e2a711`, Frontend #70 `ace96a4`.
The Frontend local APK commit `80e0484` has not been inspected here.
No new routes, shared database changes or deployed services are activated by this
document. Existing APKs, fixed trial jobs and their raw evidence remain intact.

## Existing agreed and implemented boundaries

- JWT and current store membership, PostgreSQL FORCE RLS, private no-store data.
- PR #113 selection GETs and advertisement history: `items` / `next_after`,
  canonical UUID cursor, `limit=1..100`, UTC, `ad_selectable`.
- Existing ad POST uses menu IDs, featured menu ID, session ID, mood/promotion,
  Idempotency-Key. Its snapshot currently contains no uploaded-photo reference.
- Existing result GET supplies workflow progress and confirmed copy/images.
  Admission `accepted` does not mean generated or approved.

## Proposed management endpoints

| Method | Path below `/owner/stores/{store_id}` | Response |
| --- | --- | --- |
| GET | empty suffix | 200 `{item: store}` |
| PATCH | empty suffix | 200 `{item: store}` |
| POST | `/menus` | 201 `{item: menu}`; replay 200 |
| GET | `/menus/{menu_id}` | 200 `{item: menu}` |
| PATCH | `/menus/{menu_id}` | 200 `{item: menu}` |
| POST | `/business-sessions` | 201 `{item: business_session}`; replay 200 |
| GET | `/business-sessions/{session_id}` | 200 `{item: business_session}` |
| PATCH | `/business-sessions/{session_id}` | 200 `{item: business_session}` |

The two collection GETs remain exactly PR #113. Do not silently add fields to
its strict Frontend adapter. Management detail DTOs may contain additional fields
after agreement. IDs, store association, creator, membership, publication
eligibility and audit columns are server-owned and cannot be patched.

All mutations require a current authenticated manager; foreign/missing/deleted
parents or children return the same 404. Invalid fields return 422 with safe
field names, conflicting idempotency/concurrent updates 409, infrastructure
failure 503. No errors include SQL, tokens, raw upload bytes or private keys.

POST uses the existing Idempotency-Key grammar, scope actor/store/operation;
same input returns the same persisted object, different input conflicts. Proposed
PATCH concurrency token: `expected_updated_at` from the last detail GET, compared
atomically with the row. Exact token format and error code need Frontend review.
No silent last-write-wins or retries of unknown external operations.

## Store fields and creation authority

Existing DB: `name` nonempty <=100 characters; `description` optional <=2000;
`category_code` required existing active category code; `base_region_code`
optional existing active region code. These are the proposed editable fields.
Detail adds `id` and UTC `updated_at`. Omitted PATCH fields are preserved;
explicit null clears only nullable fields. A display name is not a catalog code.

Example PATCH:

```json
{"name":"Sample truck","description":"Owner supplied description","category_code":"korean","base_region_code":null,"expected_updated_at":"2026-12-17T08:00:00Z"}
```

`korean` is a synthetic example, not an asserted deployed catalog entry. Frontend
currently accepts free-text area/category labels; a catalog selection source or
separate free-text field must be agreed. The DB's description is not automatically
the LLM's <=50-grapheme `store.intro`. Do not truncate legacy descriptions or
invent an intro. Choose a distinct intro field or an explicit input mapping.

New owner/store creation must reuse reviewed #99/#100 application and membership
grant logic. NTS match, login or a POST to `/owner/stores` must not self-grant store
authority. Registration/reviewer/key policies remain pending. Existing managers
creating an additional store also need an explicit business/store authority rule.
No unapproved direct creation endpoint is activated by this proposal.

## Menu fields

Existing DB fields: `name` nonempty <=100, nullable integer `price` 0..100000000,
`currency` KRW, `is_selling`, `is_sold_out`, `is_public`, `display_order` integer.
Creation defaults to not selling and not public; setting public never changes
the parent store's public eligibility. Detail adds `id`, `store_id`, `updated_at`.

Example proposed create request:

```json
{"name":"Sample menu","price":5000,"currency":"KRW","is_selling":true,"is_sold_out":false,"is_public":false,"display_order":0}
```

Gaps requiring agreement:

- Frontend menu description <=200 has no current menu DB column. A new column
  and grants are needed. LLM featured description <=100 is a separate limit;
  never silently truncate or claim every saved menu is immediately ad-eligible.
- Menu photo and persistent default featured-menu selection have no current
  storage fields. The existing ad request's `featured_menu_id` is per job.
- `display_order` DB limit is 10^16, above JavaScript's safe integer maximum;
  agree a safe write bound and response representation before exposing it.
- Reorder, menu/store deletion and public photo display need explicit contracts;
  local preview deletion must not become a destructive server operation.

## Business session fields

`start_at` / `end_at` are required timezone-aware RFC3339 instants; end > start.
Return UTC. Across-midnight intervals are explicit dates, never guessed from two
clock strings. `status` uses the existing DB enum `draft|confirmed|cancelled`.
Optional: `early_end_at`, `region_code`, `place_name` <=200, paired finite
`latitude` [-90,90] / `longitude` [-180,180]. Boolean `is_closed_all`, `is_public`.

Example proposed create request:

```json
{"start_at":"2026-12-18T20:00:00+09:00","end_at":"2026-12-19T00:30:00+09:00","status":"confirmed","early_end_at":null,"is_closed_all":false,"is_public":false,"region_code":null,"place_name":"Owner supplied place","latitude":null,"longitude":null}
```

Frontend labels planned/open/ended/closed are not a new DB enum. Open/ended are
derived from time, early end and closure. An "open now" action must not rewrite
an already frozen ad snapshot or silently alter the scheduled start time.
The existing LLM generation input has stricter limits (e.g. <=24h); management
validity and advertising eligibility must remain distinct.

## Proposed original JPEG upload

Proposed initial contract: authenticated Backend proxy upload, not public R2
credentials or a client-supplied object key.

```text
POST /owner/stores/{store_id}/source-assets
Authorization: Bearer <actual user JWT>
Idempotency-Key: <16..128 ASCII key using existing grammar>
Content-Type: image/jpeg
<raw original JPEG bytes; no multipart/base64 JSON>
```

Proposed new success 201 / exact replay 200:

```json
{"item":{"id":"00000000-0000-4000-8000-000000000101","store_id":"00000000-0000-4000-8000-000000000201","state":"completed","content_type":"image/jpeg","byte_length":12345,"width":1200,"height":900,"sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},"replayed":false}
```

All example IDs, length and digest are synthetic. Return completed only after
actual JPEG decode, immutable original-byte hash, authenticated R2 GET verification
and database registration. A local phone URI, filename or guessed ID is not an
uploaded asset. No public URL, R2 object key, credentials or EXIF are returned.

Initial bounded JPEG proposal: <=10MiB, with explicit Image-approved width,
height and pixel limits. Exact geometry limits require Image agreement. Preserve
the original bytes/EXIF privately; no resize, rotation or re-encoding. Generated
public/Instagram derivatives are separate assets. App timeout, Gateway body
limit and R2 permissions for the original need Infra coordination.

Authentication precedes body/decode work. Stream with an enforced actual-byte
limit; Content-Length is not sufficient. Bound decoder concurrency off the event
loop. Do not hold a DB transaction during CPU decoding or R2 HTTP. Interrupted
uploads never become completed. Exact replay is scoped to actor/store/digest;
revoked authority is checked before replay as well as first submission.

R2 object-key namespace and credential issuance are pending Infra agreement.
The existing thumbnail-read issuer cannot upload originals. Fixed per-trial
credential files are not automatic issuance for new app assets.

## Proposed ad/source association and worker handoff

Proposed ad POST extension: optional canonical UUID `source_asset_id`. Source
SHA-256 comes from the verified stored asset, never from an owner assertion.
New automatic jobs require a completed source in the same store and current
manager authority. Missing/foreign/incomplete source must not start generation.
Existing ad clients/result reads remain supported without a source reference.

Association must be durable and immutable, committed with admission before an
automatic worker can register the job. An uncoordinated second POST introduces a
race; prefer one atomic admission+binding operation. Keep existing fingerprints
unchanged when the new field is absent, including historical idempotent replay.
Existing schema_version=1 snapshots and frozen Brief/hash evidence are preserved.

Proposed worker repository boundary: async
`resolve_job_source(store_id, job_id)`, returning server-verified source asset ID,
SHA-256, MIME, length and geometry through a dedicated limited reader. This
function/table does not yet exist. No worker should read a phone path, accept
client hashes or fall back to a historical fixture. Coordinate the Python return
type with the automatic-worker implementer before coding against it.

The source record/reference migration and reader grants are Backend/Supabase
work; runtime credentials and network supply are Infra work. Cost reservation
reference issuance, trial store/window/count/amount are still undecided. Upload
completion is not permission to spend or issue an Image permit.

## Work split and verification

- Backend: management/original upload/atomic source binding; no edits to worker
  owner's new files or SNS candidates. Notify before changing admission files.
- Frontend: PR #113 integration plus review of this proposal against actual APK.
- Automatic worker owner: existing stage engine reuse and approval-provider
  boundary; real generation remains disabled without valid approvals.
- Image: authoritative intake/permit schemas and original geometry limits.
- Infra: grant review, original+result scoped R2 credentials, Gateway constraints,
  VM/Mac approval relay. No shared DB apply/deployment included here.

Current implementation: `source_jpeg.py`, an inactive original validator plus a
bounded asynchronous thread decoder with the existing approved Pillow/Image
wheel; and `owner_management_values.py`, inactive validation of complete existing
DB values and partial-update merges. No new dependencies or HTTP routes.
Management HTTP, R2 upload, source registration, ad association and complete
Android end-to-end behavior are not implemented by this document.

Validation required after agreements: actual limited-role TLS PostgreSQL RLS,
cross-store/permission revocation, concurrent idempotency and stale PATCH CAS,
partial/unknown upload, same-key GET recovery, source tampering, atomic admission,
worker registration race, and actual Android create/edit/upload/select/generate.

## Frontend 초안 대조 (2026-12-17)

읽은 자료: 사용자가 전달한 비공개 `Frontend_API__.md`. 사용자 제공 초안 자체나
그 안의 시험 ID·사진 지문·예시 facts는 저장소에 복사하지 않는다. 이 문서는 아직
확정 계약이 아니며, 아래 수정점은 Frontend/Image/Infra와 대조할 Backend 의견이다.

공통으로 일치한 범위:

- `/owner/stores/{id}` GET/PATCH, 하위 메뉴·회차 POST/PATCH, 원본 자산 POST,
  기존 광고 접수의 선택적 `source_asset_id` 확장 방향.
- 실제 JWT·현재 membership·비공개 매장·RLS·404 격리·no-store 유지.
- 기존 JobView와 schema_version=1 snapshot 응답을 유지. 원본 ID는 별도 영속
  바인딩에 저장하고, 원본이 없는 과거 요청의 멱등 지문은 기존 값과 동일하게 유지.
- 원본의 저장 완료·매장 소속·미폐기 검증 후 자동 워커가 조회. 소스 SHA-256은
  서버가 계산하고 인증 R2 GET과 대조한 값을 사용.

대조·정정이 필요한 항목:

| 항목 | Frontend 초안 | Backend 의견 / 필요한 결정 |
| --- | --- | --- |
| 업로드 본문 | multipart + JPEG/PNG | 후보는 raw JPEG. multipart는 parser 의존성 추가 검토가 필요. Image 자동 발급기는 JPEG 자료를 요청했으므로 PNG의 그대로 사용/별도 JPEG 파생을 Image와 확인 |
| 업로드 해상도 | 4096x4096 / 12MP를 확정으로 표기 | 기존 단건 profile의 값과 전 서비스의 확정 계약은 구분. 신규 업로드·발급기 허용값을 확인 |
| 저장 원자성 | R2 업로드와 DB 커밋을 원자적 완료 | 두 시스템을 하나의 DB 트랜잭션으로 묶을 수 없음. 예약/불변 객체 키 → R2 쓰기·인증 GET → DB 완료 기록. 중간 실패/고아 객체를 완료로 반환하지 않음 |
| 기존 화면 필드 | 메뉴 설명/기본 대표/메뉴 사진을 단기 제외 권장 | 사용자는 기존 화면 기능을 실제 연결하도록 요청. 제외를 확정하지 않음. description/featured/image_asset_id와 저장 모델·Migration을 함께 협의 |
| 공개·판매 기본값 | 메뉴 판매·공개 및 회차 공개 true | 명시적 사용자 의도와 공개 적격 검증을 분리. 기본 공개 여부를 합의하며 is_public_eligible 쓰기는 금지 |
| 메뉴 정렬 | JSON number 최대 10^16 | JS 안전 정수 초과. 쓰기 상한을 9007199254740991 이하로 두거나 문자열 전달 합의 필요 |
| 수정 경합 | 충돌 제어 명세 없음 | expected_updated_at 또는 If-Match로 원자 CAS 제안. 409 시 재조회하고 입력 보존 |
| 회차 겹침 | SESSION_OVERLAP 409 권고 | 새 제약 정책이므로 확정 필요. 적용 시 매장별 잠금/DB 제약으로 동시 생성·수정 경합까지 차단 |
| 코드 목록 | `/categories`, `/regions` GET | 필요성 동의. 경로/DTO/활성·지역 계층·페이지 정책은 신규 계약. 기존 internal catalog가 자동으로 HTTP API가 되는 것은 아님 |
| 매장 등록 | 추가 매장 생성 또는 조회·수정 선택 | 최초/추가 매장 모두 사업자 연결 및 권한 부여 정책 필요. 기존 회원이라는 이유로 임의 사업자·매장 권한 부여 금지 |
| 매장 썸네일 | source 자산 ID를 thumbnail_asset_id로 지정 | 기존 image_assets는 store_thumbnail JPEG 전용. ad_source와 같은 테이블로 가정하지 않음. 서로 다른 purpose·미공개 기본값·명시적 썸네일 투영을 유지 |
| 설명과 LLM | store description 최대 2000, LLM intro 50 | 원문을 자르거나 임의 facts를 더하지 않음. 별도 intro 또는 명시 입력/검증 매핑 합의. 메뉴 설명도 관리 200과 LLM 100의 차이를 표시 |

예상 소요: 계약이 확정된 시점부터 관리 API·DB/RLS 2~3시간, 원본 업로드·R2 검증·
광고 원본 연결 추가 2~3시간. 외부 발급기·최소 권한 계정·배포·Android 공동 검증은
별도 소요이며 그 준비 전까지 실제 완료 시각을 보장하지 않는다. 추가 매장/사업주
권한 정책은 미정이므로 승인 절차 완료까지의 소요를 이 추정에 포함할 수 없다.

병합·배포·공유 DB 적용은 별도 절차다. #113 검증 이미지/SQL/지문과 전환 순서는
해당 PR 본문에 이미 기록되어 있고, 이 후속 작업 때문에 #113의 payload를 바꾸지 않는다.
