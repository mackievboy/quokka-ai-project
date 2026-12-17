# 점주 관리·원본 업로드 연동 후보

Backend 구현 기준. 공유 DB 적용·배포·실기기 검증 전이며, 기존 #113과 별도 후속이다.
기존 선택 응답은 유지하고 아래 관리 기능을 새 runtime으로 제공한다. 실제 비밀값,
시험 매장·메뉴·계정 ID와 사진 원문은 이 문서에 넣지 않는다.

## 인증·조회

- `/owner/*`: Supabase JWT, 현재 매장 권한, RLS, 전체 응답 no-store.
- 미존재·타 매장·권한 회수·삭제 매장은 같은 404 STORE_NOT_FOUND.
- UUID는 canonical lowercase, 응답 시각은 UTC `Z`. 앱에서 KST로 변환한다.
- `GET /owner/stores`와 #113의 기본 메뉴·회차·광고 이력 응답은 그대로 유지한다.
- 관리 화면은 메뉴·회차 목록에 `view=management`를 명시한다. 기본/`view=selection`은
  기존 #113 필드만 반환한다. 이 옵션은 새 관리 runtime에서만 지원한다.
- `limit=1..100`, 기본 20, `after=<UUID>`, `{items,next_after}`.
  관리 메뉴는 display_order/id, 관리 회차는 start_at/id 오름차순. 수정 후 첫 페이지부터
  다시 조회한다. 기존 기본 선택 목록의 UUID 정렬을 변경하지 않는다.

## 경로

모든 아래 경로는 `/owner/stores/{store_id}` 뒤에 붙인다.

| Method | 경로 | 성공 |
| --- | --- | --- |
| GET/PATCH | 빈 경로 | 200 `{item}` |
| DELETE | 빈 경로 | 204 soft delete |
| POST | `/menus` | 201 / 동일 키 재요청 200 `{item,replayed}` |
| GET/PATCH/DELETE | `/menus/{menu_id}` | 200 `{item}` / DELETE 204 |
| POST | `/business-sessions` | 201 / 동일 키 재요청 200 `{item,replayed}` |
| GET/PATCH/DELETE | `/business-sessions/{session_id}` | 200 `{item}` / DELETE 204 |
| POST | `/source-assets` | raw JPEG, 완료 시 201 / 재요청 200 `{item,replayed}` |
| GET | `/source-assets/{asset_id}` | 200 `{item}` |
| GET | `/source-assets/{asset_id}/content` | 인증된 원본 JPEG bytes, no-store/nosniff |

일반 사용자·점주 코드 선택에는 public-read runtime의 `GET /categories`, `GET /regions`
를 사용한다. 공개 가능한 활성 코드만 반환하며 JWT는 필요 없다. 동일한 limit/after
구조이나 after는 UUID가 아닌 code다. 카테고리 `{code,name}`, 지역은 추가로
`level: sido|sigungu`, `parent_code: string|null`. 비활성 상위 지역의 하위도 숨긴다.
관리 API에 대한 인증 요구를 이 공개 메타데이터 경로로 우회할 수 없다.

## 관리 입력

JSON은 최대 16KiB, 중복 키·NaN·추가 필드·잘못된 타입을 거절한다. PATCH는 최소
한 개 수정 필드가 필요하고, 생략은 유지·nullable 필드의 null은 지우기다.
생성 POST의 Idempotency-Key는 기존 `[A-Za-z0-9._:-]{16,128}`이며 actor/store/operation
범위다. 같은 키·다른 입력은 409, 삭제된 자원의 같은 키로 부활/중복 생성은 하지 않는다.

### 매장

PATCH: name(1..100), category_code(활성 코드), description(null/최대 2000),
base_region_code(null/활성 코드), photo_asset_id(null/동일 매장 완료 원본), is_public.
매장 한 줄 소개는 기존 description에 보존한다. 광고 입력의 LLM 길이 제한과 관리
저장 제한은 별개이며 원문을 잘라 맞추지 않는다.

반환에는 위 필드와 id, thumbnail_asset_id, is_public_eligible, created_at, updated_at.
공개 thumbnail_asset_id와 is_public_eligible는 읽기 전용이다. 관리 원본 사진은
photo_asset_id를 사용한다. 이를 공개 썸네일로 자동 전환하거나 EXIF 원본을 공개하지 않는다.

