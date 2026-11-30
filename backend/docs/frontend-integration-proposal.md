# Expo 인증 및 공개 조회 API·최소 ERD 협의안

- 상태: **Draft / 방향 동의·사용자 결정 반영, 세부 계약 협의 중**, 2026-11-30 갱신.
- 목적: 프론트 Mock을 실제 Backend API로 교체할 첫 범위와 모바일 인증을 협의한다.
- 작성 범위: Backend 제안 문서 한 개. API·테이블·Migration·앱·배포 구현은 포함하지 않는다.
  2026-11-30에 추가한 8절도 검토용 후보이며 Frontend의 추가 동의나 공식 공통 계약을 뜻하지 않는다.
- 생산자·소비자: Backend 공개 데이터 API → Expo Android 앱, Expo의 Supabase Access Token → Backend JWT 검증.
- 리뷰 대상: Frontend mackievboy, Backend jins091125-gif, Infrastructure·보안 seolwoom.

## 1. 근거와 상태 구분

| 구분 | 확인 내용 |
|---|---|
| 기존 기반 | [PR #15](https://github.com/mackievboy/quokka-ai-project/pull/15) 병합. PostgreSQL 직접 연결, 독립 JWT 검증기·Bearer 의존성이 있다. 현재 활성 API는 `GET /health`다. |
| 기존 인증 방향 | Supabase Auth와 Access Token Bearer 전달 방향은 [인증 합의 기록](auth-decisions.md)을 따른다. JWT 검증기는 아직 업무 API에 연결하지 않았다. |
| Frontend 확인 | [PR #16 코멘트](https://github.com/mackievboy/quokka-ai-project/pull/16#issuecomment-7213815344)에서 소비자·점주·관리자 Mock UI와 `/health` 준비, 실제 서버·OAuth 미연동을 확인했다. Bearer 인증·비로그인 공개 조회 우선·모바일 인증 협의·A → B → C → D 순서에 동의했다. 세부 필드·오류·ERD까지 승인한 것은 아니다. |
| 원격 자료 확보 | 위 코멘트 당시에는 미푸시였으나 이후 `origin/codex/android-ui`의 `18a63fd851e2f3531db0fff3a852df8541a2ecec`를 가져와 타입·데이터 소스·Mock·HTTP/health 코드·package.json을 읽었다. 아래 차이표는 이 커밋을 기준으로 하며 프론트 코드는 수정하지 않는다. |
| 신규 제안 | 사용자 결정 표 이외의 API 경로·필드·응답·ERD·모바일 세션 세부 정책은 협의 후보다. Mock 대조 결과와 소비자 전환을 함께 검토한 뒤 확정한다. |

프로젝트는 모바일 앱을 기준으로 한다. 웹 서비스·브라우저 저장소·CORS·쿠키 기반 세션 설계는 이번 협의 범위에서 제외한다.
OAuth에 필요한 외부 브라우저와 앱 복귀는 모바일 인증의 일부로 검토한다. 기존 공용 지침·명세는 수정하지 않는다.

### 사용자 결정과 남은 보안 조건

아래 결정은 사용자 대화에서 확인한 제품 방향이며 Frontend·인프라의 상세 계약 승인과 구분한다.

| 항목 | 사용자 결정·요구 | 남은 조건 |
|---|---|---|
| 1차 플랫폼 | Android 우선, iOS 후속 검토 | Android 빌드·테스트 환경 구체화. |
| 로그인 제공자 | 카카오 우선, 네이버 후속 검토 | Supabase OAuth·앱 복귀·PKCE·세션 정책 합의. |
| 매장 공개 | 점주 권한 부여 완료 후 점주가 공개 여부 선택 | 권한·공개·비공개·회수 상태를 서버에서 검증하는 계약. |
| 현재 영업 | 일정으로 기본 계산하되 점주의 임시 휴무·조기 종료 우선 | 서버 기준 시각·경계·중복 일정·판단 불가 표현·필터/표시 일치. |
| 점주 권한 부여 | 사용자는 국세청 사업자등록정보 API의 진위·상태 검증 성공 후 점주 등록·권한 부여의 자동 진행을 원한다고 확인했다. | 자동 부여 대상·실제 사업주 확인·기존 매장 권한 보호·실패/중복/회수 조건은 설계·보안 협의 필요. 개발 테스트 통과를 뜻하지 않는다. |

관리자 수동 승인을 일률적으로 확정하지 않는다. 동시에 국세청 검증 성공만으로 실제 사업주 확인이나
기존 매장의 관리 권한이 입증됐다고 해석하지 않는다. 현재 지침의 별도 매장 권한 확인 기준과 자동 진행 요구를
어떻게 함께 충족할지 후속 계약으로 구체화한다. 이 문서는 운영 자동 승인·권한 부여를 구현하거나 적용하지 않는다.

## 2. 리뷰에서 먼저 확인할 자료

실제 개인정보·인증정보를 제거한 자료로 다음 항목을 이 PR에 공유한다.

| 담당 | 요청 자료·판단 |
|---|---|
| Frontend | `codex/android-ui` / `18a63fd` 자료 확보. 이후 수정 커밋·관련 PR과 아래 차이표의 매핑 방향을 확인한다. |
| Frontend | 목록·검색·상세·메뉴·영업 화면별 필수/null, 정상/빈 결과/오류 상태와 검색·정렬·페이지 추가 로딩 요구를 확정한다. |
| Frontend | package.json은 Expo `~58.1.0`, React Native `0.88.1`, React `19.3.0`을 선언한다. 실제 OAuth는 미연동이라는 보고 기준으로 development build·배포 앱의 로그인 검증 환경을 확인한다. |
| Backend·Frontend | 아래 후보와 Mock의 필드명·타입·필수/null·시간·가격·ID 차이를 표로 남기고 변환 책임과 전환 순서를 결정. |
| Infrastructure | 환경별 앱에서 접근 가능한 Backend HTTPS 주소·배포 커밋·테스트 데이터 제공 환경, TLS·로그·인증 설정 공급 담당. |

빈 목록·미입력·비공개·네트워크 장애를 모두 같은 값으로 처리하지 않는다.

### 확보한 Frontend 타입과 DTO 차이표 초안

근거 파일은 고정 커밋 [models.ts](https://github.com/mackievboy/quokka-ai-project/blob/18a63fd851e2f3531db0fff3a852df8541a2ecec/frontend/src/api/models.ts),
[dataSources.ts](https://github.com/mackievboy/quokka-ai-project/blob/18a63fd851e2f3531db0fff3a852df8541a2ecec/frontend/src/api/dataSources.ts),
[mockData.ts](https://github.com/mackievboy/quokka-ai-project/blob/18a63fd851e2f3531db0fff3a852df8541a2ecec/frontend/src/api/mockData.ts)다.
차이표는 Backend의 첫 분석이며 Frontend의 동의·수정 확인이 필요하다.

| Frontend 현재 타입·동작 | Backend 후보·차이 | 협의·전환 책임 후보 |
|---|---|---|
| `FoodTruck.id`·`MenuItem.id`: string, Mock은 이름형 ID | 서버는 UUID 문자열 후보 | Frontend adapter가 문자열로 유지하고 서버 ID와 매핑. Mock ID를 DB 키로 고정하지 않는다. |
| `FoodTruck.category`, Mock 카테고리 목록의 `전체` | category 필터·코드/표시명 후보 | `전체`는 필터 미지정으로 처리하는 안. 카테고리 코드·표시명·목록은 공동 합의. |
| `distance: string` (`200m`, `1.2km`) | `distance_m: number 또는 null` 후보 | Backend는 기준 좌표가 있는 요청에 거리 계산, Frontend는 단위 포맷. 위치 미제공은 0m로 만들지 않는다. |
| `open: boolean`, `area: string` | `is_open`·지역 표시·공개 영업 회차 후보 | 영업 계산은 Backend가 담당하고 임시 휴무·조기 종료 우선. Frontend에서 서버 판단을 기존 필드에 매핑하는 방식 협의. |
| `heroEmoji`, `heroColor`, `MenuItem.emoji` | 대표 이미지·`thumbnail_url` 후보 | 이미지 없는 경우 UI 대체 표시를 유지할지 확인. UI 꾸밈 필드를 DB 필수 컬럼으로 복제하지 않는다. |
| `rating`, `reviewCount` | 첫 조회 범위의 평점·리뷰 수집 원천 미확인 | 신규 리뷰 기능을 자동 추가하지 않는다. 초기 표시 보류·별도 범위 여부를 Frontend와 결정하고 가짜 값을 채우지 않는다. |
| `FoodTruck.menus` 중첩, 별도 `MenuDataSource.listByTruckId`도 존재 | 매장·메뉴 분리 API 후보 | 목록 카드에 필요한 메뉴 요약·상세 로딩·과다 반복 요청을 함께 검토한다. |
| `MenuItem.price: number` | 정수 0과 미입력 null의 의미 구분, null 허용 범위 미정 | null 허용 시 Frontend 타입·표시 변경 필요. bool·실수·문자열을 정상 금액으로 자동 변환하지 않는 검증 후보. |
| `BusinessSchedule`: `date`, `startAt`, `endAt`, `place`, 매장 FK·좌표 없음 | store ID, timezone 포함 시작·종료 시각, 장소·좌표 후보 | 시간 표기·자정 넘는 회차·snake_case ↔ camelCase·좌표를 Frontend adapter와 함께 매핑한다. |
| `FoodTruckDataSource.list()`는 전체 배열, `getById()`는 null 반환 가능 | 필터·페이지가 있는 목록 envelope와 단건 404 후보 | 목록 인자·다음 페이지와 404→화면 없음 상태를 명시적으로 연결한다. 장애를 null/빈 배열로 숨기지 않는다. |
| `client.ts`는 configuration/timeout/network/http/invalid-response를 구분 | Backend 오류 code·필드·재시도 의미 미정 | HTTP 오류 body의 안전한 공통 코드와 프론트 로컬 통신 오류를 함께 매핑한다. |
| favorites·advertisements 데이터 소스도 선언 | 이번 공개 조회 API 밖 | 즐겨찾기·광고 통계 등을 첫 ERD/API에 자동 포함하지 않고 별도 요구·계약을 확인한다. |

`client.ts`의 개발 주소 설정명은 `EXPO_PUBLIC_API_BASE_URL`이며 `health.ts`는 실제 `/health` 응답의
`status="ok"`를 검사한다. 이 변수는 앱에 공개되는 서버 주소용이고 비밀정보를 넣지 않는다.
확인한 `18a63fd`의 주소 설정은 HTTP와 HTTPS 모두를 허용한다. HTTP 주소가 설정 가능한 현재 동작을
보호 API의 Bearer 전송 허용으로 해석하지 않는다. HTTPS 전용 토큰 전송 제한은 보호 API 연결 전 구현·검증할 항목이다.
현재 서버 실접속·OAuth·업무 DTO의 런타임 검증을 완료한 것으로 보고하지 않는다.

## 3. 첫 공개 조회 API 제안

### 경로와 조회 조건

아래 `/stores`는 푸드트럭 공개 정보의 경로 후보다. 버전 prefix·명칭은 미합의이며 현재 호출 가능한 경로가 아니다.
소비자 공개 조회는 로그인 없이 제공하고 점주 관리 API와 응답 Schema를 분리한다.

| Method·경로 후보 | 목적 | 협의할 요청·결과 |
|---|---|---|
| `GET /stores` | 목록·검색 | `q`, `category`, `region`, 기준 좌표·거리 조건, `open_now`, `sort`, `limit`, `cursor` 후보. 공개 매장 요약과 다음 페이지 cursor. |
| `GET /stores/{store_id}` | 상세 | 공개 매장 기본 정보. 존재하지 않거나 비공개인 매장의 응답은 노출 정책에 맞춰 결정. |
| `GET /stores/{store_id}/menus` | 메뉴·가격 | 공개·판매 가능한 메뉴. 판매 중지·품절 표시와 순서 확인 필요. |
| `GET /stores/{store_id}/sessions` | 영업 일정·위치 | `from`, `to` 후보. 공개 영업 회차의 시간·장소·좌표·상태. 여기서 session은 인증 세션과 별개다. |

- 목록은 `limit=20`, 상한 100, `(created_at, id)`의 안정적 정렬과 opaque cursor를 우선 제안한다.
  검색 기본 후보는 공개 매장명·메뉴명이며 검색어 길이 상한 100자, 앞뒤 공백 제거 후 빈 값은 목록 조회로 제안한다.
  메뉴명 매칭 시 같은 매장이 중복되지 않게 한다. 카테고리·지역·현재 영업·대표 이미지는 Frontend 요청에 따라 계약 후보에 포함한다.
  `region` 수동 지역 검색은 위치 권한 없이 사용할 수 있게 한다. 좌표 기반 거리 검색·거리순은 좌표가 있을 때의
  별도 조건으로 두고 지역·좌표 동시 지정 의미·반경·상한·정렬 기본값·cursor 호환성은 구현 전에 합의한다.
  위치 권한 거부를 공개 조회 접근 거부로 처리하지 않는다. 미제공 좌표를 임의 좌표나 0m로 대체하지 않는다.
- `open_now` 필터와 목록·상세의 영업 표시에는 같은 서버 판단을 사용한다. 일정 기본 계산 위에 점주의 임시 휴무·
  조기 종료를 우선 적용하며 시각 경계·일정 없음·판단 불가·취소·중복 회차 처리와 갱신 시점은 상세 계약으로 정한다.
- 영업 범위는 RFC 3339 시각의 `[from, to)`와 겹치는 회차 조회를 제안한다. 최대 조회 범위·건수·페이지 방식은
  구현 전에 합의한다. 한쪽만 전달한 경우·미입력 시 기본 기간·잘못된 범위의 오류도 함께 결정한다.
- 응답 envelope는 목록의 `items`·`next_cursor`를 우선 제안하고 단건 형식·공통 오류 envelope는 별도 합의한다.
  빈 목록은 정상 결과, DB·네트워크 장애는 오류로 구분한다. `next_cursor=null`은 마지막 페이지라는 후보 의미다.

### 응답 필드 후보

표의 필수·의미는 **제안**이다. 화면별 필요성을 확인한 뒤 공식 Schema에 고정한다.

| DTO 후보 | 필드·타입·의미 |
|---|---|
| 공개 매장 | `id: UUID 문자열`, `name: 문자열`, `category: 문자열`, `description`, `region_name`, `thumbnail_url`, `is_open`, `distance_m` 후보. 대표 이미지·썸네일·영업 요약은 반환 원본·필수/null·갱신 의미를 합의한다. 공개 가능한 이미지 URL만 반환하고 내부 객체 키·비공개 원본은 노출하지 않는다. |
| 공개 메뉴 | `id: UUID 문자열`, `store_id: UUID 문자열`, `name: 문자열`, `price: 0 이상 정수 또는 null`, `currency: "KRW"` 후보. 0원은 무료, null은 가격 미입력으로 의미를 구분한다. null 허용 범위·공개 표시 정책과 DB 필수 여부는 아직 미결정이다. |
| 공개 영업 회차 | `id`, `store_id`, `start_at`, `end_at`, `place_name`, `latitude`, `longitude` 후보. 시각은 timezone 포함, 종료는 시작 뒤. 좌표는 위도 -90~90·경도 -180~180의 쌍으로 전달한다. 장소·좌표 미정 허용 여부를 확인한다. |

매장·메뉴·회차 ID는 이름·사업자번호·사용자 ID와 구분한다. 시간은 UTC 저장 및 timezone 포함 ISO 8601 응답,
앱은 Asia/Seoul 표시를 우선 제안한다. 영업 상태의 세부 enum·시간 경계·일정 없음 표현은 미결정이며
일정 기본 계산과 임시 휴무·조기 종료 우선이라는 사용자 방향은 유지한다.
지도에 표시할 공개 영업 위치와 차량의 실시간 추적 위치를 같은 데이터로 가정하지 않는다.
LLM의 광고용 선택 가격과 메뉴 카탈로그의 저장 가격 정책도 별도 계약으로 구분한다.

다음은 필드 논의를 위한 **가상 목록 응답 예시**이며 Frontend Mock을 복사한 것이 아니다.

```json
{
  "items": [
    {
      "id": "11111111-1111-4111-8111-111111111111",
      "name": "예시 푸드트럭",
      "category": "분식"
    }
  ],
  "next_cursor": null
}
```

위 예시는 핵심 필드만 담은 축약 예시다. 목록 카드의 메뉴 가격·현재 영업·썸네일 요약 포함 방식을 합의한다.
각 카드에서 상세 API를 반복 호출하는 구조를 기본으로 만들지 않는다.
사업자번호·대표자명·인증 사용자 ID·권한 관계·관리 메모·검증 원문은 공개 DTO에 포함하지 않는다.
공개 여부 판단과 공개 컬럼 투영은 서버·DB에서 검증하고 DB row 전체를 직렬화하지 않는다.

### 실패 의미 후보

조회 성공 200, 입력 오류 400 또는 422 중 선택, 대상 없음 404를 논의한다.
보호 API의 토큰 누락·무효는 401, 권한 부족은 403 또는 존재 은닉 404 후보다.
JWKS 조회 장애는 토큰 무효와 구분해 장애로 반환하고 세션 삭제·갱신 반복을 유발하지 않도록 한다.
HTTP 상태·오류 코드·필드·재시도 가능성은 Frontend와 합의한 뒤 구현한다.

## 4. 최소 ERD 후보

아래는 관계와 데이터 경계를 논의하기 위한 논리 모델이다. SQL·실제 테이블·타입·제약을 생성하지 않는다.
매장 한 개와 푸드트럭 한 대의 대응 관계, 복수 차량·다중 매장 허용 여부도 확인해야 한다.

```mermaid
erDiagram
    STORES ||--o{ MENUS : has
    STORES ||--o{ OPERATING_SESSIONS : schedules
    STORES ||--o{ STORE_MEMBERSHIPS : grants
    AUTH_USERS ||--o{ STORE_MEMBERSHIPS : receives
```

| 엔터티 후보 | 최소 속성·책임 | 공개 경계·확인 사항 |
|---|---|---|
| `stores` | `id` PK, 이름·카테고리, 공개 상태, 생성·수정 시각 | 권한 부여 완료 후 점주가 공개 선택. 비공개 기본값·권한 회수 시 공개 처리·삭제·이력 보관은 상세 합의 필요. |
| `menus` | `id` PK, `store_id` FK, 이름·가격, 판매 상태·표시 순서 후보 | 매장 소속 무결성. 가격 필수 여부·최댓값·이름 길이·품절 정책은 Mock·업무 기준과 합의. |
| `operating_sessions` | `id` PK, `store_id` FK, 시작·종료, 공개 영업 장소·좌표, 상태 후보 | 종료가 시작 뒤, 좌표 쌍의 무결성. 중복 일정·기간 상한·위치 미정·취소·휴무 정책 미결정. |
| `store_memberships` | 매장 FK, 검증된 Auth 사용자 FK, 권한·활성/회수 상태 후보 | 비공개. 다중 점주·역할·중복 방지·권한 부여 근거와 관리 주체 미결정. |
| `auth.users` 참조 | Supabase Auth가 관리하는 사용자 식별자 | 자체 비밀번호·중복 사용자 인증 테이블을 추가하는 제안이 아니다. 공개 응답에 사용자 ID를 내보내지 않는다. |
| `owner_applications`·`owner_application_events` 후속 후보 | 신청자 Auth 사용자 참조, 신청·사업자 검증 결과·신청/전이 시각과 이력 | 점주 신청·검증·검토 이력과 실제 `store_memberships` 권한을 분리한다. 비공개 후속 설계이며 공개 조회 구현 범위 밖이다. |

Frontend의 `미신청 → 심사 대기 → 승인/반려 → 수정·재신청`은 UI의 현재 흐름으로 기록한다.
미신청은 신청 row 부재로 나타낼지, 제출·재신청 버전과 이력을 어떻게 보존할지 후속 설계한다.
사용자는 국세청 진위·상태 검증 성공 후 자동 진행을 원하므로 관리자 수동 승인만을 확정 계약으로 삼지 않는다.
자동 검증 실패·외부 API 장애·권한 부여 불가·추가 확인 필요를 구분하고 상태 전이·중복 제출·경쟁·회수·
관리자 관여 조건·신청 상태 조회 API는 별도 협의한다. 서버 자동 처리와 실제 사업주·매장 권한 확인 조건을 함께 검토한다.

일반 점주 SQL 요청은 검증된 JWT 사용자 문맥·서버 매장 인가·최소 권한 DB 역할·RLS를 함께 적용해야 한다.
연결 풀 재사용 시 문맥이 다음 사용자에게 남지 않도록 트랜잭션 경계와 격리 검증을 설계한다.
`postgres`·테이블 소유자·BYPASSRLS를 일반 점주 요청의 기본 경로로 쓰지 않는다.
공개 조회 역할도 필요한 공개 데이터만 읽게 제한한다.

사업자 검증·사업자번호 암호화·사업주 확인은 별도 설계로 남긴다. 국세청 성공만으로 실제 사업주 확인과
기존 매장 권한 확인을 대체하는 계약은 확정하지 않는다. 권한 관계는 신청·검증 결과와 별도로 기록·인가한다.
대표자명 영구 저장·사업자등록증 원본 수집은 추가하지 않는다.
Index·FK·Unique·삭제·보관·Migration 도구와 적용 절차는 ERD 검토 후 결정한다.

## 5. Expo Android 인증 협의

### 기존 방향과 모바일 흐름 후보

Supabase Auth → 앱이 Access Token을 확보 → Backend에 Bearer로 전달 → Backend JWT 검증이라는
기존 방향을 유지한다. 신규 모바일 세부 항목은 모두 제안·확인 필요 상태다.

1. 앱이 Supabase Auth의 Kakao OAuth를 시작하고 외부 로그인 화면을 연다.
2. Kakao → Supabase Auth callback과, Supabase Auth → 앱 복귀 redirect를 구분한다.
   앱 scheme/App Link·복귀 경로·환경별 허용 URL을 Frontend·인프라와 명시한다.
3. 앱이 SDK 흐름에 맞게 복귀·세션 설정을 처리한다. PKCE 적용과 코드 교환·실패 복귀는
   사용 SDK·빌드 환경을 확인한 뒤 결정한다. Backend에 Kakao provider token·Refresh Token을 보내지 않는다.
4. 앱 API adapter는 설정·합의한 **HTTPS Backend origin**에만 `Authorization: Bearer <access_token>`을 붙인다.
   origin의 scheme·host·port를 확인하며 HTTP 주소에는 토큰을 보내지 않는다. 공개 조회는 비로그인으로 동작하고
   다른 이미지·외부 URL·다른 origin으로의 리다이렉트에 인증 헤더를 전달하지 않도록 동작을 검증한다.
   이 조건은 보호 API 연결 전 Frontend에서 구현·검증할 항목이며 현재 client.ts에 적용됐다고 가정하지 않는다.
5. Backend는 검증된 사용자 ID로 매장 권한을 조회한다. 앱 화면의 점주·관리자 선택이나 프로필 값으로 권한을 부여하지 않는다.

Expo OAuth 검증은 [Expo 공식 안내](https://docs.expo.dev/guides/authentication/)에 맞는
development build·배포 앱 환경을 Frontend와 확인한다. Expo Go에서 전체 로그인이 검증됐다고 가정하지 않는다.
앱 복귀 설정은 [Supabase 모바일 딥링크 안내](https://supabase.com/docs/guides/auth/native-mobile-deep-linking)를 참고한다.

### 함께 결정할 세션·실패 정책

| 항목 | 협의 후보·확인 내용 |
|---|---|
| 토큰 저장·복원 | 앱 재시작 후 로그인 유지 범위와 저장 수단·암호화·크기 제약 확인. SDK 기본 저장 예제를 팀 보안 합의로 간주하지 않는다. 기기 내 비밀 저장소 사용 여부·구현은 Frontend와 검토한다. |
| 갱신 | SDK 갱신 이벤트와 앱 foreground/background 전환에 맞춰 처리. 중복 구독·동시 갱신·로그아웃 직후 갱신 응답이 세션을 되살리는 경쟁을 방지하는 기준 결정. |
| 인증 실패 | 갱신을 한 번으로 합치는 처리와 성공 후 최대 1회 재요청을 후보로 둔다. 403은 갱신 반복 금지, 키 조회·서버 장애는 즉시 로그아웃하지 않는 방향으로 협의. |
| 로그아웃 | 현재 기기/모든 기기 범위, SDK 결과와 로컬 세션·사용자별 캐시·진행 요청 정리. 이미 발급한 JWT의 즉시 무효화와 구분. |
| 쓰기 재요청 | 매장 수정·업로드·광고 생성·SNS 게시의 결과가 불명확하면 자동 재전송하지 않는다. 멱등성과 중복 방지 계약 선행. |
| 로그인 복귀 | OAuth 외부 브라우저의 취소·실패·앱 종료/재실행·중복 callback을 모바일 복귀 흐름에서 검증. 허용 앱 복귀 URI와 Backend 인증 헤더 전송 대상을 구분한다. |

앱 상태에 따른 갱신 구성은 [Supabase React Native 안내](https://supabase.com/docs/guides/auth/quickstarts/react-native)를
참고하되 실제 앱에 맞춰 합의한다. 앱에는 Publishable Key만 필요한 범위로 제공하며 Secret Key·DB 비밀번호·
Kakao client secret은 포함하지 않는다. 인증 헤더·복귀 URL의 코드·토큰을 로그·분석 이벤트·PR 예시에 남기지 않는다.

기존 JWT 알고리즘·issuer·audience 설정과 JWKS 캐시·상위 Edge 지연·키 교체 절차는
[PR #15 반영 기록](auth-decisions.md#이번-backend-구현-결정)을 따른다. 실제 환경값과 긴급 철회 수단은 후속 검증 대상이다.

## 6. 구현·연동 순서와 완료 조건 제안

| 단계 | 준비·완료 조건 | 담당 |
|---|---|---|
| A. 계약 협의 | 확보한 `18a63fd` Mock·타입의 차이표 검토, 공개/비공개 경계·최소 ERD·첫 API·모바일 로그인 경로 합의 | Frontend·Backend, 인프라·보안 리뷰 |
| B. 접속 확인 | 합의한 Backend 커밋과 개발 HTTPS 주소를 공유하고 Android 기기 또는 에뮬레이터의 `EXPO_PUBLIC_API_BASE_URL`에 설정. `/health`의 HTTP 200과 JSON `{"status":"ok"}` 응답까지 확인 | Infrastructure·Frontend·Backend |
| C. 첫 공개 조회 | 승인된 ERD·Migration·권한으로 목록·검색·상세, 이어 메뉴·영업 조회 구현. 가상 데이터·명세·동일 커밋을 공유해 화면별 Mock 교체 | Backend → Frontend |
| D. 점주 관리 | JWT를 보호 API에 연결, 매장 권한·RLS·사용자 문맥 격리 및 타 매장 접근 차단 검증 후 매장·메뉴·일정 쓰기 연결 | Backend·Frontend, 인프라·보안 리뷰 |

[인프라 코멘트](https://github.com/mackievboy/quokka-ai-project/pull/16#issuecomment-7214639933)에 따르면
기존 GCP 확인은 서버 내부 `127.0.0.1:8002`의 `/health` 결과다. 이를 Android 외부 접속이나 HTTPS 검증 완료로 보고하지 않는다.
B 단계에서는 앱의 localhost와 PC/팀 서버 주소를 구분하고 위 HTTPS 주소를 앱에 설정해 확인한다.
배포한 Backend 커밋·앱 빌드·기기/에뮬레이터 구분·확인 시점·HTTP 상태·응답 JSON을 결과로 기록한다.
개발 HTTPS 주소 공유와 실제 기기 접속·TLS·응답 검증은 아직 미실행이다. `/health` 성공은 보호 API 인증·인가 완료와 구분한다.

개발 서버 주소·배포 시점은 아직 미확정이다. 인프라 준비는 계약 협의와 병행하고,
완료 날짜는 첫 API 범위와 실행 환경을 합의한 뒤 정한다. 관리자 UI 구현은 서버 관리자 권한 구현 완료를 뜻하지 않는다.
관리자 API·광고 생성·예약·QR·점주 개인 SNS 연동을 첫 조회 범위에 추가하지 않는다.

검증 계획은 공개 정상/빈 목록/페이지 경계/검색 중복/다른 날짜·시간대·좌표·0원·비공개 필드 비노출,
인증 누락·위조·만료·키 장애, 앱 복귀·취소·재시작·갱신 경쟁, 점주 A의 매장 B 접근 차단을 포함한다.
보호 API 연결 전 가짜 토큰과 가짜 전송 계층으로 합의한 HTTPS Backend에만 Bearer가 전달되는지 확인한다.
HTTP 주소와 허용하지 않은 host·port·scheme, 외부 이미지 URL·다른 origin 리다이렉트에는 Bearer가 전달되지 않아야 한다.
실제 토큰을 HTTP로 보내 확인하지 않으며 프론트 구현·검증 결과는 담당자와 별도로 기록한다.
운영 DB·실제 개인정보·유료 API 호출 없이 가상 데이터·Mock으로 먼저 확인하고 실제 통합 환경 검증을 별도 기록한다.

## 7. 리뷰 체크리스트와 공통 계약 반영

- [x] Frontend 댓글로 Bearer·공개 조회 우선·모바일 인증 협의·A → B → C → D 방향 동의를 확인했다.
- [x] 사용자에게 Android·카카오 우선, 점주 공개 선택, 일정 기본 계산과 임시 휴무·조기 종료 우선 방향을 확인했다.
- [x] 원격 `codex/android-ui` / `18a63fd`의 타입·데이터 소스·Mock을 읽고 첫 차이표를 작성했다.
- [x] 인프라 코멘트의 B단계 HTTPS 접속 완료 조건과 Bearer 전송 제한 검증 계획을 기록했다.
- [ ] Frontend가 차이표와 상세 필드·필터·화면 전환을 확인했다.
- [ ] 첫 공개 API 경로·검색·정렬·페이지·필수/null·시간·가격·오류 의미를 합의했다.
- [ ] 최소 ERD와 공개/비공개·매장 권한·RLS 경계를 검토했다.
- [ ] Expo 빌드 환경·로그인 복귀·세션 저장·갱신·로그아웃·실패 정책을 합의했다.
- [ ] 국세청 검증 성공 후 자동 진행 요구와 실제 사업주·매장 권한 보호를 만족하는 후속 신청·권한 계약을 합의했다.
- [ ] 인프라가 개발 주소·실행 커밋·설정 공급·접속 확인 절차를 검토했다.
- [ ] Android 기기 또는 에뮬레이터에서 B단계 HTTPS `/health` 200·JSON 응답과 실행 커밋을 확인했다.
- [ ] 보호 API 연결 전 HTTPS Backend 전용 Bearer 전송과 HTTP·다른 origin 미전송을 구현·검증했다.
- [ ] 합의 항목별 담당자·코멘트 링크·결정일·검증 기준과 남은 미결정 항목을 기록했다.
- [ ] 사용자 승인과 관련 담당자 협의 후 공식 API·ERD·보안·shared 계약에 반영할 변경 범위를 정했다.

리뷰에서는 항목 번호, 동의·수정 요청, 수정 이유와 대체안을 남긴다. Draft PR 병합이나 단일 승인만으로
빈 체크리스트의 내용을 확정하지 않는다. 기존 합의는 유지하고 새 합의는 코멘트 근거와 함께 기록한다.

공식 반영 대상은 `docs/API_SPEC.md`, `docs/ERD.md`, `docs/SECURITY.md`, `shared/contracts/`·`shared/schemas/` 중
실제 합의에 필요한 파일이다. 생산자·소비자·이유·전환·검증·리뷰 대상을 명시하는 별도 승인된 변경으로 진행한다.
이 협의안은 Backend 내부 제안이며 공용 파일·다른 pipeline·환경 설정·DB를 변경하는 계약이 아니다.

## 8. 첫 공개 조회 계약 상세 후보 — 검토 대기

2026-11-30 Backend 초안이다. 1~7절의 방향 동의와 아래 세부 후보의 승인을 구분한다.
현재 제공하는 업무 Endpoint·DB Schema·실행 가능한 Mock 서버가 아니다.
아래 경로는 버전 prefix를 생략한 후보이고, 기존 타입과 응답 예시는
Frontend `18a63fd`를 비교 대상으로 삼는다. 이후 Frontend 변경은 담당자 복귀 후 확인한다.

### 8.1 응답과 필드 후보 (D1)

우선안은 목록 `items/next_cursor`, 상세 `item`, 메뉴·영업 목록 `items/next_cursor`다.
목록의 `items`는 항상 배열이며, 0개면 `[]`, 마지막 페이지의 `next_cursor`는 `null`로 제안한다.
다른 단건 envelope를 원하면 상세의 `item` 사용 여부를 먼저 바꿔 합의한다.

아래에서 **필수**는 응답에 키가 항상 존재한다는 뜻이며, nullable은 값의 `null` 허용 여부다.
DB의 NOT NULL 제약이나 최종 Pydantic Schema를 확정하는 표가 아니다.

| DTO·필드 후보 | 타입 | 필수 / nullable | 의미·검토 사항 |
|---|---|---|---|
| 매장 `id` | UUID 문자열 | 필수 / 아니오 | Mock의 이름형 ID와 분리. |
| 매장 `name`, `category` | 문자열 | 필수 / 아니오 | category는 코드/표시명 중 표현 방식과 허용 목록을 합의해야 함. |
| 매장 `description` | 문자열 | 필수 / 예 | 미입력은 null 후보. 빈 문자열과 중복 표현하지 않는 안. |
| 매장 `region_name` | 문자열 | 필수 / 예 | 공개 지역 표시. 매장 기본 활동 지역인지 영업 회차 지역인지 D2에서 결정. |
| 매장 `thumbnail_url` | HTTPS URL 문자열 | 필수 / 예 | 공개 이미지가 없으면 null. 내부 객체 키·비공개 원본은 포함하지 않음. |
| 매장 `is_open` | boolean | 필수 / 예 | true=현재 영업, false=영업하지 않음, null=판단할 일정 정보 부족 후보. |
| 매장 `distance_m` | 유한한 0 이상 수치 | 필수 / 예 | 미터 단위. 기준 좌표 또는 합의된 공개 위치가 없으면 null. 소수 허용·반올림 단위는 검토 필요. |
| 매장 `current_session` | 공개 영업 회차 객체 | 필수 / 예 | 현재 영업에 사용하는 회차 요약 후보. 영업 중이 아니면 null. 다음 영업 예고가 필요하면 별도 요구 확인. |
| 메뉴 `id`, `store_id` | UUID 문자열 | 필수 / 아니오 | 매장에 속한 공개 메뉴만 반환. |
| 메뉴 `name` | 문자열 | 필수 / 아니오 | 화면에 표시할 이름. |
| 메뉴 `price` | 0 이상 정수 | 필수 / 예 | 0=무료, null=가격 미입력. 정수의 최댓값과 null 메뉴 공개 여부는 미합의. |
| 메뉴 `currency` | 문자열 `KRW` | 필수 / 아니오 | 첫 범위의 통화 후보. 다른 통화 기능을 추가하는 제안은 아님. |
| 메뉴 `is_sold_out` | boolean | 필수 / 아니오 | 품절을 삭제와 구분하는 후보. 품절도 목록에 남길지는 D4에서 확인. |
| 회차 `id`, `store_id` | UUID 문자열 | 필수 / 아니오 | 매장 소속 공개 영업 회차. |
| 회차 `start_at`, `end_at` | timezone 포함 ISO 8601 문자열 | 필수 / 아니오 | 종료 > 시작. 확정된 일정만 이 DTO로 반환하는 우선안. |
| 회차 `place_name` | 문자열 | 필수 / 예 | 장소 미정이면 null 후보. |
| 회차 `latitude`, `longitude` | 유한한 수치 | 필수 / 예 | 위도 -90~90·경도 -180~180. 둘 다 값이 있거나 둘 다 null. |

매장 목록과 상세에 위 공개 매장 필드를 공통으로 사용하는 안이다. 목록의 `current_session`은
회차의 id·store_id·시간·장소·좌표만 포함하는 후보이며, 메뉴 전체와 전체 일정은 중첩하지 않는다.
목록 카드에 가격·메뉴 요약이 필요하면 필요한 개수·필드와 조회 비용을 함께 합의한다.
메뉴별 이미지도 필요 여부를 확인한 후 추가하며 UI emoji·heroColor를 DB 필수값으로 옮기지 않는다.
메뉴 목록은 `(display_order ASC, id ASC)` 정렬 후보이며 표시 순서 미설정값·페이지 상한은 D1에서 함께 정한다.

다음은 단일 페이지의 가상 응답이다. 이미지·위치·일정이 없어도 필드를 생략하거나 가짜 값으로 채우지 않는 안을 보여준다.

```json
{
  "items": [
    {
      "id": "11111111-1111-4111-8111-111111111111",
      "name": "예시 푸드트럭",
      "category": "분식",
      "description": null,
      "region_name": null,
      "thumbnail_url": null,
      "is_open": null,
      "distance_m": null,
      "current_session": null
    }
  ],
  "next_cursor": null
}
```

메뉴 목록의 무료·미입력 구분 예시다. 미입력 메뉴도 공개한다는 결정은 아직 하지 않았다.

```json
{
  "items": [
    {
      "id": "22222222-2222-4222-8222-222222222222",
      "store_id": "11111111-1111-4111-8111-111111111111",
      "name": "예시 무료 메뉴",
      "price": 0,
      "currency": "KRW",
      "is_sold_out": false
    },
    {
      "id": "33333333-3333-4333-8333-333333333333",
      "store_id": "11111111-1111-4111-8111-111111111111",
      "name": "예시 가격 미입력 메뉴",
      "price": null,
      "currency": "KRW",
      "is_sold_out": false
    }
  ],
  "next_cursor": null
}
```

### 8.2 목록 검색·정렬·페이지 후보 (D2)

| 입력 후보 | 우선 제안 | 합의·검증할 경계 |
|---|---|---|
| `q` | 앞뒤 공백 제거, 매장명 또는 공개 메뉴명 부분 일치 | 최대 100 Unicode code point 후보. 비공개 메뉴는 검색 근거에서도 제외. 빈 검색어는 필터 없음. 중복 매장 반환 금지. |
| `category` | 단일 카테고리 일치 | 코드/표시명·허용 목록·알 수 없는 값의 오류. UI의 `전체`는 파라미터 생략으로 매핑하는 안. |
| `region` | 위치 권한 없이 단일 지역 선택 | 지역 식별자·계층·기본 활동 지역/회차 위치 중 기준 선택. 문자열 임의 부분 일치로 확정하지 않음. |
| `latitude`, `longitude` | 둘 다 전달하거나 둘 다 생략 | 범위·유한값 검사. 하나만 있으면 입력 오류. 위치 권한 거부 시 좌표 없는 조회 유지. |
| `open_now` | 생략 또는 false면 영업 필터 없음, true면 `is_open=true`만 포함 | false를 '영업 종료만'으로 해석하지 않는 안. null은 true 검색에서 제외. |
| `sort` | 기본 `newest`, 좌표가 있으면 `distance` 선택 후보 | 최신순은 `(created_at DESC, id DESC)`. 거리순은 `(distance_m ASC, id ASC)` 후보. 거리 계산 위치·반경은 별도 합의 필요. |
| `limit` | 기본 20, 1~100의 정수 | bool·소수·음수·범위 밖 입력은 거부하는 안. |
| `cursor` | 서버가 반환한 opaque 문자열 | 형식·길이 상한·무결성·정렬별 키 표현은 구현 전 합의. 클라이언트가 해석하지 않음. |

서로 다른 필터는 AND, q의 매장명/메뉴명 조건은 OR로 묶는 안이다.
region·좌표를 동시에 주면 지역 필터를 적용한 결과에서 거리를 계산하는 후보이며,
위치 기준·거리 검색 반경·거리 미상 매장의 포함/정렬 위치를 정하기 전 거리 검색을 구현하지 않는다.

cursor는 q·category·region·좌표·open_now·sort와 연결해 검증하는 안이다.
검색·정렬·위치가 바뀌면 앱은 cursor를 비우고 첫 페이지부터 요청하며,
이전 조건의 cursor를 새 조건에 섞으면 오류로 반환한다. limit 변경 허용 여부는 미결정이다.
cursor를 권한 증명으로 사용하지 않고 매 페이지에서 공개 여부를 다시 확인한다.
최신순의 안정적 키 정렬이 동시 수정·공개 철회에 대한 스냅샷까지 보장하는 것은 아니다.
거리·현재 영업처럼 변하는 값의 페이지 일관성과 기준 시각 유지 방법은 별도 결정 항목이다.

### 8.3 영업 판단과 일정 조회 후보 (D3)

| 조건 | `is_open` 후보 | 처리·남은 결정 |
|---|---|---|
| 유효 회차의 시작 시각과 같음 | true | 서버 기준 `start_at <= now < end_at` 후보. |
| 회차 종료 시각과 같음 | false | 종료 순간은 영업 범위에 포함하지 않음. |
| 진행 중 회차에 임시 휴무·조기 종료가 적용됨 | false | 사용자 결정대로 일정 계산보다 우선. 적용 대상·유효 기간·해제 방식은 별도 합의. |
| 취소 회차만 있음 | false | 취소를 영업 근거로 사용하지 않음. 취소 이력의 공개 여부는 별도 결정. |
| 미래 회차만 있거나 유효 회차가 모두 종료됨 | false | '일정 없음'과 구분. 현재 회차 요약은 null. |
| 일정 자체가 없거나 일정이 미정임 | null | 알 수 없음을 false와 구분하는 우선안. Frontend의 기존 boolean 타입 변경 필요. |
| 동시에 여러 회차가 유효함 | 미결정 | 같은 매장의 중복을 입력 단계에서 금지할지, 차량별 회차를 허용할지 ERD와 함께 결정. |
| DB·서버 장애로 계산 실패 | 정상 DTO 반환 안 함 | 오류를 null/false나 빈 목록으로 숨기지 않음. |

목록·상세·open_now는 같은 판단 함수를 사용하는 안이다. 한 요청에서는 기준 시각을 한 번 잡고
필터와 응답이 그 시각을 함께 사용한다. 여러 요청·페이지 사이의 갱신 정책은 D2와 함께 검토한다.
자정 넘는 영업은 날짜 하나와 시각 두 개 대신 시작·종료의 timezone 포함 시각으로 표현한다.

`GET /stores/{store_id}/sessions`는 `from`·`to`를 함께 받는 안이며,
조회 범위 `[from, to)`와 겹치는 `start_at < to AND end_at > from` 회차를 제안한다.
한쪽만 입력·timezone 누락·`from >= to`는 오류 후보다. 양쪽 생략 시 기본 기간,
최대 조회 기간·건수·페이지 크기는 협의가 필요하다. 정렬은 `(start_at ASC, id ASC)` 후보다.
회차 조회 기간과 `open_now`의 실제 현재 시각을 혼동하지 않는다.

### 8.4 공개 범위·오류·Frontend 전환 후보 (D4~D6)

공개 매장 상세·메뉴·회차는 부모 매장의 공개 조건을 먼저 확인한다.
존재하지 않는 매장과 비공개 매장은 동일한 404로 처리하는 안이다.
공개 매장에 메뉴나 조회 기간의 일정이 없으면 200과 빈 배열을 반환한다.
메뉴의 판매 중지·품절·삭제·가격 미입력, 취소 회차의 공개 여부는 별도로 결정한다.
매장 권한 회수 후 공개 유지/철회와 이미지 URL·CDN 캐시 철회도 미결정이며,
RLS만으로 비공개 컬럼이 보호된다고 가정하지 않는다.

| 상황 | HTTP 후보 | 안전한 오류 code 후보 |
|---|---|---|
| 입력·필터·기간 오류 | 400 우선안, FastAPI 기본 422와 비교해 합의 필요 | `INVALID_QUERY` |
| cursor 손상·조건 불일치 | 400 | `INVALID_CURSOR` |
| 매장 없음·비공개 | 동일한 404 | `STORE_NOT_FOUND` |
| DB 등 일시 장애 | 503 | `SERVICE_UNAVAILABLE` |
| 예상하지 못한 내부 오류 | 500 | `INTERNAL_ERROR` |

오류 envelope 후보는 아래와 같다. 필드 이름·code는 서버가 정한 허용값만 사용하고,
사용자 입력·SQL·연결 문자열·외부 응답·원문 예외를 복사하지 않는다.

```json
{
  "error": {
    "code": "INVALID_QUERY",
    "message": "조회 조건을 확인해 주세요.",
    "fields": ["latitude", "longitude"]
  }
}
```

Frontend는 404만 '대상 없음' 화면으로, 200의 빈 배열은 '결과 없음'으로 구분하는 안이다.
네트워크·timeout·503을 빈 결과로 바꾸지 않으며 자동 재요청 횟수는 이번 초안에서 확정하지 않는다.
인증 실패·권한 부족·JWKS 장애의 HTTP 변환은 보호 API 계약으로 남기고 공개 조회에 혼합하지 않는다.
토큰 없이 공개 조회가 가능해야 하며 민감정보를 응답·로그에 넣지 않는 검증이 필요하다.

### 8.5 리뷰에서 답할 항목과 구현 진입 조건

| 번호 | 필요한 결정·대안 | 관련 검토자 |
|---|---|---|
| D1 | item envelope, 필수/null, 목록 메뉴 요약 필요 여부. 가격 미입력과 이미지·거리·일정 없음의 UI 표시. | Frontend·Backend |
| D2 | category·region 표현, 지역/거리 위치 기준·반경, 정렬·cursor·limit 변경·페이지 일관성. | Frontend·Backend, 위치 데이터 설계 리뷰 |
| D3 | 일정 없음의 null, 시작/종료 경계, 중복 회차, 임시 휴무 범위, 일정 조회 기본/최대 기간. | Frontend·Backend |
| D4 | 품절·판매 중지·가격 미입력·취소 공개, 권한 회수·캐시 철회, 공용/비공개 DB 역할. | Backend·Frontend·인프라/보안 |
| D5 | 400/422, 오류 envelope·code, 빈 결과/404/장애 화면 매핑. | Frontend·Backend |
| D6 | 매장–차량 관계, FK·제약·삭제/보관·Index와 조회 계획. | Backend, 관련 데이터 소비자·보안 리뷰 |

합의 후에는 가상 데이터로 정상/빈 목록, 필터 AND·검색 중복, 페이지 경계·조건 변경 cursor,
가격 0/null, 이미지/좌표 누락, 자정 넘는 일정·시각 경계·휴무·취소,
비공개 매장·메뉴·사용자/사업자 정보 비노출, DB 장애를 검증한다.
아직 구현한 업무 API가 없으므로 위 항목을 실행 테스트 통과로 기록하지 않는다.

Frontend 복귀 후 번호별 동의/대안을 받고 결정일·근거 코멘트·전환 책임·검증 기준을 기록한다.
공식 API·ERD·shared 계약 또는 공용 파일의 수정이 필요해지는 시점에는 사용자에게 보고하고
현재 Backend 내부 작업을 멈춘다. 이 문서의 후보만으로 Router·Schema·SQL·Migration을 생성하지 않는다.
