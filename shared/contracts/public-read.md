# 공개 매장 조회 공통 계약 초안

> 상태: **Backend·Frontend·Infra·DB 공동 검토용 제안**
>
> 이 문서는 현재 코드의 후보 경계를 한곳에 연결하기 위한 초안이다. 승인된 공식 공통 계약, 운영 API 활성화, Migration 또는 RLS 구현을 의미하지 않는다.

## 1. 문서 목적과 소유 경계

- 생산자 후보: PostgreSQL 공개 조회 source, Backend HTTP API.
- 소비자 후보: Frontend 공개 조회 Adapter와 소비자용 목록·상세·메뉴 UI.
- 운영 참여자: DB/RLS 담당, Infra의 secret·gateway·배포·monitoring 담당.
- 목적: 서로 다른 구현이 `null`, 공개 자격, pagination, 오류와 timeout을 다르게 해석하지 않도록 검토 기준을 제공한다.
- 변경 영향: PR #35 수정본의 계약 초안을 통합하고, 승인된 Backend·Supabase 범위에 적용 전 DB 후보와 별도 점검기를 추가한다. HTTP 계약과 기본 runtime은 바꾸지 않는다.
- 최종 승인·필수 reviewer·버전 배포 절차는 아직 합의되지 않았다.

세부 정의:

- DB 논리·물리 초안: [`docs/ERD.md`](../../docs/ERD.md)
- HTTP endpoint·DTO·오류: [`docs/API_SPEC.md`](../../docs/API_SPEC.md)
- 공개 권한·RLS·GRANT·보안 검증: [`docs/SECURITY.md`](../../docs/SECURITY.md)

## 2. 상태 구분

### 2.1 현재 코드에서 확정적으로 확인되는 후보

다음은 `origin/main`의 구현 사실이다. 운영 계약 확정과는 구분한다.

- Backend에는 공개 DTO, 입력 검증, 영업 상태 계산, signed cursor, `PublicReadSource` Protocol과 주입형 Router factory가 있다.
- 기본 `app.main:app`은 `PublicReadRuntime`을 주입하지 않으므로 공개 Router를 등록하지 않는다.
- 원본 snapshot Protocol과 별도로 transaction/page source 후보가 있다. SQL 공급자는 제한 pool을 주입받고 raw cursor·키를 받지 않는다.
- Backend DTO는 내부 snapshot을 자동 직렬화하지 않고 공개 필드를 명시적으로 투영한다.
- Frontend에는 DTO runtime parser, Adapter, query builder, 오류 분류, cursor 첫-page 1회 복구 helper가 있다.
- Frontend의 기존 사용자 화면은 실제 공개 API data source로 전환되지 않았다.
- PR #34의 공개 조회 UI는 검토 대기 중인 개발 전용 fixture 미리보기이며 실제 network를 사용하지 않는다.
- PostgreSQL pool은 TLS 검증·read-only transaction·제한 timeout을 제공하지만 업무 SQL이나 공개 권한을 제공하지 않는다.
- Migration·RLS와 SQL source는 임시 로컬 DB 및 사용자 승인으로 적용한 지정 개발 Supabase에서 검증했다. 실제 category/region 원천 제공과 외부 API 활성화는 아직 없다.

### 2.2 이번 문서가 새로 제안하는 계약

- 매장·메뉴·영업 회차·카테고리·지역의 최소 물리 컬럼과 관계 후보.
- 공개 부모와 하위 행을 함께 제한하는 RLS/GRANT 원칙.
- Backend 전용 최소 권한 공개-read role과 명시적 column projection.
- SQL keyset pagination과 완전 회차 기반 영업 상태 계산을 함께 검토하는 source 경계.
- 계층별 timeout budget, cursor secret 수명주기, 로그 비노출과 보안 테스트 gate.

제안은 담당자 합의와 후속 PR 전까지 구현 요구사항으로 확정하지 않는다.

## 3. 공개 HTTP 후보 요약

| Method·path | 성공 envelope | 인증 | 현재 runtime |
|---|---|---|---|
| `GET /stores` | `{items: StoreSummary[], next_cursor}` | 없음 | 기본 앱에서 비활성 |
| `GET /stores/{store_id}` | `{item: StoreDetail}` | 없음 | 기본 앱에서 비활성 |
| `GET /stores/{store_id}/menus` | `{items: PublicMenu[], next_cursor}` | 없음 | 기본 앱에서 비활성 |

