# API Specification

## 공개 매장 조회 API 계약 초안

> 상태: **팀 검토용 후보 계약**. 현재 Backend Router는 `PublicReadRuntime`을 명시적으로 주입한 앱에서만 등록되며 기본 `app.main:app`에는 활성화되지 않는다. Frontend도 기본 화면에서 이 API를 호출하지 않는다.

### 변경 목적과 범위

- 목적: 이미 구현된 Backend DTO·Router 후보와 Frontend Adapter가 공유하는 HTTP 의미를 문서화하고, SQL source·운영 Router 활성화 전 검토 기준을 만든다.
- 범위: 공개 목록·상세·메뉴 조회, 입력 검증, null 의미, 오류, cursor 동작.
- 비범위: 로그인, 점주 관리 API, 실제 DB source, Migration, RLS, 이미지 제공, 카테고리·지역 catalog API.
- 영향 소비자: Backend 공개 조회 후보, Frontend `publicRead.ts`·Adapter·공개 조회 전용 화면 모델.
- 관련 검토자: Backend·Supabase/DB 유찬혁(사용자), Frontend 채윤휘빈센트, Infra 김민협. 이 문서만으로 운영 계약을 확정하지 않는다.

## 1. 현재 구현 상태

| 항목 | 상태 |
|---|---|
| Backend DTO·오류 envelope·입력 검증 | 현재 코드에 후보 구현됨 |
| 서명 cursor codec | 현재 코드에 후보 구현됨 |
| `PublicReadSource` Protocol | 현재 코드에 후보 구현됨 |
| SQL source | 명시적 주입형 구현·임시 로컬 PostgreSQL 및 지정 개발 Supabase 검증. 기본 runtime 비활성 |
| 기본 FastAPI 런타임 Router 등록 | 비활성. `create_app(public_read_runtime=...)`에서만 등록 |
| Frontend DTO 런타임 검증·Adapter | 구현됨 |
| Frontend 실제 화면 자동 호출 | 비활성. 기존 화면은 Mock 유지 |
| PR #34 개발용 UI | 검토 대기 중이며 가상 응답만 사용 |

Base URL, API version prefix, 운영 hostname은 **협의 필요**다. 아래 path는 현재 후보 코드와 일치시키기 위한 상대 경로다.

## 2. 공통 규칙

### 2.1 인증과 캐시

- **현재 후보:** 로그인 없이 호출하는 공개 조회다. Authorization header를 요구하지 않는다.
- **현재 후보:** 등록된 세 공개 GET 라우트의 로컬 처리 안에서 생성한 성공 응답과 400/404/500/503 오류 응답에 `Cache-Control: no-store`를 설정한다.
- **현재 후보:** 공개 Router에 등록되지 않은 경로의 404와 허용되지 않은 HTTP method의 405는 기존 FastAPI `{ "detail": ... }` 응답과 cache header 정책을 유지한다. 이 응답에는 공개 조회 오류 envelope와 `Cache-Control: no-store`를 적용하지 않는다.
- 이 후보 계약을 위해 전역 예외 처리기를 추가하거나 다른 Router의 오류 형식을 변경하지 않는다.
- **제안:** 운영 CDN·프록시에서도 공개 자격 변경이 지연되지 않도록 positive permission cache를 두지 않는다. 캐시 정책을 변경하려면 철회 지연 상한과 purge 절차를 먼저 합의한다.

### 2.2 표현 규칙

- JSON key는 `snake_case`, Frontend 화면 모델은 Adapter에서 `camelCase`로 변환한다.
- ID는 canonical hyphenated UUID 문자열이다.
- 시각은 timezone-aware ISO 8601이며 Backend DTO는 UTC `Z` 형식으로 직렬화한다.
- 좌표는 위도·경도를 함께 제공하거나 둘 다 null이어야 한다.
- 알 수 없음과 영(0), 거짓(false)을 구분한다.

