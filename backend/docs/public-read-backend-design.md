# 공개 조회·지역 계층·이미지 전달 Backend 상세안

- 상태: **Draft / Backend 작성안 / 관련 담당자 세부 리뷰 필요**, 2026-11-30.
- 적용 범위: 첫 공개 조회와 매장 대표 썸네일. 실제 Router·Schema·SQL·Migration·RLS·R2·인프라 설정은 생성/적용하지 않았다.
- 기존 협의와 근거: [협의안 8~10절](frontend-integration-proposal.md), [Frontend C2~C6](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7272909091), [Image C1~C3](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7272564645), [Infra C1~C6·B단계](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7273794552).
- Backend 책임: 아래 DTO 제약·데이터/권한·동시성·오류/복구 상세안 작성과 검증 계획. 타팀 답변 대기로 넘기지 않는다.
- 새 경로·필드·수치·논리 테이블/역할 이름은 **구현 전 검토할 Backend 후보**다. 기존 방향 동의를 세부안 전체 승인으로 확대하지 않는다.

## 1. 수용한 방향과 변경 기준

| 항목 | 이번 Backend 답변·설계 기준 |
|---|---|
| 지역 C4 | Frontend의 시·도 → 시·군·구, 시·도 선택 시 하위 포함, 시·군·구 선택 시 정확 일치를 수용. 부모 코드와 level을 선택지에 제공 |
| 위치 선택 | 현재 영업 회차 → 다음 확정 회차 → 기본 활동 지역 중 한 곳. 지역 계층 필터는 그 선택 결과에만 적용. 미선택 회차의 지역/좌표를 섞지 않음 |
| 모델 C5 | 매장당 차량 1대·동시에 유효한 한 회차. 차량 별도 테이블·다중 동시 영업은 MVP에 추가하지 않음 |
| 이미지 C1/C2 | Image 검증 산출물을 Backend가 회수/검증해 비공개 R2에 저장. 공개 자격을 확인하는 Backend HTTPS 중계, 초기 CDN 캐시 우회 수용 |
| 정리 C3 | Backend의 참조/삭제 판정과 삭제 중 재참조 차단, Infra의 확정 대상 삭제/결과 보고, Image의 자체 임시 파일 정리 분담 수용 |
| 조회 C6 | q 100 code point, 필터 AND, open_now 생략/false=필터 없음, 20/100, cursor 초기 2048자/10분. 키 교체 시 기존 cursor 무효화와 조건을 유지한 첫 페이지 재조회 |

기존 협의안과 이 문서가 다르면 지역 계층 변경과 아래 상세 제안이 최신 Backend 검토안이다.
공통 파일 반영은 별도 범위 보고·관련 리뷰 후 진행한다. OAuth·사업자 검증·매장 권한 자동 부여·관리자 정책을 새로 확정하지 않는다.

## 2. 공개 API·DTO와 입력 제약

### 2.1 경로·공통 규칙

| GET 경로 후보 | 성공 body·동작 | 인증 |
|---|---|---|
| /stores | {items, next_cursor}. 목록·검색·필터·정렬 | 비로그인 |
| /stores/{store_id} | {item}. 공개 매장 상세 | 비로그인 |
| /stores/{store_id}/menus | {items, next_cursor}. 공개/판매 가능 메뉴, 품절 포함 | 비로그인 |
| /stores/{store_id}/sessions | {items, next_cursor}. 기간과 겹치는 공개 확정 회차 | 비로그인 |
| /store-filter-options | {catalog_version, categories, regions}. 지역 직접 하위 선택지 | 비로그인 |
| /stores/{store_id}/thumbnails/{asset_id} | 공개 가능한 현재 버전의 이미지 바이트. 이미지가 아니면 JSON 오류 | 비로그인, 서버의 공개 자격 검사 필수 |

마지막 경로는 C2 중계를 구체화한 **새 후보**다. 버전 prefix와 실제 공개 origin은 공통 명세/Infra 검토 후 결정한다.
모든 JSON 키는 snake_case, 명시한 nullable 키도 생략하지 않는다. UUID는 소문자 표준 문자열이다.
시각은 timezone 포함 ISO 8601, 응답 UTC(Z), 표시 기준 Asia/Seoul이다. 내부 행/파일/토큰을 그대로 직렬화하지 않는다.
JSON·이미지·오류 응답은 MVP에서 Cache-Control: no-store를 제안하고 공유 캐시를 우회한다. 캐시 확장은 측정 후 별도 검토한다.

### 2.2 요청 파라미터

| 범위 | 입력·정규화·거부 조건 |
|---|---|
| 목록 | q: 앞뒤 공백 제거 후 0~100 Unicode code point, 빈 값은 필터 없음. 매장명 OR 공개 메뉴명 부분 일치. %, _는 리터럴로 취급. 다른 필터와 AND |
| 목록 | category/region: 활성 카탈로그 code 한 개. 알 수 없거나 폐기된 code는 INVALID_QUERY. 전체는 파라미터 생략 |
| 목록 | open_now: 문자열 true/false만 허용. true만 영업 중 제한, 생략/false는 필터 없음. 빈 값/0/1 등 암묵 변환 금지 |
| 목록 | latitude/longitude: 둘 다 생략 또는 둘 다 유한 수치, 위도 -90~90/경도 -180~180. 거리순에는 필수. NaN/Infinity·한쪽 입력 거부 |
| 목록 | sort: newest(기본)/distance. 반경 필터는 이번 범위 밖 |
| 목록·메뉴·회차 | limit: 십진 정수 1~100, 기본 20. cursor: 비어 있지 않은 opaque 문자열 최대 2048자. 중복 query·미지원 파라미터 거부 |
| 회차 | from/to 함께 지정. timezone 필수, from < to, 최대 31×24시간. 미입력은 요청일의 한국 00:00부터 7일. [from,to)와 겹치는 회차 |
| 선택지 | region_parent 생략이면 활성 시·도, 지정하면 그 시·도의 활성 시·군·구. leaf code를 부모로 지정하면 입력 오류. categories는 매 응답에 전체 활성 항목 |