오류 후보는 `{error:{code,message,fields}}`이며 400, 404, 500, 503을 사용한다. Client network, timeout, invalid JSON/DTO는 별도 Frontend 오류 상태다.

## 4. DTO 의미 불변식

### 4.1 공통

- UUID는 canonical hyphenated 문자열이다.
- 날짜·시각은 timezone-aware이고 HTTP에서는 UTC `Z`로 직렬화한다.
- code는 1~64자이며 현재 Backend 후보 pattern은 `^[a-z0-9][a-z0-9_-]*$`다.
- 입력과 저장 문자열의 Unicode 정규화·검색 collation은 별도 합의가 필요하다. Backend DTO는 공개 이름·설명·장소명에 NFC·trim을 적용한다.
- `null`, `false`, `0`을 truthiness로 합치지 않는다.

### 4.2 매장 목록

```text
StoreSummary
  id: UUID
  name: string(1..100)
  category: { code, name }
  thumbnail_url: HTTPS URL | null
  is_open: boolean | null
  display_location: DisplayLocation | null
  distance_m: integer >= 0 | null
```

- `is_open=true`: 현재 공개 확정 회차의 유효 구간 안에 있음.
- `is_open=false`: 공개 영업 정보가 있지만 현재 영업 중은 아님.
- `is_open=null`: 공개 정보로 상태를 판단할 수 없음 또는 회차 충돌 등 invalid state.
- `distance_m=0`은 유효한 값이고 `null`은 계산 안 됨이다.
- `thumbnail_url`은 §15의 전환 조건을 만족하기 전까지 null을 유지한다. 활성화 후 URL에는 매장/자산 UUID만 포함하며 R2 key나 자격증명을 넣지 않는다.

### 4.3 위치와 회차

```text
DisplayLocation
  source: current_session | next_session | base_region
  region: { code, name } | null
  place_name: string(1..200) | null
  latitude: number | null
  longitude: number | null
```

- 위도와 경도는 함께 값이거나 함께 null이다.
- `base_region`은 좌표를 추론하지 않는다.
- 위치 선택 후보 우선순위는 현재 회차, 다음 회차, 기본 지역이다.
- 상세의 `current_session`, `next_session`은 공개 projection이며 내부 취소·삭제·판정 필드를 포함하지 않는다.

### 4.4 메뉴

```text
PublicMenu
  id: UUID
  store_id: UUID
  name: string(1..100)
  price: integer(0..100000000) | null
  currency: KRW
  is_sold_out: boolean
```

- `price=null`은 가격 정보 없음, `price=0`은 0원이다.
- `is_sold_out=false`를 누락하거나 null로 바꾸지 않는다.
- 응답의 모든 `store_id`는 path의 공개 매장 ID와 일치해야 한다.

## 5. 공개 권한 불변식 제안

- 매장: 공개 설정, 공개 자격, 미삭제를 모두 만족해야 한다.
- 메뉴: 메뉴 공개·판매·미삭제와 공개 부모 조건을 모두 만족해야 한다.
- 회차: 공개 상태 계산에 필요한 제한된 행과 공개 부모 조건을 모두 만족해야 한다. 외부 DTO에는 확정·공개·미삭제·전체 휴무 아님인 회차만 투영한다.
- category/region: 활성 catalog만 공개 필터와 표시 이름으로 사용한다.
- 비공개·자격 없음·삭제 매장 상세는 존재하지 않는 매장과 같은 404다.
- cursor는 권한 증표가 아니며 매 page마다 현재 공개 자격을 확인한다.
- RLS만으로 column protection이 완성되지 않는다. column GRANT 또는 승인된 공개 projection을 함께 사용한다.

## 6. Query와 cursor 후보

### 6.1 목록 query

```text
q: trim 후 Unicode code point 0..100
category: code 1..64 (optional)
region: code 1..64 (optional)
open_now: true | false (default false)
sort: newest | distance (default newest)
latitude/longitude: paired finite coordinates
limit: integer 1..100 (default 20)
cursor: opaque string 1..2048 (optional)
```

- `sort=distance`에는 좌표가 필수다.
- 현재 후보 검색은 매장명·공개 판매 메뉴명의 case-sensitive literal substring이다. 운영 검색 정책으로 확정되지 않았다.
- 지역 `sido`는 활성 `sigungu` 자식을 포함하고, `sigungu`는 정확히 일치한다는 후보 semantics가 있다.

### 6.2 Cursor 불변식