| 필드 | `null` | `0` 또는 `false` |
|---|---|---|
| `is_open` | 공개 영업 정보로 상태를 판단할 수 없음 | `false`: 현재 영업 중이 아님 |
| `distance_m` | 좌표가 없거나 거리를 계산하지 않음 | `0`: 실제 계산 결과 0m |
| `price` | 가격 정보 없음 | `0`: 0원 |
| `thumbnail_url` | 이미지 없음 또는 URL 반환 비활성화 | 해당 없음 |
| `description` | 설명 없음 | 해당 없음 |
| `display_location` | 표시할 공개 위치 없음 | 해당 없음 |

Backend에 없는 평점, 리뷰 수, 영업 시간, 이미지 URL은 Frontend가 기본값으로 만들어 넣지 않는다.

### 2.3 오류 envelope

아래 envelope는 등록된 `GET /stores`, `GET /stores/{store_id}`, `GET /stores/{store_id}/menus`의 로컬 처리에서 생성하는 오류에만 적용한다. Router가 일치하지 않아 FastAPI가 직접 만드는 미등록 경로 404와 method 405는 이 절의 대상이 아니다.

```json
{
  "error": {
    "code": "INVALID_QUERY",
    "message": "Invalid query parameters.",
    "fields": ["limit"]
  }
}
```

- `code`: 기계 판독용 후보 코드.
- `message`: 입력값·SQL·예외 원문·비밀정보를 포함하지 않는 안전한 일반 메시지.
- `fields`: 안전하게 허용된 필드명만 포함하며 공격자가 전달한 미지의 이름을 반사하지 않는다.
- **협의 필요:** 공통 Backend 오류 계약으로 승격할지, 공개 조회 namespace/version을 둘지 결정한다.

| HTTP | 후보 code | 의미 | Frontend 처리 후보 |
|---:|---|---|---|
| 400 | `INVALID_QUERY` | 입력 형식·범위 오류 | 필드 안내, 자동 재시도 안 함 |
| 400 | `INVALID_CURSOR` | 만료·변조·scope 불일치 cursor | cursor 제거 후 첫 페이지 1회 재조회 가능 |
| 404 | `STORE_NOT_FOUND` | 없음 또는 공개할 수 없는 매장 | not-found 표시. 존재 여부 구분 금지 |
| 503 | `SERVICE_UNAVAILABLE` | source timeout·가용성·source/응답 검증 실패 | 일시 오류, 명시적 재시도 |
| 500 | `INTERNAL_ERROR` | 예상하지 못한 내부 오류 | 일반 오류, 명시적 재시도 |

네트워크 오류, Client 5초 timeout, 유효하지 않은 JSON/DTO는 HTTP 오류 envelope가 아니며 Frontend가 각각 `network`, `timeout`, `invalid-response`로 분류한다.

## 3. `GET /stores`

공개 가능한 매장을 검색·필터·정렬하고 cursor page를 반환한다.

### 3.1 Query 후보

| 이름 | 타입·기본값 | 현재 후보 검증 | 의미 |
|---|---|---|---|
| `q` | string, 기본 `""` | trim 후 Unicode code point 최대 100 | 매장명 또는 공개·판매 중 메뉴명의 literal substring 검색 |
| `category` | string | 1~64자, 활성 공개 code 필요 | 카테고리 필터 |
| `region` | string | 1~64자, 활성 공개 code 필요 | `sido`는 활성 하위 `sigungu` 포함, `sigungu`는 정확히 일치 |
| `open_now` | `true` 또는 `false`, 기본 `false` | 그 외 문자열 거부 | true면 `is_open is true`만 포함 |
| `sort` | `newest` 또는 `distance`, 기본 `newest` | enum | 정렬 방식 |
| `latitude` | finite number | -90..90 | 경도와 함께만 허용 |
| `longitude` | finite number | -180..180 | 위도와 함께만 허용 |
| `limit` | unsigned decimal, 기본 20 | 1..100, 부호·소수 금지 | page 크기 |
| `cursor` | opaque string | 1..2048자 | 다음 page 위치 |