신규/추가 매장 POST는 이 runtime에 없다. #99/#100의 사업자·심사·권한 연결 절차와
함께 확정해야 하며, 로그인 또는 국세청 일치만으로 매장 권한을 부여하지 않는다.

### 메뉴

POST 필수 name. 선택 price(null/정수 0..100000000), is_selling(기본 true),
is_sold_out(false), is_public(true), display_order(0..9007199254740991, 기본 0),
description(null/최대 200), is_featured(false), image_asset_id(null/동일 매장 완료 원본).
currency는 KRW 고정이며 PATCH할 수 없다. 기본 대표를 true로 설정하면 같은 매장의
기존 기본 대표를 같은 트랜잭션에서 해제한다. 광고별 featured_menu_id는 별개로 유지한다.

반환: id, store_id, 위 전체 필드, currency, ad_selectable, created_at, updated_at.
기본 선택 목록의 응답을 확장하지 않는다. 설명·사진·대표 값이 필요하면 관리 view를 쓴다.

### 영업 회차

POST 필수 start_at/end_at(시차 명시 ISO8601, 종료 > 시작).
선택 status(draft/confirmed/cancelled, 기본 confirmed), is_closed_all(false),
is_public(true), early_end_at(null 또는 시작 < 조기 종료 <= 종료), place_name(null/최대 200),
region_code(null/활성 코드), latitude/longitude(같이 null 또는 유한한 범위 내 좌표).
자정 통과는 실제 날짜를 명시하며 서버가 다음 날을 추정하지 않는다.

확정·비휴무 회차의 유효 구간이 같은 매장 기존 회차와 겹치면 409 SESSION_OVERLAP.
매장별 잠금으로 동시 생성/수정도 직렬화한다. 종료/영업 중 UI 상태는 시각·휴무·
조기 종료에서 계산한다. DB enum에 open/ended 상태를 넣지 않는다.

반환은 id/store_id, 위 필드, ad_selectable, created_at/updated_at.

### 수정 충돌

PATCH에 선택 필드 `expected_updated_at`을 마지막 GET 값으로 보낼 수 있다.
불일치하면 409 VERSION_CONFLICT, 앱은 입력을 보존하고 다시 조회한다. 미제공 시에도
현재 행을 잠가 부분 수정과 교차 필드 검증을 원자적으로 수행한다.
ad_selectable은 기본 선택 조건이다. LLM의 더 엄격한 매장/메뉴/가격/소개/기간 규칙은
광고 입력 구성·공식 검증 단계에서도 확인하며 저장값을 임의로 줄이지 않는다.

## 원본 업로드

```text
POST /owner/stores/{store_id}/source-assets
Authorization: Bearer <actual Supabase JWT>
Idempotency-Key: <new upload key>
Content-Type: image/jpeg

<raw JPEG bytes>
```

multipart·JSON base64·파일 경로/URL·PNG는 받지 않는다. Frontend 변환을 했다면
전송한 JPEG 바이트가 Backend의 원본이다. 같은 키 재시도에는 같은 바이트를 재사용한다.
매번 다시 변환해 다른 JPEG를 보내면 409가 될 수 있다.

<=10MiB, 가로/세로 <=4096, <=12,000,000 pixels. 실제 디코딩·원본 바이트의 SHA-256을
검증하고 변형 없이 보존한다. 디코딩은 event loop 밖에서 상한을 두어 수행하며,
요청 취소 이후에도 실행 중인 decoder의 슬롯을 조기 반환하지 않는다.
전체 원본 송수신도 별도 동시 실행 상한을 적용해 바디 버퍼·R2 대기를 제한한다.

처리: DB pending 예약 커밋 → 동일 불변 키 R2 PUT/인증 GET → 현재 권한 재확인 →
DB completed. R2 HTTP 중 DB 트랜잭션을 잡지 않는다. 중간 실패는 pending으로 남기며
완료 응답을 반환하지 않는다. 응답 불명·동일 키 재요청은 동일 객체를 조회해 대조한다.
예약 만료 시 409 SOURCE_UPLOAD_EXPIRED이며 새 키가 필요하다. 정리 기준은
`supabase/policies/owner-management-sources-candidate.md`에 있다. 자동 삭제는 미구현/비활성이다.