- environment, key version, endpoint, catalog version, query-condition digest와 position에 HMAC 서명한다.
- 메뉴 cursor는 store ID도 scope에 포함한다.
- 현재 후보 TTL은 최초 발급 기준 600초이고 다음 page에서 연장하지 않는다.
- 만료·변조·scope 변경은 `INVALID_CURSOR`다.
- Frontend는 cursor가 있었던 요청에서만 cursor를 제거하고 첫 page를 최대 1회 재조회한다. 두 번째 실패를 반복 복구하지 않는다.
- 검색 조건을 바꾸면 기존 cursor를 폐기한다.

## 7. 구현·검증 상태와 외부 API 활성화 조건

지정 개발 DB 적용·실제 제한 계정 검증을 완료했다. 기본 공개 Router와 외부 API는 미활성이며, 아래 경로는 외부 공개 시의 목표 연결이다.

```text
Frontend public-read data source
  -> HTTPS gateway
  -> FastAPI public Router
  -> SQLPublicReadSource (명시적 주입형 구현)
  -> 최소 권한 PostgreSQL role + RLS/GRANT
  -> 명시적 Backend DTO projection
```

### 7.1 완료한 개발 범위

- 사용자 승인으로 개발 전용 Supabase `truck-sekwon`에 Migration·가상 Seed·제한 그룹/로그인 역할·RLS·column GRANT를 적용했다. SQL 해시·적용 내역은 [적용 이력](../../supabase/policies/public-read.md)에 기록했다.
- `quokka_public_reader` 실제 제한 로그인으로 TLS 재접속 후 행/컬럼 차단·역할 상속·우회 권한·쓰기/DDL/역할 상승 거부를 검증했다. 관리자 접속 후 SET ROLE한 결과로 대체하지 않았다.
- SQL page source와 기존 snapshot source를 함께 지원한다. 목록의 전역 조건·정렬·keyset 후 limit+1 선택과 선택 매장의 완전 회차 대조 방식이 구현되어 있다.
- Backend 183개·Mock 7개, 임시 로컬 PostgreSQL의 목록 73페이지 정합성과 취소/pool 재사용, 개발 Supabase의 프로세스 내부 HTTP 23개 검사 결과를 기록했다.
- 이 결과는 지정 개발 DB와 검증 환경의 증거다. 기본 Router 등록·Frontend 실제 연결·GCP 배포/외부 HTTPS 검증은 완료로 표시하지 않는다.

### 7.2 외부 API 공개 전에 남은 조건

1. GCP 배포 환경에 관리 계정과 분리한 제한 자격증명을 공급하고, 해당 환경에서 실제 제한 로그인·TLS를 검증한다.
2. 환경별 JWT와 분리된 cursor secret·환경·key version을 공급하고 같은 환경의 Backend 인스턴스 간 일치·회전·rollback 절차를 확인한다.
3. 기본 공개 Router 등록과 Frontend data source 전환·복구 방법을 검토한다. 현재 두 경로는 미활성이다.
4. 외부 HTTPS 경로·origin 보호·CORS·rate limit과 Uvicorn/NGINX/ngrok 접근·오류 로그의 원문 query·좌표·cursor 비노출을 검증한다.
5. Frontend·gateway·Backend·DB timeout budget을 맞추고, Backend의 안전한 503 응답 전에 상위 계층이 연결을 끊지 않는지 확인한다.
6. 실제 데이터 규모의 SQL 실행 계획·부하, catalog/회차 상한과 pool/동시성 예산을 검증·조정한다.
7. 실제 category/region 원천·version 운영과 공개 좌표 동의·정밀도·노출 시간을 합의한다.
8. 위 배포 환경과 실제 연결 경로의 Frontend·Backend·Infra 통합 회귀 및 적용/복구 절차를 확인한다.

## 8. 구현된 SQL page와 기존 snapshot 공급 경계