- 동일 query key를 두 번 보내거나 정의되지 않은 key를 보내면 400이다.
- `sort=distance`에는 좌표 쌍이 필수다.
- `q`의 Unicode 정규화·대소문자·한국어 검색 정책은 아직 확정되지 않았다. 현재 후보는 trim 후 case-sensitive literal substring이다.
- 카테고리·지역 선택 UI에 필요한 catalog API는 아직 없다.

### 3.2 성공 응답

```json
{
  "items": [
    {
      "id": "00000000-0000-4000-8000-000000000001",
      "name": "가상 테스트 매장",
      "category": { "code": "snack", "name": "간식" },
      "thumbnail_url": null,
      "is_open": null,
      "display_location": {
        "source": "base_region",
        "region": { "code": "test-region", "name": "가상 지역" },
        "place_name": null,
        "latitude": null,
        "longitude": null
      },
      "distance_m": null
    }
  ],
  "next_cursor": null
}
```

예시는 계약 형태 확인용 가상 값이며 seed 또는 운영 데이터를 의미하지 않는다.

### 3.3 `StoreSummary` 후보

| 필드 | 타입 | Null | 제한·의미 |
|---|---|---:|---|
| `id` | UUID string | 불가 | 공개 매장 ID |
| `name` | string | 불가 | 1~100자 |
| `category` | `{code,name}` | 불가 | code 1~64자, name 1~100자 |
| `thumbnail_url` | HTTPS URL / null | 가능 | 필수 필드, 기본 null, 소비자 준비 후 활성화 |
| `is_open` | boolean | 가능 | true/false/null 의미는 공통 규칙 참조 |
| `display_location` | `DisplayLocation` | 가능 | 현재→다음→기본 지역 우선 후보 |
| `distance_m` | integer | 가능 | 0 이상 정수 |

`DisplayLocation.source`는 `current_session | next_session | base_region` 중 하나다. `base_region`은 좌표를 추론하지 않으며 위도·경도는 null이다.

## 4. `GET /stores/{store_id}`

공개 가능한 매장 하나의 상세와 현재·다음 공개 영업 회차를 반환한다.

### 4.1 입력 후보

- `store_id`: canonical hyphenated UUID. 잘못된 형식은 400 `INVALID_QUERY`와 `fields=["store_id"]`.
- `latitude`, `longitude`: 목록과 동일한 선택 좌표 쌍. 거리 계산에만 사용한다.
- 그 외 query 또는 중복 query는 400.

### 4.2 성공 응답

```json
{
  "item": {
    "id": "00000000-0000-4000-8000-000000000001",
    "name": "가상 테스트 매장",
    "category": { "code": "snack", "name": "간식" },
    "thumbnail_url": null,
    "is_open": false,
    "display_location": null,
    "distance_m": null,
    "description": null,
    "current_session": null,
    "next_session": null
  }
}
```

### 4.3 `PublicSession` 후보

| 필드 | 타입 | Null | 제한·의미 |
|---|---|---:|---|
| `id` | UUID string | 불가 | 공개 회차 ID |
| `store_id` | UUID string | 불가 | 요청 매장과 동일 |
| `start_at` | UTC datetime string | 불가 | timezone-aware |
| `end_at` | UTC datetime string | 불가 | 조기 종료가 있으면 유효 종료 시각 |
| `region` | `{code,name}` | 가능 | 활성 공개 지역 |
| `place_name` | string | 가능 | 1~200자 |
| `latitude` | number | 가능 | -90..90, 경도와 함께 null/value |
| `longitude` | number | 가능 | -180..180, 위도와 함께 null/value |

매장이 없거나 비공개·공개 자격 없음·삭제 상태면 모두 404로 처리한다.

## 5. `GET /stores/{store_id}/menus`

공개 가능한 부모 매장의 공개·판매 중·미삭제 메뉴를 표시 순서로 조회한다.

### 5.1 Query 후보

| 이름 | 타입·기본값 | 검증 |
|---|---|---|
| `limit` | unsigned decimal, 기본 20 | 1..100 |
| `cursor` | opaque string | 1..2048자 |

cursor를 검사하기 전에 부모 매장의 공개 자격을 확인한다. 비공개 매장 ID에 변조 cursor를 보내더라도 매장 존재 여부나 cursor 상태를 추가로 노출하지 않는다.