GET 입력 오류는 400, UUID 형식 오류도 400이다. 정상 UUID의 없거나 비공개인 부모 매장은 하위 경로까지 동일 404다.
부모 공개 여부는 cursor 검증보다 먼저 확인해 비공개 객체의 존재를 추가로 노출하지 않는다.
일정 기본 기간은 첫 페이지에서 확정해 cursor에 결합하고, 다음 페이지가 자정을 넘어도 같은 기간을 사용한다.

### 2.3 DTO 필드 사전

아래 길이·가격·선택지 상한은 **새 Backend 제안값**이며 DB/Frontend 리뷰 후 공통 명세에 반영한다.
문자열 길이는 Unicode code point, 일반 문자열은 NFC 정규화·앞뒤 공백 제거를 제안한다. 식별 code는 ASCII이며 변환하지 않는다.

| 타입 | 필드·제약·의미 |
|---|---|
| Category | code: 1~64자, [a-z0-9][a-z0-9_-]*. name: 1~100자 한글 표시명 |
| RegionRef | code/name: Category와 같은 길이 규칙. 표시 위치/회차에서 사용하는 최소 참조 |
| RegionOption | RegionRef + parent_code: code 또는 null, level: sido/sigungu. 시·도는 parent_code=null, 시·군·구는 실제 시·도 FK |
| DisplayLocation | source: current_session/next_session/base_region, region: RegionRef 또는 null, place_name: 1~200자 또는 null, latitude/longitude: 수치 쌍 또는 둘 다 null. base_region은 좌표 null |
| StoreSummary | id: UUID, name: 1~100자, category: Category 필수, thumbnail_url: HTTPS URL 또는 null, is_open: true/false/null, display_location: 객체 또는 null, distance_m: 0 이상 정수 또는 null |
| StoreDetail | StoreSummary + description: 1~2000자 또는 null, current_session/next_session: Session 또는 null |
| Menu | id/store_id: UUID, name: 1~100자, price: 0~100000000 정수 또는 null, currency: KRW, is_sold_out: boolean. 0=무료, null=가격 정보 없음 |
| Session | id/store_id: UUID, start_at/end_at: UTC ISO 8601, end_at > start_at, region: RegionRef 또는 null, place_name: 1~200자 또는 null, latitude/longitude: 유한 수치 쌍 또는 둘 다 null. end_at은 유효 조기 종료 시각 반영 |
| 목록 envelope | items: 배열, next_cursor: 문자열 또는 null. 목록 카드에 메뉴/가격 요약·평점/리뷰·개인 찜 상태는 없음 |
| 선택지 envelope | catalog_version: 1~64자 불변 버전 식별자, categories: 배열, regions: 요청한 단계의 RegionOption 배열. 반환 상한 500항목·전체 256KiB 후보, 절대 조용히 자르지 않음 |

price는 bool/실수/문자열로 응답하지 않는다. 카탈로그 메뉴명 길이와 LLM의 광고 입력 길이는 별개이며
LLM 전달 시 별도 계약 검증이 필요하다. 100자 카탈로그 이름을 임의로 잘라 LLM에 보내지 않는다.
공개 DTO에는 사업자번호·대표자명·사용자 ID·권한 관계·내부 객체 키·검수/관리 사유·비공개 원본 URL을 넣지 않는다.

초기 카테고리 코드안은 korean=한식, snack=분식, dessert=디저트, beverage=음료다.
지역은 서버가 관리하는 불변 code와 명시적인 부모 FK로 매핑한다. 실제 전체 시·도/시·군·구 코드 목록·원천/갱신 검증은
Backend가 준비할 가상 Seed/카탈로그 작업이며, 아래 example 코드를 실제 행정 코드로 등록하지 않는다.
선택지 상한 초과·카탈로그 불일치·저장값이 DTO 제약을 위반하면 정상 빈 배열로 숨기지 않고 503으로 처리한다.

```json
{
  "catalog_version": "example-v1",
  "categories": [{"code": "snack", "name": "분식"}],
  "regions": [
    {"code": "example-sigungu-a", "name": "예시 구", "parent_code": "example-sido-a", "level": "sigungu"}
  ]
}
```

위는 region_parent=example-sido-a 요청의 가상 응답이다. 응답 항목의 parent_code로 부모를 찾고 code 접두사로 계층을 추정하지 않는다.

### 2.4 오류·정렬·cursor

| HTTP | code 후보 | 의미 |
|---|---|---|
| 400 | INVALID_QUERY | 입력 형식/범위/카탈로그/파라미터 오류 |
| 400 | INVALID_CURSOR | 서명·버전·만료·조건·카탈로그 버전·키 회전 불일치. 기존 조건 유지 후 첫 페이지 재조회 |
| 404 | STORE_NOT_FOUND | 없는/비공개/삭제된 매장의 단건·메뉴·회차 조회. 이미지 중계는 아래 IMAGE_NOT_FOUND로 통일 |
| 404 | IMAGE_NOT_FOUND | 없는/미승인/철회/다른 매장/현재 참조가 아닌 이미지. 원인을 구분해 노출하지 않음 |
| 503 | SERVICE_UNAVAILABLE | DB·카탈로그·검증/저장소 장애. 이미지 바이트 대신 오류 body |
| 500 | INTERNAL_ERROR | 예상하지 못한 내부 오류. 비밀값·원문 예외 미노출 |

JSON 오류는 {error:{code,message,fields}}이고 fields는 알려진 입력 필드 이름의 배열, 해당 없으면 []다.
네트워크 오류는 서버 code를 조작해 만들지 않는다. 보호 API의 401/403·인증 장애 변환은 별도 계약이다.
이미지 오류를 기본 이미지 200으로 바꾸지 않는다. 앱이 thumbnail_url=null 또는 로딩 실패 때 대체 표시한다.

정렬은 newest=(created_at DESC,id DESC), distance=(알려진 거리 우선,distance_m ASC,id ASC),
메뉴=(display_order ASC,id ASC), 회차=(start_at ASC,id ASC)로 제안한다. distance_m은 같은 계산 결과를 반올림해 응답·정렬·cursor에 사용한다.
기준 좌표와 선택된 회차의 좌표가 있을 때만 구면 거리 계산을 제안하며 확장/공간 인덱스 설치는 이번에 하지 않는다.
미상 거리는 마지막의 별도 그룹에서 id ASC로 페이지를 잇는다. 첫 MVP는 live page이며 중복/누락 가능성을 고정 snapshot으로 보장하지 않는다.

