# Security

인증, 권한, RLS, 비밀정보 관리와 보안 검증 절차를 기록합니다.

현행 상태(2026-12-02): SQL 공급자·제한 역할·RLS·column GRANT를 구현하고 지정 개발 Supabase에 적용해 실제 제한 로그인으로 검증했다. 기본 공개 Router와 외부 API는 미활성이며, GCP 자격증명·cursor 키 공급 및 외부 HTTPS·로그·timeout 검증은 후속이다.

## Backend 직접 DB 연결의 보안 기준 (2026-11-27)

이 절은 기초 연결 모듈의 baseline 기록이다. 현재 공개 조회의 역할·업무 SQL·개발 DB 적용 상태는 아래 2026-12-02 절을 기준으로 한다. 사용자 JWT·점주별 인가는 공개 조회 검증과 별도다.

- 목적·이유: PostgreSQL 직접 연결에서 자격증명·전송·권한 경계를 유지한다.
  이전에는 연결 구현이 없었으며, 이번에는 읽기 전용 연결 기반을 추가한다.
- `DATABASE_URL`에는 DB 비밀번호가 포함된다. 서버 환경변수 또는 Git에서 제외된
  로컬 `.env`로 공급하고 URL·비밀번호·연결 인자·드라이버 오류 원문을 로그에 남기지 않는다.
- Supabase API 키는 PostgreSQL 비밀번호를 대신하지 않는다. 이 연결 모듈은
  `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`를 사용하지 않는다.
- TLS는 서버 인증서 체인과 호스트명을 검증한다. 검증을 끄거나 평문으로 재시도하지 않는다.
  필요한 CA는 Supabase에서 받아 `DATABASE_SSL_ROOT_CERT` 또는 URI의 `sslrootcert`로 지정한다.
- 설정·연결 오류는 비밀값 없는 메시지로 바꾼다. DB 오류 원문을 공개 API 응답에 전달하지 않는다.
- 현재 풀은 읽기 전용이며 시작 시 `SELECT 1`만 수행한다. 사용자 데이터 API에 연결하지 않는다.
  진단 접속 성공은 일반 점주 권한·매장 격리·RLS 검증 성공을 의미하지 않는다.
- 업무 경로 연결 전 최소 권한 DB 역할을 정한다. `postgres`·테이블 소유자·BYPASSRLS 등
  RLS 우회 가능 권한을 일반 점주 요청의 기본 경로로 사용하지 않는다.
- Backend의 JWT 서명·발급자·만료·audience 검증과 매장별 인가는 별도로 구현해야 한다.
  PostgreSQL 연결은 Supabase 사용자 JWT를 자동 반영하지 않는다.
- TODO: 검증된 사용자 문맥을 트랜잭션 안에서 RLS에 전달하는 방식, 사용자·시스템 역할 분리.
  풀 재사용 시 사용자 문맥이 다음 요청으로 새지 않는지 실제 DB로 검증해야 한다.
- TODO: 공개/비공개 컬럼 보호, 관리자 정책, 실제 grants·RLS, 사업자번호 암호화·키 관리.
- 검증·전환: 가상 자격증명으로 오류·로그 비노출·TLS 설정·자원 정리를 테스트한다.
  운영 데이터·실제 개인정보를 사용하지 않고, 실제 DB 테스트 환경을 별도로 확인한다.
- 영향 경로·소비자: 백엔드 설정·DB 연결·앱 수명주기 및 향후 인증·DB 호출 코드.
- 관련 보안 검토자: 유찬혁(jins091125), 김민협(seolwoom). 미확정 권한 정책을 확정하지 않는다.