### 5.2 성공 응답

```json
{
  "items": [
    {
      "id": "00000000-0000-4000-8000-000000000101",
      "store_id": "00000000-0000-4000-8000-000000000001",
      "name": "가상 메뉴",
      "price": 0,
      "currency": "KRW",
      "is_sold_out": false
    }
  ],
  "next_cursor": null
}
```

| 필드 | 타입 | Null | 제한·의미 |
|---|---|---:|---|
| `id` | UUID string | 불가 | 메뉴 ID |
| `store_id` | UUID string | 불가 | 요청 매장과 동일 |
| `name` | string | 불가 | 1~100자 |
| `price` | integer | 가능 | null 또는 0..100,000,000 |
| `currency` | `KRW` | 불가 | 현재 후보는 KRW 고정 |
| `is_sold_out` | boolean | 불가 | false를 누락하거나 null로 바꾸지 않음 |

## 6. Cursor와 pagination

### 6.1 현재 후보에서 확인되는 규칙

- cursor는 HMAC 서명된 opaque token이며 Client가 해석하거나 수정하지 않는다.
- scope에는 endpoint, 환경, key version, 카탈로그 버전, 검색 조건 digest가 포함된다. 메뉴 cursor에는 store ID도 포함된다.
- 현재 후보 수명은 최초 발급 후 600초이며 다음 page 발급으로 연장되지 않는다.
- 검색 조건, limit, 정렬, 좌표, store, 환경, key version, catalog version이 달라지거나 만료·변조되면 400 `INVALID_CURSOR`다.
- 목록 `newest` 후보 위치는 `(created_at, store_id)`, 거리 정렬은 `(distance-null-order, distance_m, store_id)`, 메뉴는 `(display_order, menu_id)`다.
- Frontend helper는 cursor가 있던 요청에서 `INVALID_CURSOR`를 받으면 cursor를 제거하고 첫 page를 최대 1회만 재조회한다. 재조회도 실패하면 원래처럼 오류를 표시하며 반복하지 않는다.

### 6.2 SQL source 전 협의 필요

- Python snapshot pagination을 유지할지 SQL keyset pagination으로 옮길지.
- DB snapshot 일관성과 cursor catalog version을 어떤 트랜잭션 경계로 보장할지.
- 같은 `created_at`·거리·표시 순서에서 UUID tie-break가 SQL collation과 Python 정렬에서 같은지.
- 새 매장·영업 상태 변경이 page 사이에 발생할 때 허용할 중복·누락 semantics.
- key rotation 시 이전 `kid`를 얼마나 수용할지, 배포 rollback에서 환경별 key version을 어떻게 관리할지.

## 7. Timeout과 재시도 경계

| 계층 | 현재 값·상태 | 제안·협의 사항 |
|---|---|---|
| Frontend HTTP | 기본 5,000ms | Backend 전체 budget보다 충분히 커야 하는지 조정 필요 |
| Backend source | 기본 5.0s | SQL command timeout과 중복될 때 어느 계층이 먼저 취소할지 합의 |
| PostgreSQL command | 기본 5.0s | 쿼리 복잡도·네트워크를 포함한 실제 SLO로 검증 |
| PostgreSQL connect | 기본 10.0s | 앱 시작 경로이며 공개 요청 budget과 별개 |
| Gateway/Ingress | 미구현 | 상위 timeout, client disconnect, rate limit 합의 필요 |

세 계층을 모두 5초로 두면 Client가 Backend의 안전한 503 envelope를 받기 전에 먼저 취소할 수 있다. 운영 활성화 전 Frontend < Gateway < Backend 또는 Backend < Gateway < Frontend 중 의도한 취소 순서와 여유 시간을 합의한다. 이번 초안은 기존 기본값을 변경하지 않는다.

자동 재시도는 GET이라는 이유만으로 무제한 허용하지 않는다. `INVALID_CURSOR` 첫 page 1회 복구 외의 network/timeout/503 재시도 횟수·backoff는 Frontend UX와 rate limit 합의 후 정한다.