- 기존 `PublicReadSource.snapshot()`과 Python의 검색·상태·거리·정렬·pagination 계산은 유지한다. 별도로 transaction/page source를 명시적으로 주입할 수 있다.
- SQL source는 한 요청의 repeatable-read/read-only transaction에서 제한 역할과 catalog를 확인하고, HTTP가 서명·scope·정렬 형식을 검증한 위치 tuple만 받아 page를 조회한다. raw cursor·key는 받지 않는다.
- 목록은 SQL에서 전역 공개 조건·검색·카테고리·지역·영업·거리·정렬·keyset을 적용한 뒤 limit+1을 선택한다. 그 매장의 전체 관련 공개 회차(취소/휴무 포함)를 읽어 기존 Python 상태·거리 계산과 대조하고 DTO로 투영한다.
- 상세는 대상 매장·완전 회차를 조회한다. 메뉴는 공개 부모 EXISTS → 부모404 우선 → cursor 검증 → 대상 메뉴 page 순서로 조회한다.
- catalog 각각 5,000행, 선택 매장의 상태 회차 총 10,000행 초과는 503이다. 임의 후보 ID 선절단이나 부분 회차로 상태를 계산하지 않고 운영 DB 전체를 Python snapshot으로 로드하지 않는다.

현재 방식의 구현·지정 개발 환경 정합성 검증은 완료했다. 실제 데이터 규모의 실행 계획·부하·상한 조정은 남아 있다. 반환 행 수 제한은 DB 내부의 전역 필터/정렬 연산량 제한을 의미하지 않는다. 다른 read model이나 pagination 방식으로 전환할 때는 cursor·정렬·인덱스·일관성·DTO 호환성을 함께 검토한다.

## 9. Timeout·오류·로그 경계

- 현재 Frontend HTTP, Backend source, DB command 기본값은 각각 5초다. 같은 값은 최종 budget 합의가 아니다.
- timeout 순서에는 안전한 오류 envelope를 반환하고 취소된 SQL·connection을 정리할 여유가 있어야 한다.
- Backend는 source timeout을 503 `SERVICE_UNAVAILABLE`로, 예상 밖 오류를 500 `INTERNAL_ERROR`로 변환한다.
- log와 error에는 query 원문, 좌표, cursor, SQL, DB 주소·자격증명, 내부 column, raw exception을 포함하지 않는다.
- access log는 canonical route label과 안전한 상태·latency만 사용한다.
- network/timeout/503 재시도 횟수와 backoff는 rate limit·UX 합의 전 자동화하지 않는다.

## 10. 담당자별 확인 목록

### Backend 담당자

- [ ] SQL source와 Python 계산의 책임 경계
- [ ] `is_open`에 필요한 회차 범위와 overlap 처리
- [ ] 404 은닉, 오류 code 안정성, API version
- [ ] cursor position·catalog version·rotation
- [ ] source timeout·DB 취소·pool 반환

### Frontend 담당자

- [ ] null/false/0 및 이미지 없음 표시
- [ ] cursor 1회 복구, 검색 조건 변경·오래된 응답 처리
- [ ] category/region catalog 미제공 상태의 필터 UX
- [ ] 실제 data source 전환과 Mock fallback 정책
- [ ] Backend보다 먼저 끊지 않도록 timeout 조정

### Backend·Supabase 담당자(사용자) 및 Infra 담당자

DB Schema·Migration·RLS는 사용자 담당이며, Infra는 배포·비밀값·gateway·로그 영향을 검토한다.

- [ ] 물리 table/column 이름, FK·soft delete·index
- [ ] 공개 role, RLS, GRANT, view/function security mode
- [ ] cursor secret 공급·rotation·rollback
- [ ] gateway TLS·CORS·timeout·rate limit·origin 보호
- [ ] 민감 query/좌표/cursor 없는 log·metric

## 11. 실제 Migration 전 반드시 합의할 사항

1. 물리 Schema와 기존 점주 관리 Schema의 canonical 이름.
2. 공개 자격의 정의와 이를 변경할 권한 주체.
3. SQL projection/pagination 방식과 transaction isolation.
4. 공개 위치 좌표의 동의·정밀도·노출 시간.
5. 검색 semantics와 필요한 extension/index.
6. category/region catalog의 원본·version 제공 방식.
7. role/RLS/GRANT 조합과 보안 테스트 환경.
8. timeout·rate limit·관측·장애 복구 budget.
9. Migration 적용·rollback·seed fixture·승인 절차.
10. 계약 version과 Backend/Frontend 배포 순서.

## 12. 검증과 변경 관리

- 정상, empty, null/0/false, 400/404/500/503, timeout, invalid response, 변조·만료 cursor fixture를 생산자와 소비자가 공유한다.
- SQL source PR은 실제 DB integration test와 권한 음성 테스트를 포함해야 한다.
- 필드 삭제, required/null 변경, enum 축소, 공개 조건 완화, cursor scope 변경은 breaking change로 검토한다.
- 계약 변경은 생산자·소비자·이유·영향·전환·검증·reviewer를 PR에 기록한다.
- 이 초안 승인 전에는 `official`, `production-ready`, `RLS complete`, `API connected`로 표시하지 않는다.