cursor 상세 후보: HMAC-SHA-256으로 v·환경/키 버전·endpoint/store_id·정규화 조건 digest·정렬 마지막 키·
첫 발급 시각/고정 만료·회차의 확정 조회 기간·catalog_version을 결합한다. 서명된 payload도 타입/길이를 다시 검사한다.
SQL·권한·원문 검색어·사용자 좌표·객체 키를 넣지 않는다. HMAC은 암호화가 아니므로 비밀 데이터 운반에 사용하지 않는다.
다음 페이지는 첫 발급+600초 만료를 유지한다. now >= expires_at이면 무효다. limit/좌표/지역 scope 등 조건 변경도 무효다.
키는 JWT와 분리하고 환경별로 달리 공급, 같은 환경 인스턴스는 같은 버전을 사용한다. MVP 회전은 이전 버전 즉시 무효화를 제안한다.
원문 cursor/좌표/query는 접근 로그에서도 제외하도록 Infra와 설정을 대조한다. 로그에는 안전한 요청/작업 식별자와 결과 분류만 남긴다.

## 3. 지역 계층·영업·공개 조회 계산

### 3.1 지역 필터의 정확한 의미

요청의 now를 한 번 정하고 공개 대상 회차를 계산한 후 표시 위치를 선택한다. **위치 선택과 지역 계층 확장을 분리**한다.

1. 실제 영업 중인 확정 회차가 하나면 현재 위치. 아니면 취소/전체 휴무를 제외한 가장 이른 미래 확정 회차의 위치.
2. 사용할 회차가 없으면 기본 활동 지역. 선택 회차의 위치가 미정이라고 기본/다음 위치로 덮지 않는다.
3. 시·도 필터는 그 code와 소속 시·군·구 code에 일치하는 선택 위치를 포함한다. 시·군·구 필터는 그 code만 포함한다.
4. 기본 지역이 시·도 수준이면 해당 시·도에는 포함, 특정 시·군·구에는 제외. null 지역은 지역 필터가 있으면 제외.
5. 좌표 없는 선택 위치의 거리는 null. 지역 필터 확장은 거리 계산 좌표를 변경하지 않는다.

| 가상 선택 위치/일정 | 검색 조건 | 결과 |
|---|---|---|
| 현재 A시·도/A구, 다음 B시·도/B구 | A시·도 또는 A구 | 포함 |
| 같은 일정 | B시·도 또는 B구 | 제외, 다음 회차를 OR 검색하지 않음 |
| 현재 A구, 같은 시·도 내 다음 다른 구 | A시·도 | 포함하되 표시 위치/거리는 현재 A구 기준 |
| 기본 활동 지역 A시·도만 등록 | A시·도 / A구 | 시·도에는 포함 / 구에는 제외 |
| 현재 회차 장소/지역/좌표 전부 미정 | 지역 생략 / 특정 지역 | 다른 필터 조건에 따라 표시 위치 null / 지역 검색에서는 제외 |

지역 카탈로그는 sido→sigungu 두 단계, level/parent FK·순환/고아/중복 code 검증을 요구한다.
비활성 부모 아래 활성 자식을 제공하지 않는다. 부모/자식 변경은 catalog_version 변경이며 관련 cursor도 무효화한다.
매장 결과에서 지역 선택지를 추출하지 않는다. 전체 목록이 비어도 카탈로그 API는 활성 선택지를 제공한다.

### 3.2 영업·메뉴·하위 리소스

영업 구간은 start_at <= now < effective_end_at. 취소·전체 휴무를 먼저 적용하고 조기 종료는 예정 종료를 넘지 않는다.
유효 회차 중복은 데이터 결함으로 is_open/current_session/display_location/distance_m을 null로 두고 내부 정정 대상으로 기록한다.
등록된 공개 일정 자체가 없으면 is_open=null, 미래/종료/취소/휴무 정보만 있으면 false다. 한 기간의 items=[]와 구분한다.
current_session은 실제 영업 중일 때만, next_session은 기간 조회의 첫 페이지와 무관하게 다음 확정 회차를 별도로 선택한다.
부모 공개 여부·메뉴 판매/공개/삭제 조건은 매 페이지 다시 확인한다. 품절 메뉴는 검색/목록에 남기되 is_sold_out=true다.
메뉴명 검색은 조건을 만족하는 메뉴의 존재 여부로 매장 한 번만 반환한다. 카테고리/지역/영업 필터와 AND다.
회차 목록은 공개 확정·취소 아님·전체 휴무 아님과 기간 겹침 조건을 적용한다. 조기 종료 시 effective_end_at으로 겹침 판단한다.
DB/RLS 장애를 false/null/빈 배열로 바꾸지 않는다. 삭제/비공개 부모의 하위 조회는 자식 존재 여부와 무관하게 404다.

## 4. 논리 ERD·제약·인덱스

업무 테이블은 아직 없으며 아래는 물리 Schema 작성 전의 Backend 모델안이다. 이름은 [기존 협의안](frontend-integration-proposal.md)의 후보를 구체화했다.

```mermaid
erDiagram
    CATEGORIES ||--o{ STORES : classifies
    REGIONS o|--o{ REGIONS : parent
    REGIONS o|--o{ STORES : base_region
    STORES ||--o{ MENUS : owns
    STORES ||--o{ OPERATING_SESSIONS : schedules
    REGIONS o|--o{ OPERATING_SESSIONS : location
    OPERATING_SESSIONS ||--o| SESSION_OVERRIDES : overrides
    STORES ||--o{ STORE_MEMBERSHIPS : authorizes
    AUTH_USERS ||--o{ STORE_MEMBERSHIPS : identifies
    STORES ||--o{ IMAGE_ASSETS : owns
    IMAGE_ASSETS ||--o{ IMAGE_CLEANUP_JOBS : deletes
```