근거: [Supabase SSL 연결 안내](https://supabase.com/docs/guides/database/psql).

## 공개 매장 조회 보안 계약 초안 (2026-12-02)

> 상태: **지정 개발 DB 적용·제한 계정 검증 완료, 운영 전환 검토 중**. SQL 공급자와 제한 역할·RLS·GRANT를 구현·적용했으며 기본 공개 Router와 외부 API는 미활성이다.
> 읽기 전용 transaction은 데이터 공개 권한의 대체 수단이 아니다.

### 1. 목적·영향·검토자

- 목적: 비로그인 공개 조회가 필요한 최소 데이터만 반환하도록 API projection, DB 권한, RLS를 겹겹이 제한한다.
- 생산자: 구현된 PostgreSQL 공개 조회 source와 명시적 주입형 Backend 공개 조회 API.
- 소비자: 비로그인 Frontend, 운영 보안·감사·모니터링.
- 영향 경로: `supabase/migrations/`, `supabase/policies/`, Backend DB source·점검기·검증 도구와 공통 문서. SQL 공급자와 제한 역할·RLS를 구현했고, 사용자 승인으로 지정 개발 DB에 적용해 검증했다. 배포 환경 secret 공급과 외부 공개 검증은 후속이다.
- 관련 검토자: Backend·보안·DB 담당 유찬혁, Frontend 담당 채윤휘빈센트, Infra 담당 김민협. 최종 승인권자와 필수 리뷰 규칙은 협의 필요다.

### 2. 비로그인 공개 조회 원칙

- `GET /stores`, `GET /stores/{store_id}`, `GET /stores/{store_id}/menus`는 인증 토큰 없이 사용할 공개 API 후보다.
- 공개 API는 “모든 행을 익명 사용자에게 직접 공개”한다는 뜻이 아니다. Client는 PostgreSQL이나 Supabase Data API를 직접 호출하지 않고 Backend의 제한된 projection만 사용한다.
- 비공개·공개 자격 없음·삭제 매장은 목록에서 제외하고 상세·메뉴에서 404로 통일한다. 존재 여부, 비공개 사유, 점주 정보는 노출하지 않는다.
- 하위 메뉴·회차는 부모 매장이 공개 자격을 잃으면 함께 차단한다. 자식 행 자체가 공개 상태여도 부모 조건을 우회할 수 없다.
- 사업자번호, 대표자명, 사용자 ID, 연락처, 관리자 메모, 검증 상태, 내부 공개 판정 플래그, 삭제 시각, 감사 정보는 공개 projection에 포함하지 않는다.
- 현재 코드처럼 DTO를 명시적으로 구성하고 내부 snapshot을 `asdict`, ORM 자동 직렬화 또는 `SELECT *` 결과로 직접 응답하지 않는다.

### 3. 지정 개발 DB의 최소 권한 역할

개발 전용 `truck-sekwon`에는 아래 역할을 적용하고 별도 제한 계정으로 TLS 접속해 검증했다.

| 역할 | 실제 구성과 용도 |
|---|---|
| `quokka_public_read` | NOLOGIN 권한 그룹. 승인된 컬럼 SELECT와 RLS 정책 대상 |
| `quokka_public_reader` | 위 그룹만 상속하는 LOGIN 계정. 공개 SQL source의 실제 제한 접속 주체 |

- role은 `SUPERUSER`, `BYPASSRLS`, 테이블 owner, Migration owner, `service_role`과 분리한다.
- 쓰기 권한, DDL 권한, Schema 생성 권한, 내부 인증·사업자 테이블 접근 권한을 부여하지 않는다.
- 허용 대상은 승인된 공개 view/function 또는 필요한 테이블의 최소 column `SELECT`로 제한한다.
- 이번 개발 구현은 `quokka_public_reader`로 직접 로그인한다. 관리자 로그인 후 SET ROLE을 사용하는 방식을 선택 대기 상태로 두거나 실제 제한 로그인 검증의 대체 경로로 취급하지 않는다.
- Supabase 사용자 JWT를 PostgreSQL 연결이 자동 반영한다고 가정하지 않는다. Client에게 사용자 JWT를 요구하지 않는 공개 조회이며, DB에는 위 제한 LOGIN 계정으로 접속한다. 인증된 점주·관리자 경로와 pool/transaction context를 명확히 분리한다.
- 풀 반환 전 role과 session setting이 초기화되는지 검증한다. 공개 요청이 이전 인증 요청의 context를 이어받거나 반대 상황이 발생해서는 안 된다.
- 개발 검증용 제한 비밀값은 별도 Git 제외 파일에 공급했다. GCP/운영 자격증명 공급·회전·pool 예산 및 해당 환경의 TLS 재접속 검증은 후속이다.

### 4. 적용한 RLS와 GRANT 및 공개 투영 경계

RLS는 행 접근을 제한하지만 column 공개를 자동 제한하지 않는다. 다음 두 층을 모두 적용한다.

1. **행 경계:** 현재 개발 구현은 직접 테이블 RLS에서 부모·자식 공개 조건을 강제한다.
2. **열 경계:** column-level GRANT로 source에 필요한 최소 열만 허용하고 HTTP DTO를 명시적으로 구성한다.

다음 표는 경계 요약이다. 실제 적용 SQL과 검증 이력의 원본은 [Supabase 정책 문서](../supabase/policies/public-read.md)에 연결한다.

| 대상 | 적용/검토 경계 | 열 경계 |
|---|---|---|
| 매장 | `is_public AND is_public_eligible AND deleted_at IS NULL` | ID·이름·설명·카테고리·공개 위치 계산에 필요한 최소 열 |
| 메뉴 | 자체 공개·판매·미삭제 **AND EXISTS(공개 가능한 부모 매장)** | ID·매장 ID·이름·가격·통화·품절·정렬에 필요한 열 |
| 영업 회차 | 공개 상태 계산에 필요한 행 **AND EXISTS(공개 가능한 부모 매장)** | 시간·상태·공개 위치 계산에 필요한 최소 열 |
| 카테고리 | 내부 source는 비활성 metadata도 읽고 HTTP에는 활성 항목만 사용 | code·name·is_active |
| 지역 | 내부 source는 전체 계층 metadata를 검증하고 공개 필터/표시는 자신·상위 지역의 활성 여부를 확인 | code·name·level·parent_code·is_active |

영업 상태 계산에는 취소, 조기 종료, 전체 휴무, 겹침 판정 정보가 필요할 수 있다. 이 내부 계산 열을 HTTP에 공개하지 않으면서 source role이 읽을 범위를 정확히 정해야 한다. 단순히 “확정된 공개 회차만 SELECT”하면 `is_open` 계산이 현재 코드와 달라질 수 있다.

공개 view/function을 사용할 경우 다음을 추가 검토한다.

- `security_invoker` 우선 여부와 `search_path` 고정.
- `SECURITY DEFINER`가 필요한 경우 owner·실행 권한·SQL injection·RLS bypass를 별도 보안 리뷰.
- 함수가 임의 query, raw cursor 또는 사용자 제공 identifier를 동적 SQL에 연결하지 않는지.
- 현재 개발 구현은 Backend 전용 제한 역할을 사용하고 `anon`·`authenticated`·`service_role`의 신규 업무 테이블 권한을 회수했다. 다른 공개 접근 경로를 추가하려면 별도 보안 검토가 필요하다.

### 5. 공개 위치와 개인정보

- `display_location`은 현재 또는 다음 공개 영업 회차 위치, 없으면 기본 지역을 사용한다는 후보 semantics가 있다.
- 정확한 위도·경도는 영업 위치 공개 동의, 공개 시작·종료 시점, 종료 후 숨김, 정밀도 축소 여부를 합의하기 전 운영 공개하지 않는다.
- Client가 전달한 현재 위치 좌표와 검색어는 접근 로그, 오류 메시지, metric label에 기록하지 않는다.
- 거리 계산은 원점 좌표를 저장할 이유가 없으며 요청 처리 후 폐기한다. 분석 목적 수집이 필요하면 별도 개인정보 검토와 동의가 필요하다.

### 6. 공개 자격 변경과 일관성

- 한 요청은 일관된 DB snapshot에서 부모 자격, 하위 데이터, 영업 상태를 계산해야 한다.
- 공개 자격 철회 후 시작되는 새 요청은 즉시 차단해야 한다. 요청 간 positive permission cache는 두지 않는다.
- 조회 도중 철회가 발생했을 때 현재 transaction 결과를 끝까지 반환할지 취소할지는 isolation·SLO와 함께 합의한다. 어느 경우에도 이후 요청에 오래된 공개 판단을 재사용하지 않는다.
- cursor는 권한 증표가 아니다. cursor가 유효해도 매 page에서 현재 공개 자격을 다시 확인한다.
- 기본 `thumbnail_url`은 null이며 대표 이미지 중계 개발 후보의 활성화·철회·캐시 경계는 아래 보안 검토와 공개 조회 계약 §15를 따른다.

### 7. Cursor secret과 버전 관리

- 현재 후보 cursor는 별도 32바이트 이상 secret, environment, key version, HMAC signature와 600초 수명을 요구한다.
- secret은 앱 설정 저장소에서 환경별로 공급하고 Git, Client, log, 예시, error에 넣지 않는다.
- 개발·테스트·운영 secret을 재사용하지 않는다. 환경이 다른 cursor는 수용하지 않는다.
- key rotation 중 이전 key 수용 기간과 rollback 절차를 정한다. 현재 codec은 한 key만 받으므로 dual-read가 필요하면 별도 Backend 변경과 테스트가 필요하다.
- cursor 원문은 접근 로그에 남기지 않는다. 요청 path를 canonical route label로 기록하고 query string을 제외한다.

### 8. Timeout·남용 방지·오류 비노출

- Backend source, DB command, Frontend, gateway timeout의 취소 순서와 여유 시간을 합의한다. 동일한 5초 기본값을 계약 완료로 보지 않는다.
- DB timeout이나 Client disconnect 후 SQL과 connection이 계속 점유되지 않도록 취소 전파·transaction rollback·pool 반환을 검증한다.
- 일반 HTTP 요청의 method·등록 route, 허용·중복 query key, `limit`, `store_id`, 좌표 쌍 등 기본 구조는 업무 조회 전에 검증한다. 단, 메뉴 cursor는 부모 매장 존재·공개 여부를 감추기 위해 아래 순서를 지킨다.
  1. 일반 HTTP 요청의 기본 구조를 검증한다. 이 단계에서는 메뉴 cursor의 길이·형식·서명·만료·scope를 판정하지 않는다.
  2. 제한된 SQL로 부모 매장의 공개 자격만 확인한다.
  3. 부모가 없거나 비공개·공개 자격 없음·삭제 상태면 cursor와 관계없이 404를 반환한다.
  4. 공개 부모에 대해서만 메뉴 cursor의 길이·형식·서명·만료·scope를 검증한다.
  5. cursor가 유효한 요청만 공개 메뉴 page를 조회한다.
- 목록 cursor 등 부모 404 은닉 예외가 없는 입력은 가능한 한 비용이 큰 SQL 전에 검증한다. 전체 URI 크기 상한은 애플리케이션 cursor 검증과 구분하여 Gateway·Ingress 정책으로 합의한다.
- endpoint별 rate limit, 최대 동시 조회, 최대 result size는 Infra·Backend가 데이터 규모 측정 후 합의한다. Cloudflare만으로 origin 보호를 대체하지 않는다.
- 오류 응답과 log에는 SQL, table/column 이름, DB host, 자격증명, raw exception, 입력값, cursor, 좌표를 넣지 않는다.
- 등록된 공개 GET 라우트 내부에서 생성하는 400/404/500/503은 현재 안전한 envelope를 유지하며 공개/비공개 차이를 오류 문구로 구분하지 않는다. 미등록 경로 404와 허용되지 않은 method 405는 FastAPI 기본 정책의 범위다.

### 9. 보안 검증 기준

다음 기준을 개발 DB의 적용·제한 로그인·API 검사 및 임시 로컬 PostgreSQL의 회귀 결과와 대조한다. 증거와 한계는 아래 적용 상태 및 정책 문서에 기록한다. GCP/외부 경로에서는 해당 환경의 증거를 추가해야 하며 운영 개인정보는 사용하지 않는다.

1. 공개 매장만 목록·상세에 나타나며 비공개, 자격 없음, soft-deleted 매장은 모두 차단된다.
2. 공개 메뉴/회차라도 부모가 비공개로 바뀌면 즉시 차단된다.
3. 비공개 매장 ID의 상세·메뉴 응답이 존재하지 않는 ID와 동일한 404인지 확인한다.
4. 공개 role이 사업자·사용자·관리자·감사 column/table을 직접 SELECT할 수 없는지 확인한다.
5. RLS on/off, owner, `BYPASSRLS`, service role을 구분하고 운영 Backend가 우회 role을 사용하지 않는지 확인한다.
6. connection pool 재사용·오류·timeout 이후 role/session/JWT context가 다음 요청에 남지 않는지 확인한다.
7. catalog 비활성화·매장 공개 철회·메뉴 삭제가 같은 transaction과 다음 요청에서 어떻게 보이는지 검증한다.
8. 변조·만료·다른 환경·다른 검색 조건·다른 매장 cursor를 거부하고 원문을 log에 남기지 않는지 확인한다.
9. SQL injection, 매우 긴 검색·cursor, 중복 query, page 크기 초과가 DB 부하 전에 차단되는지 확인한다.
10. 정확한 좌표가 합의된 정책보다 넓게 노출되지 않고 접근 로그·metric에 저장되지 않는지 확인한다.
11. source timeout·DB 오류가 안전한 503/500으로 변환되고 connection·transaction이 정리되는지 확인한다.
12. 직접 DB/Data API 접근으로 Backend projection을 우회할 수 없는지 확인한다.

### 10. 운영 전환 전 남은 검토 사항

- GCP/운영 환경의 제한 LOGIN 자격증명 공급·회전, 인증/관리 경로와의 pool 분리·예산 및 실제 TLS 재접속 검증.
- 현재 직접 테이블 RLS·column GRANT·명시적 DTO projection을 변경할 경우의 view/function 보안 검토.
- 실제 데이터 규모의 상태 계산/전역 SQL 실행 계획·부하·catalog/회차 상한 조정.
- 위도·경도 공개 동의·정밀도·시간 범위.
- gateway rate limit, timeout, CORS, origin 접근 제한.
- cursor key rotation·rollback·관측 지표.
- 이미지 URL 발급·철회·보관 정책.
- 보안 테스트 실행 환경, 적용·rollback 승인자, 감사 증거 보관 방식.

지정 개발 DB의 RLS·제한 로그인 검증 완료와 운영 공개 준비 완료를 구분한다. 남은 배포·개인정보·외부 경로 조건을 확인한 뒤 기본 공개 Router와 외부 API 활성화를 검토한다.

## 개발 DB·제한 역할 적용·검증 상태 (2026-12-02)

- 사용자 확정: `truck-sekwon` / `dqigijwlalqspzffvrfh`는 개발 전용이다. 실제 개인정보·운영 데이터로 테스트하지 않는다.
- 이 절과 API/ERD는 PR #35 `4bb232e` 수정본을 기준으로 확장했다. 파일 수정 권한은 실제 DB 적용·최종 공통 계약 합의와 구분한다.
- 실제 확인한 기존 `postgres`, `service_role`, `supabase_read_only_user`에는 RLS 우회 권한이 있어 공개 runtime으로 사용하지 않는다.
- `quokka_public_read`(NOLOGIN) 그룹과 `quokka_public_reader`(LOGIN)를 비우회·비소유·쓰기 없음으로 적용했다. reader는 제한 그룹만 상속하며 해당 계정으로 직접 로그인해 검증했다.
- Migration은 reader에 비밀번호를 설정하지 않는다. 실제 비밀값 발급·보관·공급은 별도 승인된 관리 경로에서 수행한다.
- 정책 원본과 검토/적용 순서는 [Supabase 검토 기준](../supabase/policies/public-read.md)에 연결한다. 실제 정책을 별도 파일로 이중 적용하지 않는다.
- 공개 판정·삭제·수정 컬럼은 column GRANT에서 제외한다. source의 취소·휴무 회차 계산 입력과 catalog `is_active`는 필요한 내부 입력으로만 허용한다.
- inactive catalog metadata는 source의 계층 검증용이다. 공개 DTO·필터에 비활성 항목을 노출하지 않는다. 이 DB 입력 범위는 관련 담당자 검토 대상이다.
- 신규 테이블은 RLS/FORCE 및 역할별 SELECT 정책을 가진다. Supabase 기본 `anon`·`authenticated`·`service_role` 및 `PUBLIC`의 신규 객체 권한은 회수한다. 전역 grant는 바꾸지 않는다.
- `backend/scripts/check_public_read_db.py`는 실제 reader 로그인, 역할 상속, 우회 속성, 소유권, Schema CREATE, 유효 컬럼 권한과 RLS/FORCE를 읽기 전용으로 검사한다.
- 출력은 고정 코드만 사용한다. 비밀값·SQL·원문 예외·조회 데이터는 출력하지 않는다. fixture 옵션도 행 값 대신 결과만 출력한다.
- 이 점검기는 함수의 모든 실행 경로, 확장 객체, 모든 정책 분기와 동시성까지 보증하지 않는다. 별도 실제 RLS·Data API·pool·철회·취소 통합 검증이 필요하다.
- SQL 공급자 후보는 요청마다 실제 제한 로그인 사전 점검을 거치고 repeatable-read/read-only transaction을 사용한다. 기존 관리자 풀을 공개 source로 채택하지 않는다.
- 임시 로컬 PostgreSQL에서 새 역할 생성·SCRAM 로그인·RLS·컬럼 거부·명시적 READ WRITE에서도 쓰기/DDL/역할 상승 거부·공개 철회·SQL 취소/pool 재사용을 검증했다. metadata Mock과 실제 SQL 검사 결과를 구분한다.
- 사용자 추가 승인 후 지정 개발 Supabase의 DB 적용·역할 생성·실제 TLS 제한 로그인 검증을 완료했다. 공개 runtime은 미활성이다.
- 제한 로그인 비밀값은 별도로 생성해 Git 제외 `backend/.env.public-read`에 로컬 사용자 ACL로 저장했다. 기존 `.env`·관리 계정은 변경하지 않았다.
- Schema USAGE 없이 객체 SELECT ACL만 있는 기본 통계뷰는 실제 조회가 거부된다. 점검기는 Schema와 객체 권한을 함께 검사하며, Supabase 전역 grant를 변경하거나 확장 Schema 접근을 추가하지 않았다.
- 실제 제한 계정에서 비공개 부모/자식·컬럼 차단, 0/null, 7종 쓰기/DDL/역할 상승 거부와 API 23개를 확인했다. 기본 Data API 세 역할에도 새 업무 테이블 권한이 없음을 확인했다.

## 대표 이미지 중계 보안 검토 (2026-12-07 개발 후보)

목적은 공개 JSON 역할에서 R2 식별자·자격증명을 분리하면서 이미지 철회가 새 요청에 반영되도록 하는 것이다. Backend(jins091125)·Infra(seolwoom)가 역할·TLS·로그·Gateway 캐시를, Frontend(mackievboy)가 URL 오류 처리를 검토한다. 공개 계약과 활성화 조건은 [계약 §15](../shared/contracts/public-read.md#15-대표-이미지-중계-전환안-2026-12-07)에 있다.

- JSON 읽기 역할에는 image_assets의 id/store_id와 stores.thumbnail_asset_id만 추가한다. 별도 quokka_public_image_reader는 이미지 중계용 제한 그룹의 필요한 컬럼만 읽고 RLS를 우회하지 않는다. anon/authenticated/service_role에 새 자산 권한을 부여하지 않는다.
- 시작과 요청마다 역할·상속·접근 가능한 컬럼·FORCE RLS를 점검한다. DB 조회는 짧은 readonly transaction에서 끝낸 후 발급기/R2를 호출한다. 응답 직전 새 DB snapshot으로 다시 검증해 읽는 도중 철회된 바이트를 버린다. 최종 검사 이후의 동시 변경까지 네트워크 전송과 원자적으로 묶는 보장은 없다.
- 발급기 HTTPS는 지정 CA와 호스트명 검증·서비스 Bearer를 유지한다. R2는 고정 account endpoint와 UUID 생성 key만 사용하며 HTTPS 인증서 검증, GET 전용 SigV4, auto region을 적용한다. 임의 URL·redirect·환경 proxy·쿠키를 허용하지 않는다.
- 실제 바이트 수 상한, 승인된 길이·SHA-256·JPEG 경계 및 Content-Type을 확인한다. 저장 전 실제 JPEG 디코딩 검증은 생산자 책임이며 이 GET 경로는 업로드나 디코더를 구현하지 않는다.
- R2 요청 중 httpx/httpcore 로그를 해당 async context에서 억제한다. 애플리케이션 오류에는 내부 예외를 싣지 않는다. Infra의 접근 로그·APM·Gateway에서도 Authorization·발급 응답·R2 key/호스트·DB 연결 문자열을 수집하지 않도록 검토해야 한다.
- no-store, nosniff를 적용하고 ETag/304/공유 캐시를 사용하지 않는다. Gateway에서 오류 응답과 조건부 요청도 캐시 우회해야 한다. 공개 이미지 동시성/호출 빈도와 운영 예산은 Infra와 추가 검토한다.

격리 PostgreSQL에서 실제 제한 역할·컬럼 음성 검사·부모 공개 RLS·타 매장 FK 차단·철회 검증을 수행했다. 공유 VM·실제 R2·Gateway·브라우저의 종합 검증을 완료한 상태로 해석하지 않는다.

## 점주 권한·광고 작업 저장 보안 후보 (2026-12-08)

사용자 승인으로 추가한 개발 후보이며 Backend(jins091125)·Infra(seolwoom)가 JWT/DB 문맥·역할·Secret·trigger를, Frontend(mackievboy)가 비공개 응답·권한 오류 처리를 검토한다.
외부 계약은 [점주 작업 후보](../shared/contracts/owner-ad-jobs.md), 단일 정책 SQL과 상세 보안·적용/복구 검토는 [RLS 안내](../supabase/policies/owner-ad-jobs.md)를 따른다.

- 검증된 JWT 사용자와 현재 활성 membership을 매 요청·재접수마다 확인한다. 로그인·NTS 검증으로 관리 권한을 자동 부여하지 않는다.
- 전용 점주 LOGIN과 별도 worker LOGIN은 비소유·비우회 역할이다. 행 RLS/FORCE와 컬럼 GRANT, 시작/transaction별 권한 감사를 함께 적용한다.
- 사용자 문맥은 Backend가 transaction-local GUC로 전달한다. DB에서 JWT를 재검증하는 구조가 아니므로 해당 DB 자격증명을 가진 Backend를 신뢰 경계로 둔다. 취소·반납 후 다른 사용자의 문맥이 남지 않아야 한다.
- 일반 점주는 관계 부여·상태 변경·이력 쓰기를 못 한다. 이력 추가만 postgres 소유의 고정 SQL SECURITY DEFINER trigger로 제한하고 직접 EXECUTE·동적 SQL을 허용하지 않는다.
- 본문·query·멱등 키를 제한하고 서버 스냅샷만 저장한다. 응답에 작성자·hash·key를 노출하지 않으며 모든 `/owner/` 응답은 no-store다. 원문·JWT·SQL·연결 문자열을 오류·접근 로그에 넣지 않는다.
- 기존 공개/이미지 역할은 신규 관계·작업·이력을 읽지 못한다. 실제 제한 로그인·RLS·철회·취소·재시작은 격리 로컬 DB 검증 대상이며 공유 환경 적용·VM 검증은 별도다.

운영 활성화 전 관리 권한 부여/회수, 요청·비용 한도, 작업 실행·결과 대조·성공 저장, 보관·회원 탈퇴/개인정보 삭제와 FK RESTRICT 해소 절차를 협의한다.

## 광고 executor·R2 쓰기 보안 후보 (2026-12-10)

변경 목적은 중복 생성·지연 결과·응답 유실·저장 위조를 내부 실행 경계에서 차단하는 것이다. 영향은 Backend 실행 코드·신규 ad_execution schema이며 기존 owner/public/worker 권한을 확대하지 않는다. Backend·Infra/보안과 Image·LLM·Frontend가 [공통 후보](../shared/contracts/ad-execution-candidate.md)를 리뷰한다.

- 별도 비우회 executor LOGIN을 시스템 전용으로 사용한다. #66 작업/현재 membership/삭제 여부만 읽고 source·admission·membership을 수정할 수 없다. 새 테이블 FORCE RLS·정확한 컬럼 grants·권한 drift 감사를 적용한다. 이벤트 append만 고정 definer trigger를 사용한다.
- enqueue/retry/cancel/status는 신뢰하는 서버 내부 명령이며 owner API로 노출하지 않는다. 실제 원본 registry 인가·업로드·서비스 인증·운영 worker Secret 공급은 미연결이다. 잘못된 매장/사용자 자산 입력을 내부 명령에 직접 연결하지 않는다.
- lease 만료·취소 요청·timeout은 원격 종료 증명이 아니다. unknown 상태와 슬롯을 보존하고 Image는 같은 작업/dispatch를 조회한다. 채널 재실행은 종결 실패·retry_safe·현재 버전·예산을 확인한 명시적 재시도만 허용한다. 동기 LLM Brief/Post에는 원격 조회가 없으므로 unknown을 자동 재호출하거나 가상 lookup으로 해소하지 않는다.
- R2 쓰기는 Backend가 담당하는 후보다. 별도의 키 범위 PUT+GET 자격증명 공급은 Infra와 협의한다. 기존 읽기 issuer를 쓰기 경로로 확장하지 않는다. 불변 비공개 키·조건부 PUT·인증 GET의 실제 MIME/길이/SHA-256 확인을 완료 조건으로 사용한다.
- object_key·자산 manifest는 서버가 구성한다. URL·임의 파일 경로를 읽지 않는다. HTTPS·인증서 확인, byte/deadline 제한·redirect/proxy/cookie 차단·비밀 HTTP 로그 억제를 적용한다. SVG/JSON은 비공개 보존만 하고 브라우저에 실행하지 않는다.
- confirmed_revision은 저장 결과의 내부 확정이며 공개 적격·점주 승인·SNS 게시·랜딩 배포가 아니다. 원격 IAM scope, 이미지 실제 디코딩, 저장 증빙의 운영 관측·삭제/탈퇴·비용/점주별 한도는 활성화 전 남은 검토다.

격리 localhost TLS·실제 제한 LOGIN/RLS 검증과 Mock Producer/R2 검증을 구분해 [Backend 안내](../backend/docs/ad-execution-candidate.md) 및 PR에 결과를 기록한다. 공유 Supabase·GCP·유료 생성·운영 게시 검증을 뜻하지 않는다.

리뷰 후 revision 공통 실행권·불변 Brief/Post와 SNS 출처, 승인 엔진 package pin·유료 호출 직전 현재 권한/승인 재검사, 관측 UTC/증빙 ID와 전체 Image/채널/attempt 바인딩을 추가했다. 검수 이슈 및 image fact_check는 우선 held이며 경고 예외는 단독 확정하지 않는다. 새 definer는 workflow 이벤트의 고정 append만 수행한다. 점주 내부 투영도 현재 membership을 검사하고 비밀/실행 내부 필드를 제외한다. 원본 사진 registry·실제 서비스 인증·LLM wire 검증 및 취소 종결 영수증은 후속 연결·리뷰 대상이다.

무결성 오류로 인한 전역 큐 고착을 막기 위해 DB에 종결 rendered 증빙이 있는 채널만 확인된 무결성 오류에서 held로 전환한다. Post 호출 전 부적합 입력과 수신 완료 후 사용할 수 없는 LLM 결과도 제한된 사유로 보류한다. 유효 lease와 바인딩을 검사하고 안전한 allowlist 사유만 저장/투영하며 객체·원본·이전 확정본을 보존한다. 원격 실행 불명·전송/HTTP 오류·미확정 종결 증빙은 슬롯을 유지한다. FORCE RLS·기존 계정 격리는 유지하며 추가 grants와 사유 제약은 Backend/Infra 보안 리뷰 대상이다. 근거·전환은 [단일 계약 후보](../shared/contracts/ad-execution-candidate.md), 검증은 [Backend 안내](../backend/docs/ad-execution-candidate.md)를 따른다.