## 8. 하위 호환성과 변경 절차

- 필드 삭제, required/null 변경, enum 축소, 의미 변경, cursor scope 변경은 breaking change 후보다.
- 공개 DTO에 필드를 추가할 때 Backend의 `extra=forbid`와 Frontend strict runtime parser가 모두 영향을 받으므로 양쪽 배포 순서를 합의한다.
- 공통 계약 승인 전에는 Backend 후보 DTO와 Frontend Adapter 테스트 fixture를 함께 갱신한다.
- 운영 계약으로 승격할 때 version 표기 위치(path/header/schema package), deprecation 기간, 모니터링 지표를 정한다.

## 9. 담당자별 확인 사항

### Backend 확인 필요

- SQL-level pagination과 `PublicReadSource.snapshot()` 경계 선택.
- 공개 자격·영업 상태·검색 semantics 및 404 은닉 규칙.
- 오류 code 안정성, API version, catalog 제공 방식.
- source/DB timeout과 취소 전파.

### Frontend 확인 필요

- `null`, `false`, `0` 표시와 이미지 없음 UI.
- `INVALID_CURSOR` 1회 복구 UX 및 검색 조건 변경 시 cursor 폐기.
- 카테고리·지역 catalog가 없을 때 필터 제공 방식.
- 실제 활성화 feature flag/data source 전환, Backend와의 timeout 순서.

### DB 및 Infra 확인 필요

DB Schema·RLS·Migration은 Backend·Supabase 담당자인 사용자의 범위다. Infra는 아래 배포·비밀값·gateway 영향을 검토한다.

- 운영 base URL, TLS, gateway timeout·rate limit·CORS 정책.
- cursor secret의 환경별 공급·회전·버전 관리.
- DB role/RLS/GRANT와 SQL 실행 계획·부하 한도.
- 민감한 query·좌표·cursor를 제외한 로그·metric 규칙.

## 10. 개발 DB 준비 상태 (2026-12-02)

PR #35 `4bb232e`의 수정본을 기준으로 통합했다. 이 문서의 HTTP 후보는 그대로 유지한다.
사용자는 `truck-sekwon`을 개발 전용으로 지정하고 Backend·Supabase 및 지정 공통 문서의 파일 수정을 승인했다.
DB SQL·가상 Seed·점검기 및 명시적 SQL page source를 구현하고 임시 로컬 PostgreSQL에서 검증했다.
사용자의 추가 적용 승인 후 지정 개발 Supabase에도 적용하고 제한 계정으로 목록·상세·메뉴·cursor·필터·잘못된 입력 등 프로세스 내부 HTTP 검사 23개를 통과했다.
외부 서버/터널을 시작하거나 Frontend data source를 전환하지 않았다.

DB 사전 점검기는 공개 HTTP API가 아니며 관리 환경에서 실제 제한 로그인으로만 실행한다.
기존 `DATABASE_URL`의 `postgres`를 공개 runtime 계정으로 채택하지 않는다.
SQL source는 전역 조건·정렬·keyset 후 limit+1을 조회하고 선택 매장의 완전 회차를 기존 계산과 대조한다.
메뉴는 대상 부모 EXISTS와 메뉴 page만, 상세는 대상 매장·회차만 조회한다. 기존 snapshot source도 유지한다.
카탈로그 각각 5,000행·상태 회차 총 10,000행 초과는 안전한 503이며 일부 회차로 계산하지 않는다.
실제 카탈로그 원천·공개 좌표 정책·전역 SQL 실행 계획/부하·환경별 timeout budget은 활성화 전 검토 대상이다.
메뉴는 기본 query 검증 → 제한된 공개 부모 조회 → 부모404 우선 → cursor 검증 → 메뉴 page 조회 순서를 유지한다.
공급자는 명시적 주입형 후보이며 기본 `app.main:app`은 공개 Router를 활성화하지 않는다.

## 대표 이미지 중계 개발 후보 (2026-12-07)