| 논리 테이블 | 주요 타입·필수/null·제약 |
|---|---|
| categories | code PK(text<=64), name 필수, active boolean, display_order int>=0. 초기 4개 코드안은 2.3절. code 재사용 금지 |
| regions | code PK, name, level 필수, parent_code nullable FK→regions. sido는 null, sigungu는 sido 부모 한 개. active/display_order. 부모/이름 변경도 버전 관리 |
| catalog_metadata | 단일 활성 catalog_version·변경 시각. 변경된 전체 카탈로그와 같은 transaction으로 전환. 선택지/필터/cursor가 같은 버전 사용 |
| stores | id UUID PK, category_code 필수 FK, name 필수, description/base_region_code nullable, visibility(draft/public/private), public_eligible boolean, thumbnail_asset_id nullable, publication_revision bigint>=0, created_at/updated_at, deleted_at nullable |
| menus | id UUID PK, store_id 필수 FK, name 필수, price nullable int(0~100000000), currency=KRW, is_public/is_selling/is_sold_out boolean, display_order int>=0, deleted_at nullable. 매장 이동 금지 |
| operating_sessions | id UUID PK, store_id FK, region_code/place_name/latitude/longitude nullable, start_at/scheduled_end_at timestamptz 필수·유한·종료>시작, status(draft/confirmed/cancelled), is_public, deleted_at nullable. 좌표 쌍/범위 제약 |
| session_overrides | session_id PK/FK, kind(closed_all/early_end), early_end_at nullable, updated_at. closed_all이면 시각 null, early_end면 start < early_end <= scheduled_end. 부모 수정 시에도 재검증 |
| store_memberships | (store_id,user_id) PK/FK→stores/auth.users, role·active/revoked_at. 권한 부여/회수는 시스템 작업, 점주 입력으로 자신/타인 권한 승격 금지 |
| image_assets | id UUID PK=불변 자산 버전, store_id FK, kind(original/store_thumbnail/ad), source_job_ref, object_key unique(비공개), sha256(64 hex), content_type, byte_size/width/height, upload_status(pending/stored/failed), publication_status(draft/approved/revoked), lifecycle(active/delete_pending/deleted), version_counter·시각 |
| image_cleanup_jobs | id UUID PK, asset_id FK, delete_generation, 확정 object_key/sha256, status(pending/running/retry/succeeded/held), attempt_count>=0, next_attempt_at/시각·안전한 오류 분류. (asset_id,delete_generation) unique |

상태 이름은 내부 논리 후보이며 Image 011-C/011-E 상태나 공통 작업 enum을 복제/확정하는 것이 아니다.
사업자 비공개 데이터·검증/복호화 정보는 이 공개 모델과 분리한다. 대표자명·등록증 원본 컬럼을 추가하지 않는다.
차량 별도 테이블은 첫 모델에 없다. 사업자 다중 매장·중복 정책을 임의 UNIQUE로 강제하지 않는다.

추가 불변식:

