# Expo 인증 및 공개 조회 API·최소 ERD 협의안

- 상태: **Draft / C1~C6 답변·지역 계층 변경 수용 및 Backend 상세안 작성**, 2026-11-30 갱신.
- 목적: 프론트 Mock을 실제 Backend API로 교체할 첫 범위와 모바일 인증을 협의한다.
- 작성 범위: Backend 협의안과 상세안 두 문서. API·테이블·Migration·앱·배포 구현은 포함하지 않는다.
  8절의 후보, 9절의 담당자 답변·검증 근거, 10절의 최종 확인 선택지를 구분하며 공식 공통 계약을 대신하지 않는다.
- Backend 상세안: [공개 조회·DTO·ERD·RLS·이미지 전달/정리](public-read-backend-design.md). 구체 제약·역할·동시성·검증 계획의 최신 후보는 이 문서를 따른다.
- 생산자·소비자: Backend 공개 데이터 API → Expo Android 앱, Expo의 Supabase Access Token → Backend JWT 검증.
- 리뷰 대상: Frontend mackievboy, Backend jins091125-gif, Image hwangsiiii, Infrastructure·보안 seolwoom.

## 1. 근거와 상태 구분

| 구분 | 확인 내용 |
|---|---|
| 기존 기반 | [PR #15](https://github.com/mackievboy/quokka-ai-project/pull/15) 병합. PostgreSQL 직접 연결, 독립 JWT 검증기·Bearer 의존성이 있다. 현재 활성 API는 `GET /health`다. |
| 기존 인증 방향 | Supabase Auth와 Access Token Bearer 전달 방향은 [인증 합의 기록](auth-decisions.md)을 따른다. JWT 검증기는 아직 업무 API에 연결하지 않았다. |
| Frontend 확인 | [PR #16 코멘트](https://github.com/mackievboy/quokka-ai-project/pull/16#issuecomment-7213815344)에서 소비자·점주·관리자 Mock UI와 `/health` 준비, 실제 서버·OAuth 미연동을 확인했다. Bearer 인증·비로그인 공개 조회 우선·모바일 인증 협의·A → B → C → D 순서에 동의했다. 세부 필드·오류·ERD까지 승인한 것은 아니다. |
| 원격 자료 확보 | 최초 기준은 `18a63fd`였다. 이번 대조 기준은 보고된 `f3170fd516df16d197ca2dd98a0df65bfca96807` / Draft PR #19다. 확인 시 PR #19 head는 `d523f1565edcc6c8c1002f15ba729e3ef9694af1`이며 추가 차이는 점주 대시보드 헤더 한 파일이다. API·health 경계에는 두 커밋 간 차이가 없다. 소스를 읽기 전용으로 대조했고 Frontend 수정·설치·빌드는 하지 않았다. |
| 추가 Frontend 답변 | 사용자가 대화로 전달한 답변을 반영한 뒤, [PR #20 Frontend 댓글](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7269971388)로 D1·D3·D5 동의와 D2 조건부 동의를 확인했다. 타입·화면 전환 계획에 대한 동의를 실제 업무 API 연결 완료로 기록하지 않는다. |
| 이미지·인프라 답변 | [이미지 D4](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7270089578)는 공개 승인 매장 대표 이미지 파생본·교체/철회 방향에 동의했다. [인프라 D2·D4](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7270087874)는 cursor 초기 수치를 조건부 수용하고 키·캐시·저장 책임의 추가 결정을 요청했다. 구체적인 미확정 책임과 검증 기록은 9절을 따른다. |
| 후속 책임 답변 | Frontend R1·R5 동의/R6 조건부 동의, Image R1~R4 및 Backend 업로드 우선안 동의, Infra R1·R2·R5 동의와 R3 발급/R4 삭제 실행자 제안·R6 조건부 동의를 9절에 반영했다. Backend는 URL 발급 담당·Infra 정리 작업의 분담안을 수용하는 입장으로 최종 확인을 요청한다. 전달 방식·기간·원자성·실행 검증까지 확정한 것은 아니다. |
| C1~C6 답변 반영 | Image·Infra C1~C3 수용, Frontend C2 조건부/C3·C5·C6 수용, Infra C5 조건부/C6 수용을 확인했다. 시·도 하위 포함·시·군·구 정확 일치라는 Frontend C4 변경을 Backend가 수용하고 상세안으로 구체화했다. 새 DTO/썸네일 수치·권한/제약/복구 설계는 추가 리뷰 대상이다. |
| 신규 Backend 제안 | 전달받은 답변을 반영한 DTO·카탈로그·위치 선택·오류·논리 ERD 후보는 8절에 정리했다. Frontend 답변의 동의 범위를 넘어서는 새 세부안은 관련 담당자 검토 후 확정한다. |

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
| Frontend | `f3170fd` / PR #19를 비교 기준으로 갱신하고 head `d523f15`까지 API 경계가 동일함을 확인했다. 실제 테스트 앱의 빌드 커밋은 별도 확인 대상이다. |
| Frontend | PR #20의 D1·D3·D5 동의와 D2 조건부 동의를 기록한다. 아직 남은 필드 세부 제약·카탈로그·전환 구현과 9절의 검증 자료를 확인한다. |
| Frontend | package.json은 Expo `~58.1.0`, React Native `0.88.1`, React `19.3.0`을 선언한다. 실제 OAuth는 미연동이라는 보고 기준으로 development build·배포 앱의 로그인 검증 환경을 확인한다. |
| Backend·Frontend | 아래 후보와 Mock의 필드명·타입·필수/null·시간·가격·ID 차이를 표로 남기고 변환 책임과 전환 순서를 결정. |
| Infrastructure | 환경별 앱에서 접근 가능한 Backend HTTPS 주소·배포 커밋·테스트 데이터 제공 환경, TLS·로그·인증 설정 공급 담당. |

빈 목록·미입력·비공개·네트워크 장애를 모두 같은 값으로 처리하지 않는다.

### 확보한 Frontend 타입과 DTO 차이표 초안

근거 파일은 고정 커밋 [models.ts](https://github.com/mackievboy/quokka-ai-project/blob/f3170fd516df16d197ca2dd98a0df65bfca96807/frontend/src/api/models.ts),
[dataSources.ts](https://github.com/mackievboy/quokka-ai-project/blob/f3170fd516df16d197ca2dd98a0df65bfca96807/frontend/src/api/dataSources.ts),
[mockData.ts](https://github.com/mackievboy/quokka-ai-project/blob/f3170fd516df16d197ca2dd98a0df65bfca96807/frontend/src/api/mockData.ts)다.
차이표는 `f3170fd`의 실제 Mock/도메인 타입과 PR #20 댓글의 연동 계획을 대조한 것이다.
타입을 바꾸겠다는 답변을 실제 소스 변경·빌드·연동 완료로 해석하지 않는다.

| Frontend 현재 타입·동작 | Backend 후보·차이 | 협의·전환 책임 후보 |
|---|---|---|
| `FoodTruck.id`·`MenuItem.id`: string, Mock은 이름형 ID | 서버는 UUID 문자열 후보 | Frontend adapter가 문자열로 유지하고 서버 ID와 매핑. Mock ID를 DB 키로 고정하지 않는다. |
| `FoodTruck.category`, Mock 카테고리 목록의 `전체` | `category: {code, name}` 후보 | Frontend는 서버의 안정적 식별자와 한글 표시명을 제안했다. 실제 코드 목록·제공 방식은 8절 검토 대상. `전체`는 필터 생략 후보. |
| `distance: string` (`200m`, `1.2km`) | `distance_m: 정수 또는 null` 후보 | Frontend는 정보가 없으면 표시를 생략한다. Backend는 확인된 위치 좌표로만 계산하고 미제공 좌표를 0m로 만들지 않는다. |
| `open: boolean`, `area: string` | `is_open: boolean 또는 null`, `display_location` 후보 | Frontend는 true/false/null에 맞춘 타입 변경에 동의했다. 현재/다음 위치와 기본 활동 지역의 표시·필터 우선순위는 추가 협의한다. |
| `heroEmoji`, `heroColor`, `MenuItem.emoji` | 대표 이미지·`thumbnail_url` 후보 | Frontend는 이미지가 없으면 일러스트/플레이스홀더를 표시하고 공개 가능한 매장 대표 이미지 승인본을 출처로 제안했다. UI 꾸밈 필드를 DB에 복제하지 않는다. |
| `rating`, `reviewCount` | 첫 조회 DTO에서 제외 | Frontend는 실제 원천 확보 전 소비자 화면에서 숨기는 데 동의했다. 가짜 수치를 반환하지 않는다. |
| `FoodTruck.menus` 중첩, 별도 `MenuDataSource.listByTruckId`도 존재 | 목록에서 메뉴 요약 제외, 상세에서 별도 조회 | Frontend의 단계별 제안이다. 목록은 카드별 메뉴 호출 없이 제공하고 메뉴명 검색은 Backend에서 수행한다. |
| `MenuItem.price: number` | 정수 0=무료, null=미입력 | Frontend는 '가격 정보 없음' 표시와 null 메뉴 공개 허용을 제안했다. Backend 수용 후보·DB 제약은 8절에서 별도 검토한다. |
| `BusinessSchedule`: `date`, `startAt`, `endAt`, `place`, 매장 FK·좌표 없음 | store ID, timezone 포함 시작·종료 시각, 장소·좌표 후보 | 시간 표기·자정 넘는 회차·snake_case ↔ camelCase·좌표를 Frontend adapter와 함께 매핑한다. |
| `FoodTruckDataSource.list()`는 전체 배열, `getById()`는 null 반환 가능 | 필터·페이지가 있는 목록 envelope와 단건 404 후보 | 목록 인자·다음 페이지와 404→화면 없음 상태를 명시적으로 연결한다. 장애를 null/빈 배열로 숨기지 않는다. |
| `client.ts`는 configuration/timeout/network/http/invalid-response를 구분 | Backend 오류 code·필드·재시도 의미 미정 | HTTP 오류 body의 안전한 공통 코드와 프론트 로컬 통신 오류를 함께 매핑한다. |
| `dto/health.ts`·`adapters/healthAdapter.ts`, `errors.ts`가 추가됨 | 업무 DTO는 아직 없음. 오류의 code/fields를 읽는 경계는 존재 | `ApiClientError.backendCode/fields`로 전달한다. 업무 오류 enum·화면별 매핑·snake_case adapter 구현 완료와 구분한다. |
| favorites·advertisements 데이터 소스도 선언 | 이번 공개 조회 API 밖 | 목록의 찜하기 UI 요구는 기록하되 즐겨찾기 API·테이블·사용자별 찜 상태 필드를 추가하는 동의로 해석하지 않는다. 광고 통계도 제외한다. |

`client.ts`의 개발 주소 설정명은 `EXPO_PUBLIC_API_BASE_URL`이며 `health.ts`는 실제 `/health` 응답의
`status="ok"`를 검사한다. 이 변수는 앱에 공개되는 서버 주소용이고 비밀정보를 넣지 않는다.
확인한 `f3170fd`와 head `d523f15`의 주소 설정은 HTTP와 HTTPS 모두를 허용한다. HTTP 주소가 설정 가능한 현재 동작을
보호 API의 Bearer 전송 허용으로 해석하지 않는다. HTTPS 전용 토큰 전송 제한은 보호 API 연결 전 구현·검증할 항목이다.
Android Expo Go의 임시 HTTPS 실접속은 담당자 성공 보고가 있다. 소스 대조·성공 보고·직접 실행을
구분한 근거는 9.2를 따른다. OAuth·업무 DTO의 런타임 검증 완료로 보고하지 않는다.

## 3. 첫 공개 조회 API 제안

### 경로와 조회 조건

Frontend는 아래 4개 GET 경로 구조와 1차 목록·검색·상세, 2차 메뉴·일정 조회 순서에 동의했다.
`{id}`와 `{store_id}`는 같은 매장 식별자를 가리키는 표기 차이다. 버전 prefix·실제 DTO는 미합의이며 현재 호출 가능한 경로가 아니다.
소비자 공개 조회는 로그인 없이 제공하고 점주 관리 API와 응답 Schema를 분리한다.

| Method·경로 후보 | 목적 | 협의할 요청·결과 |
|---|---|---|
| `GET /stores` | 목록·검색 | `q`, `category`, `region`, 기준 좌표·거리 조건, `open_now`, `sort`, `limit`, `cursor` 후보. 공개 매장 요약과 다음 페이지 cursor. |
| `GET /stores/{store_id}` | 상세 | 공개 매장 기본 정보. 존재하지 않거나 비공개인 매장은 동일한 404로 표시하는 방향에 Frontend 동의. |
| `GET /stores/{store_id}/menus` | 메뉴·가격 | 공개·판매 가능한 메뉴. 판매 중지·품절 표시와 순서 확인 필요. |
| `GET /stores/{store_id}/sessions` | 영업 일정·위치 | `from`, `to` 후보. 공개 영업 회차의 시간·장소·좌표·상태. 여기서 session은 인증 세션과 별개다. |

- Frontend는 기본 최신순·좌표 제공 시 거리순 선택, `limit=20`·상한 100, `items/next_cursor`와 추가 로딩에 동의했다.
  `(created_at, id)`의 세부 정렬과 opaque cursor의 검증·일관성 규칙은 Backend 제안이다.
  검색 기본 후보는 공개 매장명·메뉴명이며 검색어 길이 상한 100자, 앞뒤 공백 제거 후 빈 값은 목록 조회로 제안한다.
  메뉴명 매칭 시 같은 매장이 중복되지 않게 한다. 카테고리·지역·현재 영업·대표 이미지는 Frontend 요청에 따라 계약 후보에 포함한다.
  `region` 수동 지역 검색은 위치 권한 없이 사용할 수 있게 한다. 좌표 기반 거리 검색·거리순은 좌표가 있을 때의
  별도 조건으로 둔다. 지역·좌표 동시 지정 의미·정렬 키·cursor 호환성은 구현 전에 합의한다.
  별도 반경 필터를 첫 범위에서 제외하는 Backend 안은 8절에서 검토한다.
  위치 권한 거부를 공개 조회 접근 거부로 처리하지 않는다. 미제공 좌표를 임의 좌표나 0m로 대체하지 않는다.
- `open_now` 필터와 목록·상세의 영업 표시에는 같은 서버 판단을 사용한다. 일정 기본 계산 위에 점주의 임시 휴무·
  조기 종료를 우선 적용하며 시각 경계·일정 없음·판단 불가·취소·중복 회차 처리와 갱신 시점은 상세 계약으로 정한다.
- 영업 범위는 RFC 3339 시각의 `[from, to)`와 겹치는 회차 조회를 제안한다. 최대 조회 범위·건수·페이지 방식은
  구현 전에 합의한다. 한쪽만 전달한 경우·미입력 시 기본 기간·잘못된 범위의 오류도 함께 결정한다.
- 응답 envelope는 목록의 `items`·`next_cursor`와 단건 `{item}`, `error.code/message/fields`에 Frontend 동의를 확인했다.
  전체 필드 제약·공통 명세 승격과 런타임 오류 변환은 별도 단계다.
  빈 목록은 정상 결과, DB·네트워크 장애는 오류로 구분한다. `next_cursor=null`은 마지막 페이지라는 후보 의미다.

### 응답 필드 후보

표의 필수·의미는 **제안**이다. 화면별 필요성을 확인한 뒤 공식 Schema에 고정한다.

| DTO 후보 | 필드·타입·의미 |
|---|---|
| 공개 매장 | `id`, `name`, `category: {code, name}`, `thumbnail_url`, `is_open`, `display_location`, `distance_m`이 목록 후보. 상세에서 `description`·현재/다음 회차 요약을 추가하는 안은 8절에서 검토한다. 공개 가능한 이미지 URL만 반환하고 내부 객체 키·비공개 원본은 노출하지 않는다. |
| 공개 메뉴 | `id`, `store_id`, `name`, `price: 0 이상 정수 또는 null`, `currency: "KRW"` 후보. Frontend의 null 메뉴 공개 제안을 Backend 수용 후보로 반영하되 DB 제약·품절 정책은 검토가 필요하다. |
| 공개 영업 회차 | `id`, `store_id`, `start_at`, `end_at`, `place_name`, `latitude`, `longitude` 후보. 시각은 timezone 포함, 종료는 시작 뒤. 좌표는 위도 -90~90·경도 -180~180의 쌍으로 전달한다. 장소·좌표 미정 허용 여부를 확인한다. |

매장·메뉴·회차 ID는 이름·사업자번호·사용자 ID와 구분한다. 시간은 UTC 저장 및 timezone 포함 ISO 8601 응답,
앱은 Asia/Seoul 표시를 우선 제안한다. Frontend는 `is_open`의 true/false/null과 timezone 포함 일정 처리에 동의했다.
세부 시간 경계·중복 회차·휴무 적용 규칙은 Backend 제안으로 남기며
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
      "category": {"code": "example-snack", "name": "분식"}
    }
  ],
  "next_cursor": null
}
```

위 예시는 핵심 필드만 담은 축약 예시이며 `example-snack`은 가상 코드다. 전체 필수/null 후보는 8절을 따른다.
Frontend 제안에 따라 1차 목록에서 메뉴명·가격 요약을 제외하고 기본 카드 정보와 서버 영업 상태를 제공한다.
각 카드에서 상세 API를 반복 호출하는 구조를 기본으로 만들지 않는다.
사업자번호·대표자명·인증 사용자 ID·권한 관계·관리 메모·검증 원문은 공개 DTO에 포함하지 않는다.
공개 여부 판단과 공개 컬럼 투영은 서버·DB에서 검증하고 DB row 전체를 직렬화하지 않는다.

### 실패 의미 후보

조회 성공 200, 입력 오류 400 우선안, 매장 없음/비공개 동일 404와 오류 envelope에 Frontend 의견을 확인했다.
입력 오류 400은 Frontend 선호와 Backend 안이 일치한 상태이며 공식 공통 명세·실제 예외 변환은 아직 없다.
보호 API의 토큰 누락·무효는 401, 권한 부족은 403 또는 존재 은닉 404 후보다.
JWKS 조회 장애는 토큰 무효와 구분해 장애로 반환하고 세션 삭제·갱신 반복을 유발하지 않도록 한다.
HTTP 상태·오류 코드·필드·재시도 가능성은 Frontend와 합의한 뒤 구현한다.

## 4. 최소 ERD 후보

아래는 관계와 데이터 경계를 논의하기 위한 논리 모델이다. SQL·실제 테이블·타입·제약을 생성하지 않는다.
MVP의 매장당 차량 한 대·동시 한 회차는 Frontend C5가 수용했다. 복수 차량 확장·사업자 다중 매장 정책은 별도 범위다.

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

초기 Frontend의 수동 심사 중심 흐름은 과거 기록이다. `f3170fd`에는 `business-verifying`·
`ownership-verifying` 후 `approved`로 가는 자동 승인 Mock과 `needs-review`·`pending-review`·
`supplement-requested`·`rejected`·재신청 상태가 있다. 실제 국세청·운영 권한 확인이나 서버 인가 구현은 아니다.
미신청을 row 부재로 나타낼지, 제출·재신청 버전과 이력을 어떻게 보존할지는 후속 설계한다.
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
지역/카테고리 식별자·회차별 휴무·공개 대표 이미지 참조의 추가 논리 모델 후보와
1차 메뉴명 검색에 필요한 데이터 선행 조건은 8절에 보완했다. SQL·공용 ERD는 생성·수정하지 않는다.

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
| A. 계약 협의 | `f3170fd` / PR #19 소스와 PR #20 담당자 답변의 차이표 검토, 공개/비공개 경계·최소 ERD·첫 API 합의. 모바일 인증 상세는 별도 후속 협의 | Frontend·Backend, 인프라·보안 리뷰 |
| B. 접속 확인 | Infra가 ngrok→NGINX→backend 경로와 Mac 15:24:34/okhttp 3건 HTTP 200을 로그 대조해 보고. 배포 기록상 19d9bdf이나 이미지 Git SHA 라벨 없음. Android 성공 화면과 정확한 요청·기기/앱 대조는 미완료 | Infrastructure·Frontend·Backend |
| C. 첫 공개 조회 | 승인된 ERD·Migration·권한으로 목록·검색·상세, 이어 메뉴·영업 조회 구현. 가상 데이터·명세·동일 커밋을 공유해 화면별 Mock 교체 | Backend → Frontend |
| D. 점주 관리 | JWT를 보호 API에 연결, 매장 권한·RLS·사용자 문맥 격리 및 타 매장 접근 차단 검증 후 매장·메뉴·일정 쓰기 연결 | Backend·Frontend, 인프라·보안 리뷰 |

[인프라 코멘트](https://github.com/mackievboy/quokka-ai-project/pull/16#issuecomment-7214639933)에 따르면
기존 GCP 확인은 서버 내부 `127.0.0.1:8002`의 `/health` 결과다. 이를 Android 외부 접속이나 HTTPS 검증 완료로 보고하지 않는다.
B 단계에서는 앱의 localhost와 PC/팀 서버 주소를 구분하고 위 HTTPS 주소를 앱에 설정해 확인한다.
배포한 Backend 커밋·앱 빌드·기기/에뮬레이터 구분·확인 시점·HTTP 상태·응답 JSON을 결과로 기록한다.
이후 [Frontend 댓글](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7269971388)에서
Android Expo Go 실기기·임시 Cloudflare HTTPS를 통한 `/health` 성공 화면 확인이 보고됐다.
따라서 현재 상태는 **성공 보고 확보 / 세부 실행 근거 대조 대기**다. 이 문서 작성자가 기기·서버에 직접 재접속한 결과가 아니다.
이후 Mac curl과 Android 앱 성공이 별도 보고됐고, Infra가 ngrok→NGINX→backend:8000 경로/컨테이너와
요청 로그를 대조했다. 배포 기록상 소스는 19d9bdf지만 이미지 Git SHA 라벨은 없으므로 빌드 SHA 직접 증명과 구분한다.
Android 성공 화면에 해당하는 요청/기기/앱 근거는 미완료다. 상세 이력은 9.2에 분리하며 B단계를 완료로 표시하지 않는다.
`/health` 성공은 보호 API 인증·인가 완료와 구분한다.

임시 Quick Tunnel과 ngrok 계정의 재사용 개발 주소를 구분한다. 팀 도메인의 관리형 Cloudflare origin·재부팅 후 복구 검증은 별도다.
인프라 준비는 계약 협의와 병행하고,
완료 날짜는 첫 API 범위와 실행 환경을 합의한 뒤 정한다. 관리자 UI 구현은 서버 관리자 권한 구현 완료를 뜻하지 않는다.
관리자 API·광고 생성·예약·QR·점주 개인 SNS 연동을 첫 조회 범위에 추가하지 않는다.

검증 계획은 공개 정상/빈 목록/페이지 경계/검색 중복/다른 날짜·시간대·좌표·0원·비공개 필드 비노출,
인증 누락·위조·만료·키 장애, 앱 복귀·취소·재시작·갱신 경쟁, 점주 A의 매장 B 접근 차단을 포함한다.
보호 API 연결 전 가짜 토큰과 가짜 전송 계층으로 합의한 HTTPS Backend에만 Bearer가 전달되는지 확인한다.
HTTP 주소와 허용하지 않은 host·port·scheme, 외부 이미지 URL·다른 origin 리다이렉트에는 Bearer가 전달되지 않아야 한다.
실제 토큰을 HTTP로 보내 확인하지 않으며 프론트 구현·검증 결과는 담당자와 별도로 기록한다.
운영 DB·실제 개인정보·유료 API 호출 없이 가상 데이터·Mock으로 먼저 확인하고 실제 통합 환경 검증을 별도 기록한다.

## 7. 리뷰 체크리스트와 공통 계약 반영

체크된 항목은 확인 근거의 기록이다. 추가 Frontend 답변으로 일부 방향 동의를 받았어도
새 Backend DTO·정책·ERD의 전체 합의가 필요한 항목은 완료로 표시하지 않는다.

- [x] Frontend 댓글로 Bearer·공개 조회 우선·모바일 인증 협의·A → B → C → D 방향 동의를 확인했다.
- [x] 사용자에게 Android·카카오 우선, 점주 공개 선택, 일정 기본 계산과 임시 휴무·조기 종료 우선 방향을 확인했다.
- [x] 원격 `codex/android-ui` / `18a63fd`의 타입·데이터 소스·Mock을 읽고 첫 차이표를 작성했다.
- [x] 인프라 코멘트의 B단계 HTTPS 접속 완료 조건과 Bearer 전송 제한 검증 계획을 기록했다.
- [x] 사용자가 전달한 추가 Frontend 답변의 경로·단계·페이지·영업 표시 동의와 미입력·위치·대표 이미지 제안을 구분해 기록했다. GitHub 승인·소스 변경 검증과는 별개다.
- [x] PR #20의 Frontend D1·D3·D5 동의·D2 조건부 동의, Image D4 동의와 Infra D2·D4 조건부 동의를 근거 링크와 함께 반영했다.
- [x] `f3170fd` / PR #19 및 head `d523f15`의 API/health 경계를 읽기 전용으로 대조했다. 타입 전환·빌드 완료 검증은 아니다.
- [x] Android Expo Go·임시 HTTPS `/health` 성공 보고를 기록했다. B단계의 세부 근거 대조는 미완료다.
- [x] Frontend·Image·Infra의 R1~R6 후속 답변, 요청별 HTTPS 추가 보고와 남은 선택지를 9~10절에 반영했다.
- [x] C1~C6 최신 답변과 지역 계층 변경 수용 답변을 반영하고 Backend DTO·ERD·RLS·이미지 전달/정리 상세안을 작성했다. 실제 구현/DB 검증 완료는 아니다.
- [ ] Frontend 전환 구현과 세부 필드 제약·카탈로그·키/캐시 정책까지 전체 검토를 완료했다.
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

## 8. 첫 공개 조회 계약 상세 후보 — 답변 반영·잔여 검토

기록일: 2026-11-30. 최초 근거는 사용자가 대화로 전달한 답변이며 중복 문단은 한 번만 반영했다.
이번 갱신은 PR #20의 담당자 댓글과 `f3170fd` / PR #19 소스 대조를 추가로 반영한다.
아래와 9절의 동의는 각 담당자의 명시 범위에 한정하며 공식 공통 계약·실제 연동 완료를 뜻하지 않는다.
**DTO·테이블·정책 구현은 아직 없으며 동의 항목과 조건부/미결정 항목을 구분한다.**

### 8.1 전달받은 답변과 반영 상태

| 항목 | Frontend 답변 | 이번 문서 반영 | 남은 검토 |
|---|---|---|---|
| 경로·순서 | 4개 GET 경로와 1차 목록·검색·상세, 2차 메뉴·일정에 동의. Mock 데이터 소스를 단계별 교체. | 연동 순서와 경로 구조의 방향 동의로 기록. | 버전 prefix·실제 DTO·각 API의 오류/상한. |
| 목록 카드 | 매장명·카테고리·이미지·지역·거리·영업 상태·찜하기 UI. 메뉴 요약은 1차 제외 제안. | 메뉴 배열·가격 요약은 목록에서 제외하는 Backend 안으로 반영. | 찜하기 UI는 유지하되 즐겨찾기 API·테이블·사용자별 찜 필드는 이번 범위 밖. |
| 미입력 | 0=무료, null='가격 정보 없음'. 가격 미입력 메뉴 공개 허용 제안. | Backend도 공개 허용을 우선안으로 제안. | 공개/판매 조건·가격 상한·DB 제약. |
| 대체 표시 | 이미지 없음은 일러스트/플레이스홀더, 거리 없음은 생략, 지역 없음은 '지역 정보 없음'. | API는 null을 반환하고 문구·기본 이미지는 앱에서 표시하는 안. | 상세 DTO와 이미지 승인·철회. |
| 평점·리뷰 | 실제 원천 확보 전 소비자 화면에서 숨기는 데 동의. | 첫 공개 조회 DTO에서 제외. | 가짜 평점·리뷰 수를 채우지 않음. |
| 지역·거리 | C4 변경 수용: 시·도 하위 포함, 시·군·구 정확 일치, 부모 code/level 필요. | 단일 선택 위치만 필터링, 현재 A 선택 중 다음 B 제외 유지. Backend가 상세안 작성. | 실제 지역 코드 목록·선택지 제약/Frontend 매핑 검토와 구현. |
| 페이지 | 20/100·추가 로딩·초기화·중복/늦은 응답 방지, 페이지별 현재 데이터 조회의 MVP 수용. | 2048자·첫 발급부터 10분은 Frontend·Infra 조건부 초기값. 연속 조회로 연장하지 않음. | 실측 조정·서명 키 관리/회전·페이지 변동의 UI 검증. |
| 영업 | D3 동의. 시작 포함/종료 제외, 기본 7일/최대 31일, 중복 회차 판단 불가·빈 기간 구분 수용. | true/false/null·휴무 우선·다음 안내 상세 우선 유지. | 휴무·조기 종료 저장 모델·겹침 제약·실제 상태 계산 검증. |
| 오류 | D5 동의. 조회 입력은 400 선호, error.code/message/fields와 INVALID_CURSOR 재조회 수용. | 모르는 code의 안전한 기본 안내 포함. | 공통 명세·code별 제약·런타임 오류 변환/화면 매핑 구현. |
| 썸네일 | Frontend·Image·Infra가 Backend 공개 결정·업로드 방향에 동의. URL 발급과 정리 실행 분담은 후속 제안. | 승인 파생본·교체 실패/철회 예외 유지, Backend 발급·Infra 정리 작업안을 Backend가 수용하는 입장. | 전달/TTL·보관/재시도·삭제 경쟁·캐시 지연은 9.3 및 10절 최종 확인. |
| 모바일 인증 | 별도 협의. Cloudflare 앱 성공 및 Mac curl/Android의 ngrok 접속 성공 추가 보고. | 5절 유지, 기존 GCP 기록과 두 ngrok 요청을 9.2에서 분리. | ngrok 대상·기기/앱·실행 SHA·요청 근거 대조와 HTTPS 전용 Bearer 검증. |

일정 목록이 비면 앱은 '등록된 영업 일정이 없어요', is_open이 null이면 '영업 정보 없음'으로
표시한다는 답변을 기록한다. 기간 조회 결과가 비었다는 이유만으로 실제 일정 등록 자체가 없다고
단정할 수는 없다. Frontend는 PR #20에서 이 구분에 동의했으며 실제 화면 문구·전환 구현은 후속 검증한다.

### 8.2 요청·응답 DTO 후보 (D1)

공통 이름 규칙은 snake_case를 제안한다. Frontend adapter에서 기존 camelCase·문자열 거리 표시로
변환하며 Mock 타입을 서버 DTO에 그대로 복제하지 않는다. 모든 아래 필드는 응답 키를 항상 포함하고,
허용된 정보 부재만 null로 표현하는 안이다. 단건은 {item}, 목록은 {items, next_cursor}로 제안한다.
단건 envelope와 category/display_location 구조에는 PR #20에서 Frontend의 명시적 동의를 확인했다.
소스의 업무 DTO·타입 전환은 아직 없고 세부 제약·공통 계약 승격은 별도다.

| DTO | 필드·타입 후보 | 의미·null 조건 |
|---|---|---|
| 매장 목록 항목 | id: UUID 문자열, name: 문자열 | 필수·null 불가. |
| 매장 목록 항목 | category: {code: 문자열, name: 문자열} | 안정적 식별자와 한글 표시명. null 불가를 우선안으로 제안. 허용 목록은 D2 검토. |
| 매장 목록 항목 | thumbnail_url: HTTPS URL 문자열 또는 null | 공개 가능한 매장 대표 이미지 파생본. 앱 기본 이미지 URL을 대신 채우지 않음. |
| 매장 목록 항목 | is_open: boolean 또는 null | true=영업 중, false=영업하지 않음, null=영업 정보 없음. |
| 매장 목록 항목 | display_location: 위치 객체 또는 null | 현재/다음 영업 장소와 기본 활동 지역의 출처를 구분. 위치·지역 정보가 모두 없으면 null. |
| 매장 목록 항목 | distance_m: 0 이상 정수 또는 null | 선택 위치까지의 거리. 계산 후 미터 단위 반올림 후보. 좌표 미제공·계산할 위치 없음은 null. |
| 위치 객체 | source: current_session / next_session / base_region | Backend가 선택한 출처를 나타내는 enum 후보. 실제 차량 실시간 추적 정보가 아님. |
| 위치 객체 | region: {code, name} 또는 null, place_name: 문자열 또는 null | region은 위치가 속한 지역. 기본 활동 지역을 실제 영업 장소처럼 표시하지 않음. |
| 위치 객체 | latitude, longitude: 유한한 수치 또는 null | 위도 -90~90·경도 -180~180. 좌표는 둘 다 값이 있거나 둘 다 null. base_region이면 둘 다 null. |
| 매장 상세 추가 | description: 문자열 또는 null | 목록의 기본 필드에 소개를 추가. |
| 매장 상세 추가 | current_session, next_session: 공개 회차 객체 또는 null | 오늘/다음 영업 안내용 단일 회차 요약. 전체 메뉴·향후 일정 배열은 별도 API로 조회. |
| 공개 메뉴 | id, store_id: UUID 문자열, name: 문자열 | 소속 매장의 공개 메뉴만 반환. |
| 공개 메뉴 | price: 0 이상 정수 또는 null, currency: KRW | 0은 무료, null은 미입력. bool·실수·문자열 가격의 자동 변환 금지 후보. 상세안의 100000000 상한은 새 Backend 리뷰 후보. |
| 공개 메뉴 | is_sold_out: boolean | 품절 메뉴도 공개하되 품절을 표시하는 Backend 후보. 판매 중지/비공개/삭제 메뉴는 제외. |
| 공개 회차 | id, store_id: UUID 문자열, start_at, end_at: ISO 8601 문자열 | timezone 포함, 종료 > 시작. end_at에는 확정 조기 종료를 적용하는 후보. 응답 UTC·앱 Asia/Seoul 표시. |
| 공개 회차 | region: {code, name} 또는 null, place_name: 문자열 또는 null, latitude, longitude | 장소·지역·좌표 미정 허용 후보. 좌표 쌍 규칙은 위치 객체와 같음. |

목록에서 description·메뉴 배열·가격 요약·current_session/next_session 객체·평점·리뷰 수·is_favorite는
반환하지 않는 안이다. 목록의 다음 위치 표시는 source로 구분하되 다음 영업의 날짜·시간 안내는
상세에서 먼저 제공한다. 매장 상세의 current_session/next_session 요약도 1차 데이터 준비가 필요하며,
2차는 전체 메뉴·일정 조회 API의 화면 연결 순서를 뜻한다. API 필수/null은 DB 제약을 확정하지 않는다.
메뉴 목록은 display_order ASC, id ASC를 제안한다. 표시 순서는 0 이상 정수·미설정 기본 0 후보이며,
목록 limit/cursor와 공개/품절 조건을 포함해 D1에서 검토한다.

다음은 전체 목록 항목의 가상 예시다. 코드·이름은 실제 카탈로그가 아니며 가짜 평점·거리는 없다.

```json
{
  "items": [
    {
      "id": "11111111-1111-4111-8111-111111111111",
      "name": "예시 푸드트럭",
      "category": {"code": "example-snack", "name": "분식"},
      "thumbnail_url": null,
      "is_open": null,
      "display_location": {
        "source": "base_region",
        "region": {"code": "example-region", "name": "예시 활동 지역"},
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

다음은 매장 상세의 전체 후보 예시다. 가상 기준 시점은 2026-11-30이며, next_session은 한국 시각으로
12월 1일 22:00~12월 2일 02:00인 회차다. 좌표가 미정인 다음 위치의 거리를 만들어 넣지 않는다.

```json
{
  "item": {
    "id": "11111111-1111-4111-8111-111111111111",
    "name": "예시 푸드트럭",
    "category": {"code": "example-snack", "name": "분식"},
    "thumbnail_url": null,
    "is_open": false,
    "display_location": {
      "source": "next_session",
      "region": {"code": "example-region", "name": "예시 영업 지역"},
      "place_name": "예시 공개 장소",
      "latitude": null,
      "longitude": null
    },
    "distance_m": null,
    "description": null,
    "current_session": null,
    "next_session": {
      "id": "44444444-4444-4444-8444-444444444444",
      "store_id": "11111111-1111-4111-8111-111111111111",
      "start_at": "2026-12-01T13:00:00Z",
      "end_at": "2026-12-01T17:00:00Z",
      "region": {"code": "example-region", "name": "예시 영업 지역"},
      "place_name": "예시 공개 장소",
      "latitude": null,
      "longitude": null
    }
  }
}
```

메뉴 예시는 '가격 없음'을 무료나 0원으로 바꾸지 않는 Backend 수용 후보를 보여준다.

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

### 8.3 카테고리·지역 식별자와 검색 입력 후보 (D2)

- category·region은 표시명과 별개의 불변 code를 사용하고 응답은 {code, name}으로 제안한다.
  검색 파라미터 category·region에는 code를 넣는다. 이름 변경이 code 변경을 요구하지 않으며
  앱의 '전체'는 파라미터 생략으로 처리한다. Backend가 초기 목록/코드 매핑을 관리하는 안이다. 실제 전체 코드 원천/Seed 검증은 후속 작업이다.
- 선택지 제공의 우선 후보는 읽기 전용 GET /store-filter-options와 {categories, regions} 응답이다.
  지역은 region_parent로 직접 하위 선택지를 요청한다. Frontend의 시·도 → 시·군·구 요구를 수용하고
  {code,name,parent_code,level}과 catalog_version을 제공하는 상세안을 작성했다. 필드/항목/바이트 상한은 새 리뷰 후보다.
  4개 업무 경로 외의 추가 메타데이터 계약이며, Frontend C4 동의와 Backend 상세안을 공통 명세 확정으로 확대하지 않는다.
  대안은 버전을 맞춘 앱 내 카탈로그다. 첫 페이지의 매장 결과에서 선택지를 추출하면 빈 지역이나
  다음 페이지의 카테고리를 누락하므로 선택지 전체의 근거로 사용하지 않는 안이다.
- q는 앞뒤 공백 제거 후 최대 100 Unicode code point, 빈 값은 검색 필터 없음으로 제안한다.
  매장명 또는 공개 메뉴명 부분 일치이며 매장 중복은 반환하지 않는다. SQL 패턴/정렬식을 입력으로
  받지 않고 %, _ 같은 검색 입력은 리터럴로 취급하는 안이다. 매장명/메뉴명은 OR, 다른 필터는 AND다.
- region과 좌표를 함께 지정하면 먼저 아래 선택 위치의 지역을 필터링하고 그 위치까지 거리를 계산한다.
  좌표는 쌍으로 받고 유한값·범위를 검사한다. GPS 권한이 없어도 q/category/region/open_now 조회는 가능하다.
- open_now는 true일 때만 is_open=true로 제한, 생략/false는 영업 필터 없음이다. Frontend가 C6에서 이 의미를 수용했다.
- 알 수 없는 code·좌표 한쪽 누락·잘못된 타입·중복 query 파라미터·허용하지 않은 sort는 입력 오류 후보다.
  허용 code의 폐기/대체·카탈로그 버전 불일치 처리도 구현 전에 결정한다.

### 8.4 표시 위치·지역 필터·거리의 단일 기준 후보 (D2)

한 요청에서 서버 기준 시각 now를 한 번 정하고 다음 순서로 **한 곳**을 선택하는 Backend 안이다.

1. 실제 영업 중이면 해당 확정 회차의 공개 위치를 선택한다.
2. 영업 중이 아니면 취소·전체 휴무를 제외한 다음 확정 회차 중 시작 시각이 가장 이른 회차를 선택한다.
   '다음'은 now 이후 회차이며 오늘에 한정하지 않는다. 탐색 기간을 제한할지는 별도 검토한다.
3. 사용할 현재/다음 회차가 없으면 기본 활동 지역을 선택한다. 지역 중심 좌표를 영업 좌표로 만들지 않는다.
4. 선택한 회차의 장소·지역·좌표가 모두 미정이면 display_location=null이다. 좌표가 없다는 이유로
   다음 회차나 다른 지역의 좌표를 대신 사용하지 않는다. 일부 정보만 있으면 해당 정보와 null 좌표를 반환한다.

region 필터는 이 선택 결과의 region code에 적용하는 안이다. 과거/미선택 미래 회차 또는 기본 활동 지역을
동시에 OR 검색하지 않는다. C4 변경에 따라 **시·도 선택 시 해당 부모와 소속 시·군·구 포함, 시·군·구 선택 시 정확 일치**로 수정했다.
코드 접두사가 아니라 카탈로그 parent_code/level로 확장한다. 기본 활동 지역이 시·도만 있으면 특정 구 소속을 추정하지 않는다.
지역 변경은 [Backend 답변](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7274446097)과 상세안 3절을 따른다.
앱은 next_session을 '예정 위치', base_region을 '기본 활동 지역'으로 구분해 현재 영업 위치로 오해하지 않게 한다.

거리는 요청 기준 좌표와 선택한 **확정 회차의 좌표**가 모두 있을 때만 계산한다.
base_region·미정 좌표는 distance_m=null이고 앱은 거리 표시를 생략한다. 거리순은 기준 좌표가 없는 요청을
입력 오류로 처리하고, 각 매장의 거리 미상 항목은 마지막에 두는 안이다. 0은 실제 계산값의 반올림 결과일 때만
가능하며 정보 부재의 대체값으로 쓰지 않는다. 첫 범위에서 별도 반경 필터를 추가하지 않는 안을 제안한다.

예를 들어 A 지역에서 영업 중이고 다음 회차가 B 지역이면 A 필터에만 포함한다. 현재/다음 일정이 없고
기본 활동 지역이 C이면 C 필터에 포함하되 거리와 정확한 영업 위치는 제공하지 않는다.
이는 [Frontend의 확인 질문에 대한 Backend 답변](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7270313215)으로
명시했다. 현재 A를 선택한 동안 B 지역 검색에서는 제외되며 영업 종료 후 다음 B를 선택하면 B 필터에 포함한다.
현재 회차의 좌표가 없고 다음 회차에 좌표가 있어도 현재 회차의 거리는 null이다.
동시에 여러 유효 회차가 있어 선택 불가능한 경우는 8.6의 중복 처리 후보를 먼저 적용한다.

### 8.5 정렬·cursor·Frontend 데이터 소스 전환 후보 (D1·D2)

| 항목 | Frontend 동의/요구 | Backend 세부 제안 |
|---|---|---|
| 기본 정렬 | 최신순 | sort=newest(생략 기본값), created_at DESC, id DESC. 공개 여부를 매 페이지 다시 확인. |
| 거리순 | 좌표 제공 시 선택 | sort=distance. 알려진 거리 먼저, distance_m ASC, id ASC. 거리 미상은 뒤에 두고 id ASC. 정렬과 cursor에는 응답과 같은 반올림된 미터값 사용. |
| 페이지 크기 | 기본 20, 최대 100 | limit은 1~100의 정수. 메뉴/일정도 같은 상한 후보. |
| 목록 응답 | items/next_cursor와 상세 item에 동의 | items는 배열, 마지막은 next_cursor=null. 전체 필드 제약은 별도 검토. |
| 조건 변경 | 검색·지역·카테고리·영업 필터·정렬 변경 시 초기화 | 좌표·limit 변경도 cursor를 비우는 안. 서버는 정규화된 조건·sort·limit을 cursor와 결합해 검증. |
| 추가 로딩 | 하단 추가 로딩, 중복·늦은 응답 방지 | 앱은 ID로 중복 표시 방지, 요청 조건/세대를 비교해 이전 응답 폐기. UI 구현 완료를 뜻하지 않음. |

cursor는 opaque 문자열로 최대 2048자·유효기간 10분을 초기 후보로 둔다. Frontend·Infra는 이를 수용하되
실제 크기·모바일 추가 로딩 검증 후 조정 가능한 값으로 유지하자는 조건을 남겼다. 형식·버전·마지막 정렬 키·조건
일치와 무결성을 검사하고, 임의의 SQL·사용자 권한 증명으로 사용하지 않는다. 무결성 키 관리·실제 수치는
인프라/보안과 검토하며 설정이나 secret을 이번 문서 작업에서 추가하지 않는다. 만료·손상·조건 불일치는
INVALID_CURSOR로 첫 페이지 재조회를 안내하는 안이다.
경로·store_id·from/to 등 리소스/기간 조건도 결합해 매장·API 간 cursor 재사용을 거부하는 후보다.
유효기간은 첫 페이지에서 발급한 시점부터 계산하고 후속 페이지마다 연장하지 않는 안으로 제안한다.

MVP 우선안은 **페이지별 현재 데이터를 조회하는 방식**이다. 고정 시각·고정 결과 스냅샷을 약속하지 않는다.
회차/위치·공개 여부가 바뀌면 거리·영업 필터가 바뀌어 항목 중복 또는 누락이 생길 수 있고,
앱의 중복 제거만으로 누락까지 복구되지는 않는다. 새로고침은 cursor를 비우고 최신 조건으로 조회한다.
Frontend는 PR #20에서 이 방식을 MVP로 수용하고 ID 중복 제거·조건 변경 시 초기화 계획을 답변했다.
고정 결과 snapshot은 첫 범위의 보장으로 추가하지 않는다. 실제 앱 구현·검증은 별도다.
키는 Supabase JWT 키와 분리한 서버 전용 secret을 제안하며, 환경별 분리·인스턴스 간 일치·교체 시
기존 cursor 처리와 query의 cursor/사용자 좌표 로그 제외를 구현 전에 합의한다. 키 설정은 이번에 추가하지 않는다.

### 8.6 영업·일정·휴무 후보 (D3)

| 조건 | is_open 후보 | 추가 처리 |
|---|---|---|
| 확정 회차의 start_at <= now < end_at | true | 회차의 취소·휴무·조기 종료를 먼저 적용. 시작 포함·종료 제외에 Frontend 동의. |
| 확정된 임시 휴무 또는 조기 종료 이후 | false | 공개 예정으로 정상 안내하지 않음. |
| 미래 회차만 있거나 등록된 유효 회차가 모두 종료됨 | false | next_session은 가장 이른 다음 확정 회차. 취소 회차는 제외. |
| 취소·전체 휴무 회차만 등록됨 | false | 정상 영업 예정으로 사용하지 않으며 next_session도 해당 회차를 제외. |
| 실제 등록 일정이 없거나 미정임 | null | '영업 정보 없음'. 특정 조회 기간의 빈 배열과 구분. |
| 동시에 여러 회차가 유효함 | null | 임의 회차를 선택하지 않고 current_session·display_location·distance_m도 null로 제안. 내부 데이터 정정 필요. |
| DB 장애 | 정상 DTO 반환 안 함 | null/false·빈 목록으로 장애를 숨기지 않음. |

1차 논리 모델은 매장당 동시에 한 영업 회차만 허용하는 안을 제안한다. 다중 차량·동시 영업이 필요하면
차량 관계와 선택 규칙부터 다시 정한다. 중복 방지의 실제 DB 제약·적용 방식은 ERD 검토 전 확정하지 않는다.

휴무는 우선 **회차 전체의 임시 휴무**, 조기 종료는 해당 회차 안의 확정 종료 시각으로 제안한다.
회차 단위로 적용하고 조기 종료 시각은 시작 뒤·예정 종료 이하여야 한다. DB의 예정 종료는 보존하되
공개 DTO의 end_at에는 확정 조기 종료 시각을 적용하는 안이다. 위 시간 판단과 아래 기간 겹침 조회도
이 유효 종료 시각을 사용한다. 예정 종료도 화면에 필요하면 별도 필드를 검토한다.
current_session은 실제 영업 중인 경우에만 제공하고 다음 회차 요약은 전체 휴무/취소를 제외한다.
부분 시간 휴무 후 재개·매장 전체에 걸친 휴무가 필요하면 표현과 우선순위를 별도 합의해야 한다.
사용자의 '휴무/조기 종료 우선' 방향에 대한 세부 모델 후보이지, 그 요구를 구현 완료한 것은 아니다.

GET /stores/{store_id}/sessions는 공개 확정 회차를 조회하는 안이다. 취소·전체 휴무 회차는 첫 공개 목록에서
제외하고 조기 종료된 회차는 유효 종료 시각으로 반환하는 후보로 둔다. 종료된 회차의 조회 기간·공개 유지 정책은
추가 확인한다. 취소 목록을 정상 예정으로 표시하지 않는다.
시각은 timezone 포함 ISO 8601, 응답은 UTC, 앱은 Asia/Seoul로 변환하는 안이다.

- from/to는 함께 지정하고 [from,to)와 겹치는 start_at < to AND end_at > from 회차를 조회한다.
- 둘 다 생략하면 요청 시점의 Asia/Seoul 오늘 00:00부터 7일, 최대 범위 31일이라는 Backend 후보에 Frontend가 동의했다.
  한쪽만 입력·timezone 누락·from >= to·기간 상한 초과는 입력 오류다.
- 정렬은 start_at ASC, id ASC, limit 기본 20·상한 100과 cursor를 제안한다.
  자정을 넘는 전날 시작 회차도 조회 기간과 겹치면 포함한다.
- 상세 next_session은 이 기간의 첫 페이지에서 앱이 추정하지 않고 서버가 별도로 선택한다.
  빈 기간 응답을 '매장에 등록된 일정이 전혀 없음'으로 단정하지 않는 화면 전환을 검토한다.

### 8.7 공개 범위·오류·썸네일 후보 (D4·D5)

부모 매장의 공개 여부를 먼저 검사하고 없거나 비공개이면 동일한 404로 제안한다.
공개 매장에 조회할 메뉴·일정이 없으면 200과 빈 배열이다. 가격 null 메뉴와 품절 메뉴는 공개하되,
판매 중지·비공개·삭제 메뉴는 응답과 메뉴명 검색 근거에서 제외하는 Backend 안이다.
품절·가격 미입력 공개와 DB 제약은 D1/D4에서 함께 확인한다.

| 상황 | HTTP·code 후보 | Frontend 표시 |
|---|---|---|
| 정상 빈 목록 | 200, items=[] | 검색 결과/선택 기간/등록 데이터 없음의 맥락별 안내. |
| 입력 형식·범위·필터 오류 | 400, INVALID_QUERY | 검색·필터 조건 확인. 형식이 잘못된 store_id도 이 후보에 포함. |
| cursor 만료·손상·조건 불일치 | 400, INVALID_CURSOR | cursor를 초기화하고 첫 페이지 재조회. |
| 유효한 ID의 매장 없음·비공개 | 404, STORE_NOT_FOUND | 동일한 대상 없음 화면. 비공개 여부를 구별해 노출하지 않음. |
| DB 등 일시 장애 | 503, SERVICE_UNAVAILABLE | 일시적 장애 안내·재시도. |
| 예상하지 못한 내부 오류 | 500, INTERNAL_ERROR | 서버 오류 안내·재시도. |
| 네트워크/클라이언트 timeout | HTTP 응답 자체가 없을 수 있음 | 기존 앱 통신 오류로 처리. 서버 code를 만들어 채우지 않음. |

조회 입력 오류 400 우선안에 Frontend 선호와 Backend 제안이 일치했다. error.code/message/fields 구조도
Frontend가 동의했으며 알 수 없는 code는 앱의 안전한 기본 안내로 처리한다는 계획이다.
실제 공통 명세와 FastAPI 기본 422의 변환 구현은 아직 없고, 현재 전역 예외 처리나 /health를 바꾸지 않는다.
오류 envelope 후보는 다음과 같고 fields는 알려진 입력 필드 이름의 배열(필드 특정 불가 시 [])이다.
서버가 정한 code·안전한 message만 사용하고 사용자 입력·SQL·키·토큰·외부 오류 원문을 포함하지 않는다.

```json
{
  "error": {
    "code": "INVALID_QUERY",
    "message": "조회 조건을 확인해 주세요.",
    "fields": ["latitude", "longitude"]
  }
}
```

404만 대상 없음으로 매핑하고 네트워크·500·503을 빈 배열/null로 숨기지 않는다. 재시도 UI 요구는 기록하되
자동 횟수·간격은 아직 정하지 않는다. 보호 API의 401/403·JWKS 장애는 별도 인증 계약으로 남긴다.

썸네일은 Frontend 제안을 받아 **점주 등록 매장 대표 이미지의 공개 가능한 승인 파생본**을 우선 출처로
사용하는 방향에 [이미지 담당자](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7270089578)와
[인프라 담당자](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7270087874)의 방향 동의를 확인했다.
AI 광고는 별도 광고 자산이며 자동으로 대표 이미지로 채우지 않는다. PR #8에서 열어 둔 출처 선택은
이 방향으로 좁혀졌고 공개 결정·실제 업로드는 9.3의 후속 동의로 구체화됐다.
URL 발급·정리 실행 분담과 전달/철회 조건은 10절에서 최종 확인한다.
생성·검증·저장 성공과 공개 허용을 확인한 뒤 참조를 전환하고, 새 이미지 처리 실패 시 이전 공개 가능
승인본을 유지하는 후보로 둔다. 단, 이전 이미지가 공개 철회/삭제된 경우에는 재사용하지 않고 null을 반환한다.
파일 규격·URL 전달/만료·CDN 캐시와 철회 절차의 세부 조건은 Image·Infrastructure와 검토한다.
이미지 담당자는 현재 서비스가 내부 산출물까지만 반환한다고 보고했다. API 참조 제거와 기존 URL의 접근 차단,
CDN purge·앱 캐시 갱신은 별도이며 관련 책임 후보·허용 지연·검증 항목은 9.3에서 협의한다.

### 8.8 최소 논리 ERD·데이터 준비 후보 (D6)

아래는 읽기 모델 논의를 위한 후보이며 SQL·Migration·새 공통 Schema를 생성하지 않는다.

| 논리 엔터티 | 최소 속성·관계 후보 | 제약·검토 항목 |
|---|---|---|
| categories | code, name | code는 불변 식별자, stores.category_code 참조. 카탈로그 관리·폐기 정책 미정. |
| regions | code, name, parent_code | 자기 참조 계층 후보. 실제 지역 단계·허용 범위·코드 원천 미정. |
| stores | id, name, description, category_code, base_region_code, 공개 상태, 대표 자산 참조, created_at | category FK 필수, 기본 활동 지역 FK nullable 후보. 대표 자산의 승인·공개 참조 계약은 별도 검토. |
| menus | id, store_id, name, price, 판매/공개·품절 상태, display_order | store FK, price는 null 또는 0 이상 정수. 판매 중지·비공개·삭제 필터를 명시. 가격 상한·이름 길이는 미정. |
| operating_sessions | id, store_id, 확정/취소 구분, start_at, end_at, region_code, place_name, 좌표 | store/region FK, 종료 > 시작, 좌표 쌍·범위. 동시 유효 회차 금지 후보. |
| session_overrides | session_id, 종류, 조기 종료 시각 또는 전체 휴무 표시 | 회차 FK, 현재 판단에서 일정보다 우선. 기간·회수/이력·부분 휴무 확대는 별도 합의. |
| store_memberships 등 비공개 관계 | 검증된 Auth 사용자·매장 권한 | 공개 DTO에 사용자 ID·관계·사업자정보를 투영하지 않음. |

매장당 한 차량·동시 한 회차를 초기 단순 모델 후보로 제안한다. 실제 다중 차량 필요 여부와
사업자·매장 관계는 별개로 확인하며 단순 모델을 확정 계약으로 사용하지 않는다.
1차 메뉴명 검색과 서버 영업·위치 판단에는 메뉴·일정 데이터가 이미 필요하다.
**메뉴/일정 API의 화면 연동이 2차라는 이유로 그 데이터 모델 검토를 2차로 미루지 않는다.**

목록 최신순은 공개 조건+created_at/id, 메뉴 정렬은 store_id/display_order/id,
다음 회차는 store_id/상태/start_at/id의 인덱스를 검토한다. 메뉴명 검색은 공개 메뉴의 EXISTS 조건 등으로
매장 중복을 막는 안이다. 부분 일치 검색의 실제 인덱스·확장 도입은 데이터 규모와 조회 계획 검증 후 결정한다.
이 문서에서 pg_trgm·ORM·공간 확장을 도입하거나 성능 통과를 주장하지 않는다.
목록 위치·영업·검색 조건은 같은 선택 규칙을 사용하고 카드별 메뉴/일정 N+1 호출을 피하는 조회안을 검토한다.

삭제·보관은 초기 공개 조회에서 삭제/비공개 데이터를 제외하는 후보까지만 정리한다. 실제 물리 삭제·이력·
백업·FK 삭제 전파·권한 회수 후 공개 처리와 인덱스 확정은 관련 ERD·보안 리뷰가 필요하다.
최소 권한 공개 DB 역할·컬럼 투영·RLS를 함께 검증하고 RLS만으로 비공개 컬럼이 보호된다고 가정하지 않는다.

### 8.9 담당자 동의 범위와 남은 검증·전환 책임

| 번호 | PR #20까지 확인한 동의·조건 | 남은 결정·검증 | 관련 리뷰·전환 책임 |
|---|---|---|---|
| D1 | Frontend 동의: 목록/상세 envelope, category/display_location, snake_case adapter, 가격 0/null·품절 공개·판매 중지/비공개/삭제 제외 | 필드별 상한·제약·실제 DTO와 adapter 전환. 평점/리뷰는 원천 확보 전 계속 제외 | Frontend adapter/화면·Backend DTO |
| D2 | C4 지역 계층 변경 Backend 수용, Frontend C6 조회 의미/상한 수용, Infra 키 공급·회전 무효화 수용 | 상세안의 카탈로그/DTO·cursor 검증/실제 전환과 규모 측정. 기존 동의를 다시 질문하지 않음 | Frontend·Backend·Infrastructure/보안 |
| D3 | Frontend 동의: 경계·7/31일·휴무/조기 종료 우선·중복 판단 불가·빈 기간 구분 | 상세 override 모델·동시 회차 제약·시간 및 상태 회귀 검증 | Frontend 화면·Backend 일정/상태 모델 |
| D4 | 후속 동의: Backend 공개 결정·업로드, Image 검증/로컬 정리, Infra 저장 권한·차단/CDN, Frontend 캐시 검토. Backend는 URL 발급·Infra 삭제 실행 분담안을 수용하는 입장 | 9.3 R1~R6의 세부 조건과 10절 C1~C3 최종 확인. 합의 방향과 실제 구현/운영 승인을 구분 | Image·Frontend·Backend·Infrastructure/보안 |
| D5 | Frontend 동의: 400 선호, 오류 envelope·code/fields, INVALID_CURSOR 재조회·알 수 없는 code 기본 안내 | code별 세부 제약·공통 명세·오류 변환/화면 매핑 구현. 기존 전역 422 동작은 이번에 변경하지 않음 | Frontend 오류 매핑·Backend 변환 |
| D6 | Frontend가 차량 1대/동시 한 회차 수용. Infra가 공개 조회 DB 역할·검증/자격 공급을 조건부 수용 | Backend 상세안 4~5절 ERD/FK/겹침/Index·컬럼/역할/RLS 리뷰 및 실제 DB 검증. SQL 미생성 | Backend·데이터 소비자·보안 리뷰 |

Frontend는 타입·데이터 소스 인자/페이지·대체 표시·늦은 응답 폐기를, Backend는 공개 데이터·단일 위치/영업
계산·검색 중복 방지·오류 변환을 맡는 전환 후보로 기록한다. 합의 후 가상 데이터로 다음을 검증한다.

- 가격 0/null, 대표 이미지/거리/지역 없음, 실제 원천 없는 평점·리뷰·찜 상태의 비포함.
- 현재 A·다음 B·기본 C 지역의 우선순위, 현재 좌표 미정, 위치 없는 거리순 항목과 수동 지역 검색.
- 시작/종료 순간·자정 넘는 회차·전체 휴무·조기 종료·취소·중복 회차·빈 기간과 등록 일정 없음의 구분.
- 검색 중복, 필터 AND, 페이지 경계·cursor 변조/만료/조건 변경·공개 철회·위치 변경과 늦은 응답.
- 매장/메뉴/회차 비공개와 삭제 제외, 개인정보·사업자정보 비노출, DB 장애와 정상 빈 결과의 분리.

위 업무 API·Mock·공통 계약은 아직 구현하지 않았으므로 실행 테스트 통과로 기록하지 않는다.
현재 수정 범위는 이 협의안과 Backend 상세안 두 문서다. 담당자 답변의 근거·동의 범위·새 후보를 유지하며, 공통 API·ERD·shared 또는
공용 파일 변경이 필요한 시점에는 사용자에게 보고하고 중단한다. 별도 협의·승인 없이 Router·Pydantic 모델·SQL을
생성하거나 Frontend·이미지·인프라 소스를 수정하지 않는다.

## 9. PR #20 답변·최신 소스·실행 근거 및 책임 협의

### 9.1 담당자 답변과 최신 Frontend 대조

| 담당·근거 | 확인한 범위 | 남은 조건 |
|---|---|---|
| [Frontend](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7269971388), 2026-11-30 05:45:14 UTC | D1·D3·D5 동의, D2 조건부 동의. GET /store-filter-options 선호, live page MVP·중복 제거/초기화 수용. Android Expo Go 임시 HTTPS 성공 보고 | 업무 DTO 전환·OAuth·권한 연동·D2 세부 계약 및 아래 실행 증빙 |
| [Image](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7270089578), 05:52:38 UTC | 승인 매장 대표 이미지 파생본, 검증·저장·공개 확인 후 전환, 실패 시 공개 가능한 이전본 유지, 철회/삭제본 금지 | 공개 승인·URL 전환 주체·버전 URL·저장/CDN 철회. 현재 서비스는 내부 산출물만 반환한다는 담당자 보고 |
| [Infrastructure](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7270087874), 05:52:32 UTC | D2 초기 cursor 수치 조건부 수용, 별도 키·환경 분리 요구. D4 참조 제거와 원본/CDN/앱 캐시 처리를 구분 | 업로드·URL 발급·고아 정리·공개 승인 실행 주체, 지연·복구 정책, HTTPS 증빙 대조 |
| [Frontend 후속](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7270706440), 06:29:39 UTC | R1·R5 동의, R6 조건부 동의. 현재 A 선택 중 B 검색 제외 확인. null 기본 이미지·버전 변경 조회·철회 캐시 검토, Mac curl/Android ngrok 성공 추가 보고 | 실제 캐시 라이브러리·오프라인/재조회 정책·반영 시간 측정, 실행 기기/버전/SHA 대조 |
| [Image 후속](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7270736450), 06:31:25 UTC | R1~R4 방향 동의, Backend 업로드 우선안 수용. 내부 인증 artifact 바이트 회수·SHA-256 검증 보고, 개정별 URL·참조 판정/삭제 분리 제안 | 실제 R2 연동·부분 실패 복구 미연동, 비정상 종료 임시 파일 주기 정리 미구현이라는 보고. 발급/삭제 세부 조건·기간 미정 |
| [Infrastructure 후속](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7271068252), 06:50:26 UTC | R1·R2·R5 동의, R3 Backend 발급/R4 Infra 정리 작업 제안, R6 조건부 동의. 기존 GCP 배포 기록 공유 | 전달 방식/TTL·삭제 중 재참조 충돌·기간/재시도·단계별 지연, ngrok 연결 대상/실행 SHA/서버 기록 대조 |
| [Image C1~C3](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7272564645), 08:10:06 UTC | 분담·Backend 중계·정리 방향 수용. 잔여 임시 파일은 활성 작업 없음/유예 경과/확정 산출물 제외, 상태 불명이면 보류 제안 | 썸네일 규격/상한·실제 중계/철회·중단/재시작 검증과 보관 수치 |
| [Frontend C2~C6](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7272909091), 08:26:21 UTC | HTTPS/버전 URL·성능 조건으로 중계 수용, 지역 부모 포함/구 정확 일치 제안, 단일 차량/회차·조회/cursor 의미 수용 | 새 상세 DTO/상한 매핑·실기기 캐시/오프라인/부하·B 기기/앱 증빙 |
| [Infra C1~C6·B](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7273794552), 09:08:29 UTC | Backend 중계/초기 CDN 우회·확정 객체 삭제·키 공급/회전 무효화 수용, DB 역할 조건부 수용. ngrok 대상/컨테이너/서버 로그 대조 보고 | 실제 DB 역할/행·컬럼·상속/우회 검증, 중계/삭제 실측·Android 요청의 화면 연결 |

위 시각은 **댓글 작성 시각**이며 테스트 실행 시각이 아니다. 지역 질문에는
[Backend 답변](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7270313215)을 남겼다.
현재 A·다음 B·기본 C라면 현재 A가 선택된 동안 B 지역 검색에서 제외한다. A 종료 후 다음 B가 선택되면 B 기준을
적용한다. 선택된 위치의 좌표가 없다고 다음 위치 좌표로 거리를 채우지 않는다. GPS 없이도 수동 지역 검색을 허용한다.
Frontend가 후속 댓글에서 이 지역 검색 정책을 확인했다. 지역 계층·카탈로그 세부 조건까지 확정된 것은 아니다.

소스 비교 기준은 보고된 `f3170fd516df16d197ca2dd98a0df65bfca96807` / [PR #19](https://github.com/mackievboy/quokka-ai-project/pull/19)다.
확인 시 head `d523f1565edcc6c8c1002f15ba729e3ef9694af1`까지 추가 변경은
`frontend/src/pages/owner/OwnerDashboardScreen.tsx` 한 파일의 헤더 배치다. API·health·의존성 파일은 두 커밋 사이에 차이가 없다.

| 고정 소스 | 실제 상태와 계약 전환 시 주의점 |
|---|---|
| [models.ts](https://github.com/mackievboy/quokka-ai-project/blob/f3170fd516df16d197ca2dd98a0df65bfca96807/frontend/src/api/models.ts), [dataSources.ts](https://github.com/mackievboy/quokka-ai-project/blob/f3170fd516df16d197ca2dd98a0df65bfca96807/frontend/src/api/dataSources.ts) | open은 boolean, price는 number, category/distance는 문자열이며 rating/reviewCount 필드도 남아 있다. list는 인자 없는 전체 배열 조회다. null·페이지·업무 DTO 전환은 아직 필요하다. |
| [healthAdapter.ts](https://github.com/mackievboy/quokka-ai-project/blob/f3170fd516df16d197ca2dd98a0df65bfca96807/frontend/src/api/adapters/healthAdapter.ts), [health.ts](https://github.com/mackievboy/quokka-ai-project/blob/f3170fd516df16d197ca2dd98a0df65bfca96807/frontend/src/api/health.ts) | health DTO의 status 문자열 검증 및 status=ok 검사 경계가 있다. 매장·메뉴·일정의 런타임 DTO는 아직 없다. |
| [errors.ts](https://github.com/mackievboy/quokka-ai-project/blob/f3170fd516df16d197ca2dd98a0df65bfca96807/frontend/src/api/errors.ts), [client.ts](https://github.com/mackievboy/quokka-ai-project/blob/f3170fd516df16d197ca2dd98a0df65bfca96807/frontend/src/api/client.ts) | error.code/fields 추출과 통신 오류 구분은 존재한다. 업무 오류별 UI 완료는 별도다. 주소 설정은 HTTP/HTTPS를 허용하므로 HTTPS 전용 Bearer 검증 완료로 볼 수 없다. |
| [ownerApplication/model.ts](https://github.com/mackievboy/quokka-ai-project/blob/f3170fd516df16d197ca2dd98a0df65bfca96807/frontend/src/features/ownerApplication/model.ts) | 자동 승인과 실패·확인 불가·검토/보완·거절/재신청 상태는 Mock 흐름이다. 실제 국세청 검증·매장 권한 부여·Backend 업무 API 완료가 아니다. Mock 상태 enum을 서버 계약으로 고정하지 않는다. |

위 표는 Git 소스 읽기 대조 결과다. Frontend 설치·빌드·앱 실행·실제 OAuth·업무 API 호출은 이번 갱신에서 수행하지 않았다.

### 9.2 Android HTTPS 검증 기록 — 성공 보고 있음, 실행 근거 대조 대기

6절 B는 **앱 성공 보고 및 Infra의 ngrok 경로/서버 HTTP 로그 대조 보고 확보, 앱·빌드 증빙 대조 미완료**다.
[Frontend 후속](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7270706440)과
[Infrastructure 후속](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7271068252)을 근거로 아래 요청을 분리한다.
추가 서버 근거는 [Infra C단계/B 답변](https://github.com/mackievboy/quokka-ai-project/pull/20#issuecomment-7273794552)을 반영했다.
작성자가 외부 주소·기기·서버에 새로 접속한 것은 아니며 실제 로그는 담당자 대조 보고, 직접 화면/응답 자료와의 연결은 미완료다.

| 기록 | 시각·경로·환경 | 확보한 담당자 보고 | 연결하면 안 되는 근거 |
|---|---|---|---|
| B0 기존 GCP 배포 | GCP GPU VM, Compose quokka-backend-dev, 테스트 Supabase. 후속 보고: 컨테이너 631373efa68a, 시작 2026-11-30 13:52:21 KST, 이미지 ID sha256:f5e08b809e84… | 기존 내부 health 200/status=ok, 후속으로 ngrok→NGINX→backend:8000 연결 및 실행 경로 대조. **배포 기록상** 소스 19d9bdf | 이미지 Git SHA 라벨은 비어 있음. 경로/배포 기록과 불변 빌드 SHA의 직접 증명을 구분 |
| B1 최초 Cloudflare 앱 | 정확한 실행 시각·당시 주소는 미확인 | Android Expo Go 성공 화면 보고. Infra 기록상 앱 소스는 18a63fd에 로컬 수정 포함 | 깨끗한 18a63fd 빌드나 f3170fd/d523f15 실행으로 단정하지 않음. ngrok 요청과도 별개 |
| B2 Mac curl | 2026-11-30 **15:24:34 KST**(06:24:34 UTC), 아래 ngrok 주소 | Infra가 curl/8.16.0 요청의 NGINX·Backend 로그 양쪽 HTTP 200을 대조, Frontend의 15:24경 보고와 일치. JSON status=ok는 Frontend 보고 근거 | Mac의 HTTP/JSON 근거를 Android 요청에 대입하지 않음 |
| B3 Android 앱 | 화면 성공은 15:27 KST경. Infra의 okhttp/4.12.0 로그: **15:25:32, 15:26:20, 15:26:21 KST** | NGINX·Backend 양쪽 3건 HTTP 200 대조 보고. Android 앱으로 추정되지만 어느 요청이 성공 화면에 대응하는지는 미확인 | UA만으로 기기/사용자를 식별하지 않음. 앱 소스/Expo Go/OS·직접 JSON/화면 연결은 별도 대조 |

B2/B3에 보고된 공개 개발 주소는 `https://unpledged-preschool-twenty.ngrok-free.dev`다.
현재 접근 가능 여부는 직접 재검증하지 않았다. 연결 대상은 Infra의 경로/컨테이너 대조 보고를 반영한다.
Infra의 [ngrok 구성 기록](https://github.com/mackievboy/quokka-ai-project/blob/6c60cbbc1bb2a16ec8e7de017532db743828bf58/infrastructure/ngrok/README.md)은
계정에 배정된 개발 주소를 재사용하는 구성이고 팀 도메인의 관리형 Cloudflare origin과는 구분한다.

| 확인 항목 | 확보한 근거·현재 판정 | 추가 대조 담당·필요 자료 |
|---|---|---|
| 실행 환경·성공 표시 | B1·B3 앱 성공과 B2 curl 성공의 보고를 확보. 확인한 댓글에 직접 화면/네트워크 원본은 첨부되지 않음 | Frontend: 각 요청의 화면/실행 기록, Infra: 서버 측 요청 근거 |
| 기기·OS | 모델명·Android 버전은 확인 자료 없음 | Frontend: 실제 기기 모델·OS 버전 |
| 앱·Expo Go 버전 | 소스 선언은 앱 0.1.0/Expo ~58.1.0. B1은 18a63fd+로컬 수정이라는 Infra 기록. B3 실제 앱 소스 SHA·설치된 Expo Go 버전은 미확인. Frontend가 제시한 PR #19 head는 d523f15 | Frontend: B1/B3별 실제 앱 버전·소스 SHA/로컬 변경·Expo Go 버전. 비교 기준/선언값과 실행값을 구분 |
| Backend 실행 커밋 | ngrok upstream·컨테이너 대조와 배포 기록상 19d9bdf 보고 확보. 이미지 Git SHA 라벨 없음 | 다음 검증은 빌드/배포 SHA와 요청을 연결해 기록. 이번 자료만으로 불변 이미지의 Git SHA 직접 증명으로 표시하지 않음 |
| 테스트 시각·주소 | B2는 서버 로그의 초 단위 시각, B3는 okhttp 3건과 앱 근사 시각이 별도 | Frontend·Infra: 정확한 앱 요청/화면 대응 확인, B1 시각은 미확인 유지 |
| HTTP 상태 | B0/B2 및 Android 추정 okhttp 3건 HTTP 200 보고 확보 | 성공 화면의 요청과 okhttp 로그 대조. UA/시간 근접만으로 대응을 확정하지 않음 |
| JSON 응답 | B0/B2의 status=ok 보고 있음. B3 코드 경로는 JSON/status 검사지만 직접 응답 자료는 미첨부 | Frontend·Infra: 각 요청의 실제 응답/화면/서버 근거 대조. 토큰·개인정보 제외 |
| 보호 API·고정 HTTPS | 임시 health 성공과 별도. HTTPS 전용 Bearer·다른 origin/HTTP 미전송·OAuth·고정 개발 주소 검증은 미완료 | Frontend·Infrastructure·Backend: 보호 API 연결 전에 구현/검증 |

현재 기록은 '담당자별 앱 보고 + Infra의 경로/서버 로그 대조 보고 + 기존 고정 소스 대조'다.
기기·앱/빌드 SHA·요청별 시각/상태/JSON과 화면의 연결 근거가 확보되면 B 완료 판단을 갱신한다.
완료된 서버 로그 대조는 반영하고 미완료인 Android 화면/빌드 대조와 분리한다.
당시 근거가 보존되지 않았다면 미확인으로 남기고, 정보를 함께 기록하는 별도 재검증으로 보완한다. 새 검증으로 과거 요청의 SHA를 소급 확정하지 않는다.
PR #19 본문의 점주 화면 터치 검증 미완료 기록은 이 제한적인 health 네트워크 성공 보고와 별개다.

### 9.3 이미지 공개·저장·캐시 책임 — 후속 동의와 최종 확인 (R1~R6)

9.1의 후속 댓글에 따라 기존 후보를 갱신했다. **명시된 방향 동의와 새 분담 제안의 수용 입장**을 구분한다.
Backend가 수용한 R3 발급 실행/R4 Infra 정리 작업 분담은 Image·Infra가 C1에서 수용했다.
중계/초기 CDN 우회와 정리 조건을 반영한 구체적인 Backend 설계는 [상세안 5~7절](public-read-backend-design.md)에 작성했다.
이는 관련 담당자 전체의 세부 계약 확정·실제 구현·외부 자원 설정 승인이 아니다.

| 번호·대상 | 받은 답변·Backend 입장 | 남은 선택·검증 |
|---|---|---|
| R1 공개 승인 | Frontend·Image·Infra 동의: Image는 규격/품질/무결성 결과, Backend는 점주 권한·매장 소속·공개 선택·자산 공개 허용을 확인해 공개/철회 결정. Infra는 이를 전달 경로에 반영 | C1 분담 수용 확인. 별도 관리자 승인 필요 여부는 후속 정책, 현재 모든 이미지에 필수로 추가하지 않음 |
| R2 실제 업로드 | Image·Infra가 Backend 업로드안에 동의. Image가 보고한 개발용 인증 GET /internal/image-jobs/{job_id}/artifact에서 바이트 회수·SHA-256 재검증. Backend는 유형/크기/해시/소속 확인 후 개정별 R2 저장, Infra는 저장소 정책·최소 권한/secret 공급 | 신뢰한 내부 경로/인증만 사용, 임의 외부 URL 회수 금지. 작업·객체 버전·해시로 응답 유실/DB 전환 실패 대조. 실제 업로드/복구는 미연동이라는 보고 |
| R3 URL 발급·전환 | Image·Infra는 버전별 URL과 Backend 중계를 수용, Frontend는 HTTPS/버전 URL·성능 조건부 수용. Infra 초기 CDN 우회 제안을 Backend가 수용 | 상세안 6절의 매 요청 공개 자격·버전 경로·no-store·오류/철회 동작과 새 썸네일 수치 검토. CDN/TTL 확장은 실측 후 |
| R4 고아 객체 정리 | Image 로컬 임시 파일, Backend 판정/참조 차단, Infra 최소 권한 R2 삭제 분담을 C1/C3에서 수용 | 상세안 7절의 delete_pending·불변 대상/ticket·결과 멱등성·Image 활성/불명 작업 보류 검증. 보관/유예/재시도 수치는 실측 후 |
| R5 철회와 캐시 | Frontend·Infra 동의: Backend 상태·참조 제거/대체/null, Infra 기존 URL 접근 차단·CDN purge, Frontend null 대체/새 버전 조회·기기 캐시 검토. API 응답 캐시도 포함 | 실제 재진입/새로고침/포그라운드/오프라인 정책과 캐시 라이브러리 검증. 버전 URL만으로 철회 완료로 보지 않음. C2/C3 |
| R6 허용 지연·실패 복구 | Frontend·Infra 조건부 동의: Backend가 철회와 단계 상태 추적, Infra가 차단/CDN 결과·실패 보고, Frontend가 재조회·화면 반영 검증. 실패 단계가 남으면 전체 미완료 유지 | 가상 자산의 정상/실패/중복/지연 측정 후 단계별 허용 시간·재시도 한도 결정. 미측정 수치는 약속하지 않음. C3 |

Image가 보고한 011-E의 처리 성공·publication_review도 `publish_approved=false`를 반환한다. 이를 Backend의 공개 승인으로
해석하지 않는다. 해당 로컬 011-C/011-E 구현과 실제 R2 연결을 이번 문서 작업에서 직접 검증한 것은 아니다.
업로드·DB 전환 실패 시 아직 공개 자격이 남은 이전본만 유지하고, 철회/삭제본에 유효한 대안이 없으면 null이다.

R5에서 URL 참조를 빼는 것과 이미 발급된 URL의 새 요청을 막는 것은 다르다. CDN purge가 브라우저에 이미 저장된
캐시까지 지우지는 않는다는 [Cloudflare 공식 설명](https://developers.cloudflare.com/cache/how-to/edge-browser-cache-ttl/)을
참고한다. 이것만으로 React Native/Expo 이미지 캐시 동작을 확정할 수는 없으므로 Frontend가 실제 라이브러리·TTL·
포그라운드 복귀/재조회·오프라인 캐시 정책을 별도 확인한다. 이미 내려받거나 표시 중인 사본을 즉시 원격 삭제한다고 약속하지 않는다.
저장소 차단 뒤 CDN에 남은 사본, 앱에 남은 사본의 처리와 허용 지연을 따로 검증한다.

합의 후에는 가상 자산으로 다음을 검증한다. 현재는 계약 검증 시나리오이며 수행 완료가 아니다.

- 교체 실패 시 아직 승인/공개된 이전본 유지, 이전본 철회 후 실패하면 대안 없는 응답은 null.
- 철회 후 API에서 비공개 URL/원본 키 미노출, 기존 URL의 새 접근 차단과 CDN·앱 캐시 지연을 각각 기록.
- 늦게 도착한 이전 작업이 철회/새 버전 참조를 되돌리지 않으며, 중복 업로드/정리 재시도에도 참조 중 객체 보존.
- 오프라인·앱 복귀·캐시 재사용 조건과 단계별 실패를 재현하고 R6의 합의 수치와 대조.

이번 갱신은 문서·PR 답변에 한정한다. 실제 R2 업로드·삭제·CDN purge·환경 설정·배포·기기 검증은 수행하지 않았다.

## 10. C1~C6 답변 반영과 Backend 상세안

이미 받은 C1~C6의 동의를 다시 요청하지 않는다. 아래는 받은 답변에 대한 **Backend 반영 결과와 세부 리뷰 항목**이다.
Backend는 이 문서 작성자인 우리 담당이며 외부 답변 대기 대상이 아니다.
DTO·수치안·ERD/보안 검증·이미지 전달/정리 순서를 [Backend 상세안](public-read-backend-design.md)에 작성했다.
마지막 열은 새 세부안/실측에 필요한 검토 담당이며 기존 합의에 다시 답하도록 요청하는 목록이 아니다.
공통 계약에 영향을 주는 선택안·수치는 관련 담당자 협의 전 확정하지 않는다.
세부 운영 수치의 실측·최소 ERD/보안 검토까지 남아 있으므로 이 확인 요청이 전체 서비스의 마지막 협의라는 뜻은 아니다.

### 10.1 이미지 운영 선택지 (C1~C3)

| 번호 | Backend 입장·우리가 수행할 일 | 타팀에 확인할 내용 | 외부 답변 담당 |
|---|---|---|---|
| C1 분담 마무리 | Image·Infra가 현재 분담 수용. 상세안 5~7절에 공개/자산 조회·시스템 역할, Backend 판정/Infra 삭제 경계 작성 | 분담 재질문 없음. 실제 구현 시 인증/최소 권한·계약의 세부 검증 | Infra·Image |
| C2 전달·철회·TTL | Image·Infra가 A안 수용, Frontend는 HTTPS/버전 URL/성능 조건부 수용. Backend는 비공개 R2·HTTPS 중계·초기 CDN 우회, 매 요청 자격 검사·no-store·버전 URL·404/503 동작을 상세안 6절에 작성 | 새 중계 경로/썸네일·timeout 수치와 Image 품질, Frontend 로딩·캐시, Infra 차단/부하 검토. TTL/CDN 확장은 실측 후 별도 | Infra·Frontend·Image |
| C3 정리·복구·지연 | 받은 조건을 상세안 7절에 반영: 조건부 delete_pending·참조 금지·불변 ticket/세대 대조·멱등 결과/복구, Image 활성/불명 작업 보류·확정 파일 제외 | 보관/유예·재시도/지연 수치의 실측 및 보안 검토. 값 미정이면 자동 물리 삭제를 활성화하지 않음 | Infra·Image·Frontend |

C3은 삭제와 재참조 사이의 경쟁을 막을 후보이며 SQL·작업 상태 enum·정리 Job 계약을 새로 고정하지 않는다.
기존 승인본에 참조가 남아 있으면 교체 실패 정리에서 삭제하지 않는다. 철회 상태를 해제하거나 새 자산을
참조하는 경우에도 이미 삭제 중인 버전을 재사용하지 않는 조건을 함께 검증한다.
보관/유예 기간은 임의 값으로 채우지 않으며, 물리 삭제가 필요한 시점과 공개 접근 차단 시점을 구분한다.

### 10.2 공개 조회·데이터 선택지 (C4~C6)

| 번호 | Backend 입장·우리가 수행할 일 | 타팀에 확인할 내용 | 외부 답변 담당 |
|---|---|---|---|
| C4 카탈로그·입력/응답 | Frontend의 시·도 하위 포함/시·군·구 정확 일치 변경을 Backend가 수용. 상세안 2~3절에 parent_code/level·catalog_version·요청/DTO/초기 수치·가상 응답과 경계 사례 작성 | 새 제약/선택지의 실제 화면 매핑 리뷰. 전체 지역 원천/매핑·Seed 검증은 Backend 후속 작업 | Frontend |
| C5 최소 ERD·공개 권한 | Frontend가 단일 차량/동시 회차 수용, Infra가 DB 역할 조건부 수용. Backend가 상세안 4~5절에 PK/FK/null/중복/인덱스·역할/행/컬럼/RLS 조건과 검증 행렬 작성 | Infra/보안과 실제 제한 역할·상속/BYPASSRLS·Data API 노출·확장/제약 적용 가능성 검증. SQL/설정 미적용 | Frontend·Infra/보안 |
| C6 조회·cursor 세부 | Frontend/Infra 수용을 반영해 상세안 2.4절에 HMAC 조건 결합·만료/정렬/기간·키 회전 무효화·로그 제외 작성 | 실제 키 공급/인스턴스·과도한 크기/시간·페이지/회전 검증. 초기 2048자/10분은 조정 가능 | Frontend·Infra |

현재/다음/기본 위치의 단일 선택·현재 A 선택 중 B 제외, live page MVP, 일정 경계/7·31일,
가격 0/null·품절, 목록/상세 envelope·오류 구조에 대한 기존 동의는 유지한다.
평점·리뷰 원천 확보, 찜 API, 실제 OAuth·점주 권한 자동 부여·관리자 정책은 이 통합 확인으로 확장하지 않는다.

### 10.3 B단계 기록 보완과 답변·완료 기준

B 보완은 새 제품 정책 선택과 분리한 증빙 작업이다. Frontend는 기기 모델/OS·설치 Expo Go·실행 앱 버전/
소스 SHA·로컬 변경과 화면/응답 근거를, Infra는 ngrok upstream·실행 Backend SHA/환경·보존된 요청 기록을 대조한다.
Backend는 받은 실행 SHA의 코드·기대 health 응답과 요청 기록 대조, B단계 기록 통합/완료 판단을 맡는다.
Mac curl과 Android 앱의 시각/요청을 서로 연결하지 않으며, 보존하지 않은 항목은 미확인으로 남기고
별도 재검증 시각과 실행 정보를 기록한다. 고정 HTTPS origin·HTTPS 전용 Bearer·OAuth는 후속 검증이다.

외부 담당자는 표의 외부 확인 사항에만 `C번호 / 수용 또는 변경 요구 / 자기 담당의 제약·측정 근거`로 답변한다.
Backend 자체 설계·명세 작성과 수치안 준비는 우리가 수행할 작업이며 외부 회신 대기로 분류하지 않는다.
이미 받은 동의는 근거 링크와 함께 유지하고 새 답변의 적용 범위를 항목별로 기록한다. 응답 없음은 동의가 아니다.

- 이번 작업의 완료: 받은 답변 반영, 남은 선택지와 B 증빙 요청을 문서·PR에서 검토할 수 있게 제시.
- 공통 계약 확정: 필수 소비자·담당자 답변과 ERD/보안 검토, 미확정 항목·운영 전제의 처리 방침이 기록된 뒤 별도 판단.
- 구현 착수: 변경 범위 보고와 관련 계약 협의 후 진행. 공용 파일·다른 pipeline이 필요하면 사용자에게 보고하고 중단.
- 운영 완료: 단계별 성공·실패·지연을 실제 합의 환경에서 검증한 뒤 판단. 한 단계가 실패/미확인이면 전체 성공으로 표시하지 않음.