## 13. 승인된 개발 준비 범위 (2026-12-02)

- 프로젝트 `truck-sekwon` (`dqigijwlalqspzffvrfh`)의 개발 전용 사용과 지정 경로의 파일 수정을 사용자가 승인했다.
- PR #35 `4bb232e`를 문서 기준으로 사용한다. 팀의 물리 Schema·SQL pagination·공개 위치·적용 절차 합의는 별도다.
- 물리 후보·카탈로그 version은 [ERD](../../docs/ERD.md), 실제 적용 전 순서·복구·검증 한계는 [Supabase 검토 기준](../../supabase/policies/public-read.md)이 원본이다.
- 제한 그룹/LOGIN 분리, column GRANT, 공개 부모 RLS 및 가상 Seed를 작성하고 추가 승인 후 개발 DB에 적용했다. 비밀값은 로컬 전용 Git 제외 파일에 별도로 공급했다.
- 공개 catalog 사용은 활성 항목으로 제한한다. 공급자 입력에는 계층 검증을 위한 inactive metadata가 포함될 수 있다는 추가 제안을 검토해야 한다.
- Backend에는 별도 점검기와 SQL page source 후보가 있다. 기존 snapshot source·DTO·cursor를 재사용하고 HTTP 계층에서만 서명/조건/정렬 위치를 검증한다.
- SQL page 후보는 전역 필터·상태·거리·정렬·keyset 후 limit+1을 선택하고 해당 매장의 완전 회차로 기존 계산과 대조한다. 임의 후보 ID 선절단이나 운영 전체 snapshot 적재를 사용하지 않는다.
- 임시 로컬 DB의 73페이지 정합성·RLS·취소 검증과 개발 Supabase의 실제 제한 로그인·권한·HTTP 23개 검사가 통과했다. 실행 계획/부하, 공개 좌표·카탈로그 원천·환경별 budget은 별도로 검토한다.
- 적용 SQL 해시·대상·결과는 [적용 이력](../../supabase/policies/public-read.md)에 기록했다. 이후 Schema 변경은 새 Migration으로 관리하며 외부 API 활성화와는 구분한다.

## 14. PR #36 리뷰의 후속 협의 사항 (2026-12-02)