- stores의 thumbnail_asset_id는 같은 store_id의 store_thumbnail만 참조한다. (store_id,asset_id) 복합 참조와 전환 시 kind/상태 검사로 교차 매장·원본 참조 차단.
- is_open·distance_m·current/next 위치는 읽기 계산값이며 DB에 별도 boolean/문자열 거리로 중복 저장하지 않는다.
- 취소/삭제가 아닌 확정 회차의 **예정 [start,scheduled_end)** 중복을 DB에서 차단하는 안이다. 인접 종료=시작은 허용, 조기 종료만으로 겹치는 새 일정을 자동 허용하지 않는다.
- 회차 겹침의 DB 보장 우선 후보는 store_id+시간 range 배타 제약. 필요한 btree_gist 확장/권한은 Migration 리뷰에서 확인하며 지금 설치하지 않는다. 적용 불가 시 모든 쓰기에 DB 수준 잠금/직렬화 대안을 검증한 뒤 채택하며 단순 사전 SELECT만으로 대체하지 않는다. [PostgreSQL range 제약](https://www.postgresql.org/docs/current/rangetypes.html#RANGETYPES-CONSTRAINT)
- 공개 전환·참조 변경·삭제 중 상태 전환은 조건부 갱신과 같은 잠금 순서로 보호한다. 부모/자식 store_id·소유 관계는 일반 UPDATE로 이동시키지 않는다.
- 서비스 삭제는 우선 deleted_at/공개 중단. 물리 삭제는 보관 정책 확정 후 별도 작업, FK는 기본 RESTRICT를 제안한다. 무조건 CASCADE로 자산/이력/권한을 지우지 않는다.

| 조회 | 인덱스 후보·검증 |
|---|---|
| 최신 매장 | 공개/미삭제 조건의 (created_at DESC,id DESC), category_code/base_region_code 경로 별 조회 계획 |
| 지역 선택지 | (parent_code,active,display_order,code), 카탈로그 FK 인덱스 |
| 메뉴/검색 | (store_id,display_order,id), 공개/판매/미삭제 조건. 부분 일치 성능을 측정한 뒤 별도 검색 확장 검토 |
| 현재/다음 회차 | (store_id,status,start_at,id), region_code FK. 예정 구간 중복은 배타 제약과 함께 검증 |
| 소유권/자산/정리 | memberships(user_id,store_id), image_assets(store_id,lifecycle,publication_status), cleanup(status,next_attempt_at,id) |

거리 정렬 인덱스·검색 확장의 성능을 아직 주장하지 않는다. 가상 규모별 EXPLAIN/실측으로 N+1·무제한 조회를 확인하고 필요한 도입만 별도 제안한다.

## 5. DB 역할·컬럼 권한·RLS 상세안

### 5.1 접속 역할과 노출 경계

현재 app/core/database.py의 SELECT 1용 읽기 전용 풀을 사용자 권한 계층으로 재해석하지 않는다.
아래 역할/분리 풀은 후속 구현안이며 현재 DATABASE_URL이나 Supabase 설정을 바꾸지 않는다.

| 역할 후보 | 허용 범위 | 금지·분리 조건 |
|---|---|---|
| quokka_public_reader | 공개 매장·카탈로그·공개 메뉴/영업 계산·현재 썸네일 적격 여부에 필요한 최소 컬럼 SELECT, 읽기 전용 transaction | 로그인 없이 Backend가 사용하는 서버 DB 역할. DML·권한 관계·사업자 정보·object_key·원본/정리 이력 접근 금지 |
| quokka_public_image_reader | 중계 자격을 만족하는 현재 썸네일의 정확한 저장 참조·해시·형식·크기 SELECT | Backend 내부 조회 전용. 외부 클라이언트/Data API에 부여 금지, 비공개/원본/다른 매장·철회 자산 조회 금지 |
| quokka_owner_request | 후속 보호 API의 검증된 사용자 문맥·활성 매장 membership에 따른 허용 작업 | JWT 검증·매장 인가·RLS 함께 적용. membership/공개 자격/검수·삭제 상태·내부 키 직접 변경 금지 |
| quokka_asset_system | 인증된 작업의 자산 검증/저장 상태·공개 참조·정리 ticket·결과 갱신 | 특정 테이블/명령만 허용하는 별도 시스템 역할·자격증명. 사업자 데이터나 전역 권한 없음. 사용자 요청에 자격증명/임의 명령을 전달하지 않음 |
| migration_owner | 후속 Migration의 DDL/정책 소유 | 런타임 접속에 사용하지 않음. Infra는 환경별 실행 역할 자격증명 공급·속성/상속 검증 |

런타임 역할은 테이블 소유자·superuser·BYPASSRLS가 아니어야 한다. PUBLIC/default grants·역할 상속·SET ROLE 가능
대상을 감사하고 허용 컬럼별 SELECT만 부여한다. 읽기 전용 transaction만으로 컬럼/RLS 보호가 끝났다고 하지 않는다.
업무 DB 연결의 초기 검사에서 기대 역할/권한이 다르면 해당 경로를 열지 않으며 기존 고권한 접속으로 fallback하지 않는다.
업무 원본 테이블은 Supabase Data API의 노출 Schema 밖에 두는 안을 우선한다. anon/authenticated에 직접 grants를 추가하지 않는다.
서버의 비로그인 공개 조회와 Supabase anon 역할은 다른 경로다. 현재 프로젝트의 노출 Schema/서버 버전은 Infra와 실제 확인해야 한다.

### 5.2 행 조건과 응답 투영

아래는 정책의 **논리 조건**이며 실행 SQL이 아니다. 명령·대상 역할을 명시하고 조건 누락 시 거부한다.

| 대상 | 공개 조회 역할의 SELECT 행 조건 | 읽을 수 없는 컬럼/동작 |
|---|---|---|
| categories/regions/catalog_metadata | 활성 항목/활성 버전, 부모 활성·계층 정합 | 변경/폐기 원문 이력·DML |
| stores | visibility=public AND public_eligible=true AND deleted_at IS NULL | 권한/심사 원문·Auth/사업자 식별자·관리 메모. 공개에 필요한 필드와 불투명 썸네일 asset_id만 읽음 |
| menus | 공개 부모 매장 AND is_public AND is_selling AND deleted_at IS NULL | 비공개/중지/삭제 메뉴. is_sold_out은 차단 조건이 아님 |
| operating_sessions | 공개 부모 매장 AND is_public AND 미삭제 AND status가 confirmed/cancelled | 초안/비공개 회차·취소 사유·작성자. 취소 행의 최소 상태/시각은 '일정 정보 있음/영업 아님' 계산에만 사용하고 공개 일정 API에서 제외 |
| session_overrides | 공개 역할이 볼 수 있는 부모 회차 | closed_all/early_end_at 등 판단 컬럼만. 변경자·관리 사유 제외 |
| image_assets | 두 공개 조회 역할 모두 아래 공개 중계 조건을 전부 만족하는 현재 store_thumbnail만. public_reader는 id/store_id만 조회해 URL 적격 여부를 판정하고 image_reader에만 key/해시/크기/형식을 추가 허용 | 원본·광고·미승인/철회/삭제 중 자산. 내부 key/해시는 image_reader 내부 경계에서만 사용 |
| store_memberships/비공개 사업자/정리 이력 | 공개 역할 접근 없음 | 테이블/컬럼 권한 자체 거부, 공개용 우회 함수도 없음 |

공개용 DB 역할이 최소 상태 컬럼을 계산에 읽는 것과 공개 API가 그 행을 반환하는 것은 다르다.
예를 들어 취소 회차는 영업 판단 자료일 수 있지만 sessions 응답/next_session에는 포함하지 않는다.
thumbnail_url은 stores의 참조 UUID 존재만으로 만들지 않고 image_assets의 적격 행과 결합해 만든다.
적격 행이 없으면 null이다. 자산 정책에서 참조하는 stores의 공개 정책은 다시 image_assets를 조회하지 않아 재귀하지 않는다.
image_reader에는 이 부모/현재 참조 판정에 필요한 stores 최소 컬럼 SELECT도 부여하되 public_reader가 image_reader 권한을 상속할 수 없게 한다.
일반 DTO 응답은 명시 컬럼 투영 후 타입 검증한다. SELECT *·임의 필드 선택·DB 객체 직접 직렬화를 금지한다.
부모 공개 확인부터 목록/상태 계산까지 짧은 읽기 전용 REPEATABLE READ transaction을 사용하는 후보로 한 요청 snapshot을 맞춘다.
요청/페이지를 넘어 transaction·긍정 자격 결과를 캐시하지 않는다. 이는 페이지별 live 조회를 고정 결과 목록으로 바꾸는 의미가 아니다.

점주 역할의 후속 조건은 검증된 sub가 non-null이고 해당 store_id의 활성 membership이 있을 때다.
SELECT/DELETE의 USING과 INSERT/UPDATE의 WITH CHECK를 모두 설계한다. UPDATE의 store_id/소유 관계 이동은 막는다.
membership의 자기 행 조회 조건은 사용자 비교만 사용해 stores 정책과 재귀하지 않게 하며, membership 쓰기는 시스템 작업으로 분리한다.
전체 관리 권한 회수 시 공개 적격 처리와 기존 참조 접근은 같은 권한 변경 transaction에서 반영하는 보안안을 제안한다.
권한 회수 후 공개 유지 여부라는 제품 정책을 자동 확정하지 않고, 설계 검토 전에는 공개 허용을 확대하지 않는다.

직접 DB 접속의 owner transaction에서는 **검증한 JWT의 sub만** 매개변수로 사용자 문맥에 설정하고
transaction 종료 시 폐기한다. 클라이언트 body의 user_id/role·미검증 claims를 사용하지 않는다. 빠진/잘못된 문맥은 거부한다.
풀 재사용·취소·예외 후 문맥 누수가 없는지 A→B→익명 순서로 확인한다. public 역할은 owner 역할로 전환할 수 없어야 한다.

PostgreSQL의 RLS는 행 조건이며 테이블 소유자·BYPASSRLS 우회와 별도로 grants를 확인해야 한다.
소유자 실행 View/SECURITY DEFINER로 우회하지 않도록 기본안은 명시 컬럼 SELECT다.
View가 필요해지면 실제 지원 버전의 security_invoker와 호출자 grants/RLS를 별도 검증한다.
이 근거는 [PostgreSQL RLS](https://www.postgresql.org/docs/current/ddl-rowsecurity.html),
[CREATE VIEW](https://www.postgresql.org/docs/current/sql-createview.html),
[Supabase RLS/View 지침](https://supabase.com/docs/guides/database/postgres/row-level-security)을 참조한다.

### 5.3 필수 실제 DB 검증

테스트 Schema의 실제 역할로 current_user·소유자·우회 속성·상속/grants·노출 Schema를 먼저 확인한다.
Backend는 정책/검증을 작성하고 Infra는 실제 역할과 자격증명 공급·운영 제약을 검토한다.
Mock에서 404가 나오는 것만으로 RLS가 검증됐다고 보고하지 않는다. 실제 DB 적용/실행은 이번 작업에 포함하지 않는다.

| 주체/사례 | 기대 결과 |
|---|---|
| public_reader → 공개 A/비공개 B | A 허용, B 행 없음. B의 메뉴/회차/썸네일도 미노출 |
| public_reader → 사업자·membership·object_key·DML | 컬럼/테이블 권한 거부. 허용 행이 있다고 비공개 컬럼을 읽을 수 없어야 함 |
| owner A → A/B 데이터·store_id 변경 | A의 허용 작업만 통과, B 접근·A 객체의 B 이동·권한 승격 거부 |
| 문맥 없음/위조·만료 JWT·연결 재사용/취소 | 보호 경로 거부, A 문맥이 다음 요청에 남지 않음 |
| image_reader → 현재 공개 버전/원본/철회/불일치 | 공개 현재 버전만 내부 참조 허용, 나머지 거부 |
| runtime → 다른 역할/함수/View | 예상하지 않은 상속·SET ROLE·소유자/SECURITY DEFINER 경유 권한 상승 없음 |

## 6. 이미지 회수·검증·공개 중계·철회

### 6.1 내부 회수와 버전 확정

1. Backend가 가진 작업→매장 매핑으로 Image 작업 ID를 고른다. 사용자 입력 외부 URL/로컬 경로/임의 객체 key를 회수 대상으로 사용하지 않는다.
2. 허용한 내부 origin의 GET /internal/image-jobs/{job_id}/artifact만 서비스 인증으로 호출한다. 리다이렉트 금지, TLS/신뢰 경로·응답 상한·종료/취소 시 자원 해제 검증. Image의 현재 개발용 인증을 운영 인증 완료로 해석하지 않는다.
3. Image의 SHA-256 검증과 별도로 Backend가 형식·실제 바이트 수·해시·매장/작업/개정 소속을 대조한다. MIME 선언이나 파일명만 신뢰하지 않는다.
4. 새로운 불변 asset_id/object_key로 비공개 R2에 저장하고 실제 저장 크기/해시를 대조한 뒤 upload_status=stored로 확정한다. 기존 key 덮어쓰기 금지, 응답 유실 시 동일 작업/개정·key·해시를 대조해 재사용/복구/충돌을 구분한다.
5. 품질 성공과 공개 승인은 별개다. Image의 publish_approved=false를 true로 가정하지 않는다. Backend가 권한·매장 소속·점주 공개 선택·자산 공개 적격을 확인한다.
6. 현재 publication_revision과 일치하는 요청만 참조를 전환한다. 새 이미지 처리 중 다른 공개 선택/철회가 있었다면 늦은 결과로 이전 상태를 되돌리지 않는다.

문구만 변경되고 현재 썸네일의 바이트/공개 자격이 그대로라면 해시·소속을 대조해 기존 버전을 유지한다.
철회된 자산을 해시가 같다는 이유로 재사용하지 않는다. 재공개는 새 버전 식별자를 사용한다.
object_key는 서버가 만든 불변 UUID/개정 경로로 구성하고 사용자 파일명·사업자번호·토큰을 포함하지 않는다.

썸네일 규격 **새 제안값**: JPEG/PNG 정적 이미지, 0 < byte_size <= 1048576(1MiB),
가로/세로 각각 1~2048·총 4194304픽셀 이하. 손상·애니메이션·SVG/실행 포맷·지나친 디코딩 자원은 거부한다.
형식/해상도/상한은 Image 품질·Frontend 표시 리뷰가 필요하다. 원본/AI 광고에 이 썸네일 제한을 일괄 적용하지 않는다.
EXIF 등 메타데이터 제거·리사이즈/Rendering은 Image 산출물 계약으로 검토하고 Backend가 별도 생성 파이프라인을 중복 구현하지 않는다.
회수/저장 호출 timeout 후보는 연결 3초·전체 15초, 자동 무조건 재시도 없음이다. 실제 데이터/부하로 검증 전 운영 보장값이 아니다.

### 6.2 공개 URL과 요청 처리

후보 URL은 Backend의 HTTPS origin + /stores/{store_id}/thumbnails/{asset_id}다.
asset_id는 불변 버전 UUID이며 object_key·R2 서명 URL·작업 ID를 담지 않는다. React Native Image에서 별도 로그인 토큰 없이 GET 가능해야 한다.
공개 origin은 검증한 서버 설정으로 만들고 요청의 Host/프록시 헤더를 그대로 반사해 URL을 발급하지 않는다.
이미지 바이트가 바뀌면 새 asset_id/URL, 바이트·공개 자격이 같으면 기존 URL 유지. 철회된 버전의 URL을 재활성화하지 않고 재공개는 새 버전 식별자를 발급하는 안이다.

공개 자격은 매 요청마다 다음을 모두 검사한다.

```text
store: public AND public_eligible AND not deleted
asset: same store AND kind=store_thumbnail AND upload=stored
       AND publication=approved AND lifecycle=active
reference: store.thumbnail_asset_id = asset.id
```

검사 후 정해진 private object만 회수하고 1MiB 범위에서 길이·SHA-256을 확인한 뒤 이미지 응답을 시작하는 MVP안을 제안한다.
이미지 응답의 Content-Type/Content-Length는 검증값으로 생성, X-Content-Type-Options: nosniff와 Cache-Control: no-store 적용.
부분 응답/Range 최적화·304·리다이렉트는 초기안에서 사용하지 않는다. 조건부 요청에도 먼저 자격을 확인하고 기본은 전체 200 응답이다.
DB/저장소 장애·해시 불일치는 이미지 200으로 숨기지 않는다. 없는/철회/비공개·다른 매장 참조는 동일 IMAGE_NOT_FOUND 404다.
Infra는 이미지/공개 JSON/오류 경로의 CDN/프록시 캐시 우회를 확인하고 R2 직접 공개·우회 경로가 없는지 검증한다.

초기 CDN 캐시 우회는 Infra 제안을 수용한 동작안이며 구성 변경은 하지 않았다.
no-store의 의미는 [RFC 9111](https://www.rfc-editor.org/rfc/rfc9111.html#name-no-store)를 따른다.
이 헤더나 URL 변경으로 이미 저장/표시된 앱 사본을 원격 삭제한다고 약속하지 않는다. 실제 Expo/이미지 라이브러리·오프라인 캐시는 Frontend 실기기 검증 대상이다.

### 6.3 전환·철회와 경쟁 처리

| 사건 | Backend 처리·완료 의미 |
|---|---|
| 교체 성공 | 저장·검증·공개 적격 확인 뒤 현재 revision 조건으로 새 참조 전환. 공개 현재 버전 정책상 기존 URL의 다음 요청은 더 이상 허용하지 않음 |
| 교체 실패 | 이전 참조가 아직 승인/공개/활성이면 유지. 이전본이 철회/삭제/비공개라면 대안 없이 null. 실패한 새 객체는 즉시 공개하지 않음 |
| 점주 철회/매장 비공개 | 권한 확인 후 revision 증가와 공개 상태/참조 제거·대체를 같은 DB transaction으로 반영. 자산 단독 철회는 publication=revoked도 반영 |
| 철회 후 새 GET | 강한 기준은 철회 commit 뒤 시작한 새 요청의 자격 거부. 권한 조회는 primary의 새 transaction에서 수행하고 replica/프로세스 긍정 캐시로 우회하지 않음 |
| 진행 중 GET/기기 사본 | 철회 전에 허용된 진행 중 응답이나 이미 저장된 사본의 즉시 소멸은 보장하지 않음. 새 요청 차단·앱 재조회·기기 잔존은 각각 측정 |
| 공개/철회와 늦은 작업 | store 먼저, asset은 id 순으로 잠금·revision 대조를 일관되게 적용. 취소된/오래된 작업은 새 공개 상태를 되돌릴 수 없음 |

철회 단계 기록은 요청 ID·asset 버전·DB 참조 반영·전달 경로 차단·필요 캐시 처리·앱 확인을 분리한다.
CDN 우회가 검증된 초기 경로는 purge 대상을 '우회 확인, 해당 없음'으로 기록할 수 있으나, 과거/다른 경로 캐시가 있으면 별도 처리한다.
DB 반영 성공만으로 앱/물리 삭제까지 전체 성공으로 표시하지 않는다. 공개 URL 차단에 R2 삭제 완료를 기다리지 않는다.

## 7. 객체/임시 파일 정리와 복구 상세안

### 7.1 Backend 판정과 Infra 삭제 ticket

1. 미참조 후보는 작업의 종료/포기·객체 저장 결과와 현재 참조를 대조한다. 이전 승인본에 참조가 남거나 작업이 활성/상태 불명이면 보류한다.
2. **삭제 직전 SELECT만으로 끝내지 않는다.** 모든 참조 추가/복구/공개 전환 경로와 같은 asset 잠금 아래, 참조 없음·보관/유예 충족·상태를 확인해 lifecycle=delete_pending으로 조건부 전환한다.
3. 같은 transaction에서 불변 asset/key/hash·delete_generation이 든 cleanup job을 만든다. 이미 delete_pending/deleted인 버전에는 어떤 경로도 새 참조를 만들지 못하도록 시스템 쓰기 권한과 제약을 검증한다.
4. commit 뒤 인증된 작업 경로로 Infra에 확정 대상을 전달한다. 외부 삭제 동안 DB 잠금을 잡고 있지 않는다. 실제 내부 Endpoint/큐/인증 표현은 별도 공통 계약 대상이다.
5. Infra는 허용 key 범위·정확한 불변 대상/ticket을 확인하고 R2 삭제·결과 기록·같은 대상 실패 재시도를 수행한다. 임의 key 목록이나 버킷 전체 삭제 권한을 사용자에게 제공하지 않는다.
6. 결과는 job/asset/delete_generation에 대조해 멱등 반영한다. 이미 없는 동일 대상은 삭제 성공으로 수렴할 수 있다. 다른 버전/이전 작업 응답은 현재 참조/상태를 변경하지 못한다.
7. 삭제 응답 유실/서버 재시작 시 저장된 job과 같은 key/version을 조회·대조해 복구한다. 실패하면 delete_pending을 유지하고 재시도/held로 관리한다. 재사용 가능 상태로 조용히 되돌리지 않는다.

R2 실제 VersionId 지원을 전제하지 않는다. 여기서 버전은 Backend의 불변 asset_id/object_key와 delete_generation이다.
key 재사용/덮어쓰기를 금지해야 과거 삭제 재시도가 새 자산을 지우지 않는다. 원본/공유 참조/백업도 각각 참조/보관 조건을 만족해야 한다.
첫 정리 대상은 이 상세안으로 참조를 추적할 수 있는 store_thumbnail에 한정한다. 원본/AI 광고·타 서비스 참조를 아직 검증하지 못한 객체는 held로 두고 삭제하지 않는다.
보관·유예·재시도 한도/간격과 실제 삭제 실행 인증은 아직 합의되지 않았으므로 **자동 물리 삭제 활성화의 선행 조건**으로 둔다.
테스트는 가상 객체의 판정/dry run부터 시작하고 승인된 테스트 범위에서 실제 삭제를 별도 검증한다. 빈 값을 0일/무한 재시도로 해석하지 않는다.

### 7.2 Image 로컬 임시 파일

Image가 담당하는 작업 전용 임시 경로만 대상이다. 정상/예외 정리 구현과 비정상 종료 주기 정리 미구현은 담당자 보고로 구분한다.
후속 정리는 유예 경과·활성 작업 없음·확정 산출물 아님을 확인해야 한다. 상태 조회 불가/활성 작업이면 보류하고 mtime 하나로 삭제하지 않는다.
작업 재시작과 정리의 경쟁·권한·경로 이탈/심볼릭 링크를 검증한다. 확정 산출물·다른 서비스 경로·공유 객체는 대상에서 제외한다.
유예/재시도 수치는 중단·재시작 테스트 근거로 제안하며 Backend가 Image 파일을 직접 지우거나 정리 Job을 대신 구현하지 않는다.

### 7.3 실패 대조표

| 실패 지점 | 유지할 사실·복구 |
|---|---|
| Image 회수/검증 실패 | 새 공개 참조 없음. 실패 상태/안전한 원인 기록, 동일 작업 산출물 상태 대조 |
| R2 저장 응답 유실 | 동일 key·작업·개정·해시/크기로 실재 여부 확인. 다른 내용 덮어쓰기 금지 |
| R2 성공/DB 저장 실패 | 새 객체는 공개하지 않음. 작업 매핑 복구 또는 미참조 후보, 기존 공개 자격 확인 뒤 이전본 유지 |
| DB 공개 전환 응답 유실 | 현재 revision/참조를 조회해 이미 성공인지 판정. 다시 생성·다시 공개를 무조건 실행하지 않음 |
| 철회 후 접근 차단/캐시 확인 실패 | 해당 단계 미완료·재시도/관측 대상으로 유지. 앱에 이미 내려간 사본과 서버의 새 요청 차단을 구분 |
| R2 삭제 실패/응답 유실 | delete_pending·동일 job/generation 유지, 같은 불변 대상만 재시도. 참조/새 버전 복구로 오인하지 않음 |

## 8. 검증 사례·구현 순서·남은 리뷰

아래는 **실행할 검증 계획**이며 지금 테스트가 구현/통과한 것은 아니다.

| 묶음 | 필수 사례 |
|---|---|
| DTO/입력 | 이름/가격 상한·0/null·bool/소수·100/101 code point, UUID·중복 query·알 수 없는 code·좌표 누락/NaN·깨진 timezone·기간 경계, 오류 body/빈 배열 구분 |
| 지역 | 시·도 하위 포함·구 정확 일치·시·도만 아는 기본 지역·부모 비활성/순환·카탈로그 교체·빈 검색에도 선택지, 현재 A/다음 B·좌표 미정 일관성 |
| 일정/페이지 | 시작/종료 순간·자정 통과·휴무/조기 종료·취소/초안·중복 데이터·DB 동시 쓰기 충돌, 기본 기간의 자정 이후 후속 페이지, null 거리 그룹·재정렬/공개 회수·cursor 변조/만료/조건/키 회전 |
| 권한/RLS | 5.3의 실제 제한 역할 A/B·익명·시스템, 컬럼/상속/함수/View 우회·문맥 누수·관련 테이블 FK/자식 위조 |
| 이미지 | HTTPS URL에서 React Native 로딩, private 원본/key 미노출·크기/디코딩/해시 불일치, 교체 성공/실패·철회 동시성·직접 R2 우회·CDN 캐시 우회·반복/조건부 GET·저장소 장애 |
| 정리/복구 | 참조 추가와 삭제 claim 동시 실행, 지연 결과/중복 ticket·응답 유실·재시작·같은 버전 재시도·공유 참조 보존, Image 상태 불명/활성/확정 파일 제외 |
| 실측 | API p50/p95·이미지 첫 바이트/전체 응답·동시 요청/Backend 부하, 철회 commit→새 GET 차단, 물리 삭제, 앱 재진입/복귀/오프라인 잔존 각각 기록 |

후속 순서는 문서 리뷰 → 승인된 공통 API/ERD/보안/서비스 계약 반영 범위 보고 → 가상 데이터 DTO/계산 단위 테스트 →
개발 전용 Migration·실제 RLS/제약 검증 → Mock Image/R2/Infra 실패 검증 → 합의 환경의 제한된 통합/앱 검증이다.
공통 파일이나 다른 pipeline 변경이 필요한 단계에서는 사용자에게 보고하고 그 경계를 넘지 않는다.

| 남은 항목 | Backend가 준비한 안 | 확인 담당·제한 |
|---|---|---|
| DTO/카탈로그 | 필드·길이·가격·응답 상한·계층·cursor 규칙 | Frontend의 실제 매핑/화면 제약 리뷰. 전체 지역 코드 원천/Seed·선택지 크기는 Backend 후속 검증 |
| ERD/RLS | 행/컬럼/역할·제약·동시성·검증 행렬 | Infra/보안과 실제 DB 버전/우회·권한 공급 검증. 확장/물리 Schema/정책은 미적용 |
| 이미지 | 비공개 R2·버전 URL·매 요청 중계·no-store/CDN 우회·오류/철회 기준, 썸네일/timeout 수치안 | Image 형식/상한·Frontend 표시/부하·Infra 전달 경로 검토, 이번에 임의 설정하지 않음 |
| 정리 | 참조 차단·불변 ticket/대상·멱등 결과·재시작 복구·Image 보류 조건 | 보관/유예/재시도·단계 지연은 실측/보안 검토 뒤 확정. 자동 삭제 미활성 |
| B단계 | 협의안의 요청별 보고·실행 코드/기대 응답 대조 | 기기/OS·앱/Expo Go·이미지 Git SHA·Android 요청/원문 연결은 별도 증거 필요 |

이번 산출물은 Backend 상세 설계 문서다. 패키지 설치·실제 DB/운영 데이터·외부 터널·R2/CDN·기기·배포를 실행하거나 변경하지 않았다.