변경 목적·소비자·상태별 응답과 전환 계약은 [공개 조회 계약 §15](../shared/contracts/public-read.md#15-대표-이미지-중계-전환안-2026-12-07)를 따른다. 사용자 승인 범위에서 Backend·Supabase와 이 공동 문서를 수정했으며 Frontend(mackievboy)·Infra(seolwoom) 검토 후 활성화한다.

`GET /stores/{store_id}/thumbnails/{asset_id}`는 적격 JPEG 200, 철회·교체·비공개·다른 매장 404, 의존 서비스 장애 503을 반환하며 모두 no-store다. 목록·상세의 기존 필수 `thumbnail_url`은 opt-in 후 HTTPS URL 또는 null이다. 기본은 계속 null이며 URL 전환 전 소비자 검증이 필요하다.

구현·설정·검증 명령·적용 제한은 [Backend 중계 안내](../backend/docs/thumbnail-relay.md)를 참조한다. 기본 `app.main`에 새 경로가 자동 등록되지는 않는다.

## 점주 권한·광고 작업 접수 개발 후보 (2026-12-08)

목적은 활성 매장 관리 관계를 확인하고 작업 접수·입력 스냅샷·상태 이력을 영속 저장하는 것이다.
사용자 승인으로 Backend·Supabase와 지정 공동 문서를 작성했다. 생산자 Backend(jins091125), 소비자 Frontend(mackievboy), 계정·실행 환경 검토 Infra(seolwoom)의 리뷰 대상이며 팀 합의·공유 환경 활성화는 별도다.

신규 `/owner/stores`와 매장별 `ad-jobs` 접수·개별 조회·이력 경로의 단일 규격은 [점주 작업 계약 후보 v1](../shared/contracts/owner-ad-jobs.md)이다.
기본 앱은 자동 활성화하지 않으며 기존 공개 JSON·대표 이미지 경로는 유지한다.
현재 범위는 접수 저장이며 실제 AI 실행·결과 저장·완료 응답은 후속 계약이 필요하다. 설정·검증·제한은 [Backend 안내](../backend/docs/owner-ad-jobs.md)를 따른다.

## 광고 실행·결과 대조 후속 후보 (2026-12-10)

사용자 요청에 따라 #66 위에 내부 실행·저장 후보를 구현하고 Draft PR에서 협의한다. [단일 계약 후보](../shared/contracts/ad-execution-candidate.md)는 Backend 생산, Image·LLM·Infra 및 후속 Frontend 소비 경계를 설명한다. 접수 API의 state/version이나 기존 공개 JSON은 변경하지 않는다. 실행 상태는 아직 HTTP로 노출하지 않는다.

revision·채널·attempt·dispatch 연결, 원격 대조·재시도·취소 의도와 종결 증빙, R2 GET 검증 완료는 내부 사용 사례다. owner 결과/수정/재시도/취소 HTTP·조회 허용 필드·원본 사진 등록 API는 별도 리뷰 후 연결해야 한다. 현재 구현을 광고 생성 API 활성화로 안내하지 않는다.

PR #69 리뷰 반영: `owner_status`는 현재 매장 membership과 repeatable-read snapshot을 검증하는 내부 투영이다. 접수 state/version, 실행 current/confirmed revision, 공통 단계·채널별 attempt/state, 취소 의도·안전한 사유·허용 retry/cancel, 이전 확정 문구를 분리한다. 내부 dispatch/lease·해시·R2 키·Brief/image_read는 반환하지 않는다. 이 투영을 사용하는 owner HTTP와 이미지 참조/다운로드, edit·409 재조회 및 polling/backoff·앱 복귀 정책은 여전히 후속 협의다.

광고 입력 preflight hook은 INSERT 전 적용할 수 있고 실행 enqueue에서도 강제한다. 현재 #66 기본 factory에 자동 연결하지 않는다. 선택 메뉴를 광고 catalog로 쓰는 의미·정확한 grapheme/emoji 기준·전체 메뉴/묘사 스냅샷은 LLM·Frontend와 합의 후 실제 광고 HTTP에 적용한다. 입력을 잘라내거나 없는 장소를 채우지 않는다.