성공 item 필드: id, store_id, state(completed), content_type(image/jpeg), byte_length,
width, height, sha256, created_at, updated_at. R2 key/credential/EXIF/created_by는 제외한다.
사진 표시는 인증 GET `/source-assets/{id}/content`를 사용하며 JWT 헤더를 유지한다.
권한 회수가 다운로드 중 발생하면 회수한 바이트를 사용자에게 반환하지 않는다.

## 광고와 원본·점주 설명 연결

기존 광고 POST에 선택적 source_asset_id(null/UUID)를 추가한다. 동일 매장의 완료·
미폐기 원본만 연결한다. 원본 SHA는 서버 저장값을 사용한다. 다른 원본으로 같은 광고
키를 재사용하면 409다. 원본 ID가 없거나 null인 과거 요청의 fingerprint는 동일하다.

신규 source 바인딩과 stores.description/대표 메뉴 description은 광고 접수와 같은
트랜잭션에서 별도 불변 행으로 보존한다. 기존 schema_version=1 snapshot과 JobView
응답을 바꾸지 않는다. Frontend의 선택 필드 허용 배포 확인 전 새 응답 필드를 넣지 않는다.
신규 mood/promotion 상한은 20/100이며 API OpenAPI의 길이 검증을 따른다.

원본 없는 기존 접수는 읽기·조회 호환을 유지한다. 자동 워커는 원본 연결이 없는
작업을 임의 사진/fixture로 실행하면 안 된다.

워커 인계:

```python
from app.core.management_database import SourceReaderDatabase
from app.services.source_assets import JobSourceReader, prepare_job_input

reader = JobSourceReader(SourceReaderDatabase(source_readonly_pool))
source = await reader.resolve_job_source(store_id, job_id)  # UUID 인자
prepared = prepare_job_input(job_view, source)
```

반환 CompletedJobSource: store_id, job_id, source_asset_id, source_sha256, content_type,
byte_length, width, height, object_key, store_intro, featured_description.
prepare_job_input은 동일 작업/매장을 확인하고 저장한 소개·메뉴 설명을 기존 LLM
store.intro/today.featured.description에 전달한다. 길이 초과는 거절하고 잘라 넣지 않는다.
등록·LLM·Image bridge에는 동일 prepared 값을 연결해야 한다. 기존 고정 native profile
자동 교체나 intake/permit·비용 승인을 이 helper가 수행하는 것은 아니다.

## 오류·기동·외부 준비

오류는 기존 `{error:{code,message,fields}}`, 401/404/409/413/415/422/429/503.
원본 조회의 R2 누락·지문 불일치는 503이며 자동 PUT 수선이나 성공 위장은 하지 않는다.

새 runtime: `app.owner_management_dev:create_app --factory` (uvicorn entrypoint).
MANAGEMENT_DATABASE_URL은 신규 관리 LOGIN, OWNER_SOURCE_DATABASE_URL은 별도 워커 읽기
LOGIN. 같은 기존 DB CA/JWT 설정을 사용하되 실제 비밀값은 Infra가 공급한다.

OWNER_SOURCE_STORAGE_FACTORY는 검토한 비공개 Python `module:function`으로 지정하며
async context manager인 R2PrivateStore를 반환해야 한다. 이 factory가 새 단일 원본 키에
대한 실제 임시 자격증명 발급기를 연결한다. 기존 썸네일 읽기 issuer를 업로드로 재사용하지 않는다.
OWNER_SOURCE_RESERVATION_SECONDS(1..86400)는 명시 설정. 미구성 시 업로드는 503이다.
JPEG 디코더/사진 동시 실행 설정은 기본 1, 최대 4. 업로드 원본은 Put/Get, 완료 원본의
워커·조회는 Get만 발급하도록 Infra 정책과 연결한다. 실제 생성·비용 한도는 별도 승인이다.

Gateway: 새 owner 상세/쓰기/원본 경로·메서드, 원본 업로드 바디 10MiB와 검증된 JWT 전달.
공개 categories/regions는 public-read upstream. #113 기본 GET과 결과 API는 유지한다.

공유 DB Migration/계정·실제 R2 발급기·Gateway·Frontend 실기기 적용은 아직 미실행이다.
최초 점주·추가 매장 등록/권한은 #99/#100, 자동 워커·SNS는 담당자별 후속 연결이다.