근거: [LLM 담당 리뷰](https://github.com/mackievboy/quokka-ai-project/pull/36#pullrequestreview-6147697361).
상태: **제안 접수·미합의**. 아래 논의로 DB·공개 DTO·LLM 입력 제약을 변경하거나 적용된 Migration을 수정하지 않는다.

- 제안은 DB와 광고 입력의 이름·가격·장소 상한을 맞추고, LLM의 메뉴 개수/24시간 제한을 완화하는 방향이다. 현재 LLM 입력은 메뉴 최대 10개, 영업 구간 최대 24시간을 서버에서 검증한다.
- Backend 검토 의견: 일반 매장·메뉴·위치 원본과 광고 생성 입력의 목적·제약을 구분한다. 화면 줄 수를 근거로 저장 원본을 일괄 축소하거나 메뉴 payload 상한을 없애는 결정은 내리지 않는다. 광고용 선택 메뉴·사용자가 확인한 짧은 표기·전체 요청 크기/토큰/시간 예산을 함께 검토한다.
- 매장 표시 이름에 적용할 30자 근거는 공식 자료의 대상 필드·문자 단위·법적/시스템 제한 여부를 확인한 뒤 협의한다. 사업자등록 상호와 서비스의 공개 매장 표시 이름을 자동으로 동일하게 취급하지 않는다.
- 장소는 공개 조회에서 null을 유지한다. 광고 생성에 필요한 장소는 광고 요청 경계에서 검증하는 방안을 논의하며, 공개 회차 컬럼의 NOT NULL 전환으로 확정하지 않는다.
- 영업 시간의 업무 상한을 변경한다면 UI 안내와 서버 검증을 함께 맞춘다. 날짜 오입력 차단을 Frontend에만 맡기지 않는다.
- Unicode code point와 grapheme은 NFC 적용만으로 항상 같아지지 않는다. 글자 단위·이모지·결합 문자·요청 크기를 Backend/Frontend/LLM 공통 예시로 검증해야 한다.
- 공개·판매·품절은 서로 다른 상태다. 광고에 넣을 메뉴의 공개/판매 조건, 품절 포함 여부, 선택 개수 상한은 따로 합의한다.
- 가격 null/0 의미, 사업자번호·대표자명 제외, category code를 표시 이름으로 변환하는 방향은 현재 공개 조회 의미와 맞는다. 매장 description을 광고 묘사로 자동 대체하거나 아직 없는 광고 요청 테이블을 확정하지 않는다.
- 변경에 합의하면 Backend/Frontend/LLM 입력·오류·전환·테스트를 함께 검토하고, DB 변경이 필요할 경우 이미 적용한 SQL은 보존한 채 새 Migration으로 관리한다.

## 15. 대표 이미지 중계 전환안 (2026-12-07)

상태: 사용자 승인으로 구현한 **개발 후보**. Infra 요청에 따른 철회 가능한 Backend 중계이며 Frontend·Infra의 활성화 검토는 남아 있다. 기존 null 전용 소비자는 URL을 거부하므로 배포만으로 URL 반환을 켜지 않는다. 계약 원본은 이 절이며 API 문서와 Backend 안내는 이를 참조한다.

- 생산자 Backend(jins091125), 소비자 Frontend(mackievboy), Gateway·R2 운영 검토 seolwoom. 목적은 R2 주소·임시 자격증명을 노출하지 않고 현재 공개 대표 이미지만 반환하는 것이다.
- `GET /stores/{store_id}/thumbnails/{asset_id}`: 로그인 없이 요청하며 두 경로 값은 UUID다. query는 허용하지 않는다. 잘못된 UUID/query는 400 `INVALID_QUERY`다.
- 매 요청에서 공개 적격·미삭제 매장, 동일 매장 자산, 저장 완료·공개 적격·미철회·미삭제 자산, 현재 대표 참조 일치를 검증한다. 적격 JPEG는 200 `image/jpeg`; 미존재·철회·교체·비공개·다른 매장 자산은 404 `IMAGE_NOT_FOUND`; DB·발급기·R2·무결성 장애는 503 `SERVICE_UNAVAILABLE`다. 비정상 upstream 404/401/403도 503으로 변환한다.
- 세 응답 모두 `Cache-Control: no-store`다. 오류 JSON은 기존 `error: {code,message,fields:[]}` 형식이다. R2 URL·key·토큰·예외 원문은 반환하지 않는다. Range/조건부 요청도 공개 조건을 다시 확인하고 전체 200 또는 404/503을 반환하며 206/304는 지원하지 않는다.
- 목록·상세 `thumbnail_url` 필드는 항상 존재한다. 기본값은 null이며, 활성화 후 현재 적격 자산이 있으면 검증된 HTTPS origin의 위 경로 URL이다. 적격 이미지가 없으면 null이다. 목록·상세 조회는 R2를 호출하지 않는다. URL 발급 뒤 철회/장애도 가능하므로 UI는 로딩 실패 시 기본 이미지를 표시해야 한다.
- 공개 JSON의 기존 5초 예산은 유지한다. 별도 이미지 경로는 전체 15초, 누적 DB 5초·발급 2초·R2 5초(연결 최대 2초) 개발 예산을 적용한다. 무조건 재시도하지 않으며 실제 자격증명 만료를 확인한 경우만 같은 누적 예산에서 한 번 재발급한다.
- 전환 순서: Frontend의 HTTPS/null/로딩 실패 처리 확인 → Migration·제한 역할과 전용 Backend factory 동시 전환 → Gateway 경로·모든 상태 캐시 우회 확인 → 가상 JPEG 검증 → `THUMBNAIL_URLS_ENABLED=true`와 검증된 공개 origin 적용. 플래그를 끄면 다시 null이지만 이미 발급된 이미지 URL은 매 요청 인가를 계속 수행한다.
- 업로드·이미지 디코딩·대표 이미지 지정 쓰기 API, 전체 이미지 형식/해상도 정책은 이번 범위 밖이다. 저장 완료 전에 신뢰할 수 있는 생산자가 실제 JPEG와 길이·SHA-256·크기를 검증해야 한다. 이 구현의 JPEG 경계·메타데이터 일치 검사는 디코더를 대신하지 않는다.
- 검증: Mock API/실패/취소/기본 null과 격리 PostgreSQL의 실제 제한 역할·RLS·복합 FK·철회 전환을 검사한다. 공유 VM 실제 R2와 Frontend 전환 검증은 별도다.
