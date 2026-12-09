# 공개 조회 Migration 검토·적용 기준

상태: **사용자 승인으로 지정 개발 DB 적용·검증 완료**. 외부 공개 runtime 활성화와 공통 계약 최종 합의는 별도다.
정책 SQL 원본은 [202612020001_public_read_candidate.sql](../migrations/202612020001_public_read_candidate.sql) 한 곳이다.

## 범위와 검토 대상

- 개발 프로젝트: `truck-sekwon`, ref `dqigijwlalqspzffvrfh`. 사용자가 2026-12-02 개발 전용으로 확정했다.
- 소비자: Backend 공개 조회 공급자. Frontend는 Backend DTO만 사용한다.
- 관련 검토: Backend·DB 유찬혁, Frontend 채윤휘빈센트, Infra 김민협. 물리 이름·Migration 절차·배포 승인은 아직 공동 검토 대상이다.
- 신규 후보는 `public.store_categories`, `regions`, `public_read_catalog`, `stores`, `menus`, `business_sessions` 6개다.
- 기존 테이블/역할을 자동 채택하지 않는다. 이름 충돌 시 전체 transaction을 실패시키고 조사한다.
- 점주 쓰기·Auth·사업자정보·이미지·예약 Schema 및 API 활성화는 포함하지 않는다.

## 역할·행·열 경계

| 대상 | 후보 권한 |
|---|---|
| `quokka_public_read` | NOLOGIN, 비우회 그룹, 허용 컬럼 SELECT만 |
| `quokka_public_reader` | 별도 LOGIN, 위 그룹만 상속. 생성 시 비밀번호 NULL |
| 공개 매장 | 공개 설정·공개 자격·미삭제 조건을 RLS로 강제 |
| 메뉴 | 자체 공개·판매·미삭제 + RLS가 허용하는 부모 EXISTS |
| 영업 회차 | 공개·미삭제·draft 아님 + 공개 부모. 취소·전체 휴무는 계산 입력으로 유지 |
| 카탈로그 | **내부 공급자에만** 비활성 항목과 `is_active`까지 허용하여 완전한 지역 계층을 검사 |

카탈로그 metadata 전체 허용은 HTTP 공개 필터에 비활성 항목을 내보내는 계약이 아니다.
이는 PR #35의 “활성 catalog만 사용”을 지키기 위한 공급자 입력 제안이며 담당자 리뷰가 필요하다.
사업자·연락처·점주 데이터는 이 Schema에 만들지 않는다. 매장 자격 플래그·삭제·수정 시각은 SELECT에서 제외한다.
회차 `status`, `is_closed_all`, `early_end_at`은 상태 계산용으로 허용하고 HTTP에는 명시적으로 투영한다.
모든 후보 테이블은 ENABLE/FORCE RLS, 역할 전용 SELECT 정책만 갖는다. 쓰기 정책은 없다.
`PUBLIC`, `anon`, `authenticated`, `service_role`의 신규 객체 권한을 명시적으로 회수한다.
기존 Supabase 전역 default privilege나 다른 서비스 객체는 변경하지 않는다.

## 카탈로그·지역 제약

- `public_read_catalog`의 singleton UUID version을 별도 관리한다. category/region INSERT·UPDATE·DELETE·TRUNCATE마다 같은 transaction의 invoker trigger가 version을 변경한다.
- trigger는 SECURITY DEFINER가 아니며 source 역할에는 실행·쓰기 권한을 주지 않는다.
- catalog writer는 version 갱신 권한도 필요하다. 현재 후보의 적용·Seed는 별도 승인된 관리자 경로를 전제로 한다.
- version 행을 지우면 이후 catalog 갱신을 실패시킨다. 관리자에 의한 직접 version 수정/복원은 절차상 통제해야 한다.
- 지역 FK는 부모 존재와 자신의 level/null 형태를 강제한다. 부모가 반드시 sido인지, 활성 자식의 부모가 활성인지까지 DB 제약으로 보장하지 않는다.
- 향후 source는 전체 catalog에서 `RegionCatalog` 계층·활성 조건을 검사하고 오류는 503으로 차단해야 한다. 쓰기 경로의 교차 행 검증과 동시성 정책은 별도 합의한다.

## 적용 전 순서

1. 위 Schema·catalog metadata 범위·역할 이름·Migration 실행/이력 도구를 담당자가 검토한다.
2. 대상 프로젝트와 빈 업무 Schema, 동일 이름의 역할/객체가 없는지 확인한다. 연결 문자열과 비밀번호는 출력하지 않는다.
3. PostgreSQL 버전, 실제 관리자 권한, Supabase default grants를 확인한다. 특히 `PUBLIC`에서 상속되는 Schema CREATE가 있으면 별도 협의한다. 이 Migration은 전역 Schema grant를 바꾸지 않는다.
4. 격리 DB에서 빈 DB 구축·실패 rollback·재실행 충돌·제약·정책 SQL을 실제 실행 검증한다. 이 후보는 임시 localhost PostgreSQL 17.12에서 실제 제한 SCRAM 로그인까지 **검증 완료**했다. 지정 Supabase 검증과는 구분한다.
5. 사용자에게 검토된 SQL과 대상·영향을 보여준 뒤 실제 개발 DB 적용 승인을 받는다. 파일 수정 승인을 DB 적용 승인으로 확대하지 않는다.
6. 승인된 관리자 경로에서 Migration을 한 transaction으로 실행하고 성공 이력을 기록한다. 현재 저장소에는 자동 Migration 도구가 없다.
7. 별도로 승인된 Seed만 실행한다. Seed guard setting은 개발용 실행 확인일 뿐 프로젝트 식별 증거가 아니다. 충돌을 덮어쓰거나 reset하지 않는다.
8. 새 reader 로그인 비밀값은 안전한 관리 경로에서 공급한다. Git·SQL 파일·명령 인자·댓글에 넣지 않는다. runtime 설정과 관리자 설정을 분리한다.
9. 실제 reader 계정으로 아래 점검기를 실행한다. `postgres` 접속 후 SET ROLE로 검사한 결과를 실제 로그인 검증으로 대체하지 않는다.

```powershell
backend/.venv/python312-env/Scripts/python.exe backend/scripts/check_public_read_db.py --project-ref dqigijwlalqspzffvrfh
backend/.venv/python312-env/Scripts/python.exe backend/scripts/check_public_read_db.py --project-ref dqigijwlalqspzffvrfh --verify-fixtures
```

점검기는 기존 `.env`/프로세스 설정의 `DATABASE_URL`과 검증된 TLS만 사용한다. 설정 파일을 직접 수정하지 않는다.
관리 설정과 분리한 ignored 파일을 읽으려면 `--env-file backend/.env.public-read`를 사용한다. 파일은 자동 생성/수정하지 않으며 실제 비밀값을 예시에 넣지 않는다. 프로세스 환경변수 우선순위는 기존 설정 로더와 동일하다.
직접 endpoint host 또는 pooler host+프로젝트 user suffix가 지정 개발 프로젝트와 일치해야 한다.
repeatable-read/read-only transaction에서 실제 login, 역할 상속(SET ROLE 가능 경로 포함), 우회 속성, 소유권,
Schema CREATE, Schema USAGE와 객체 ACL을 결합한 유효 컬럼 읽기·쓰기 권한, 테이블 단위 SELECT, RLS/FORCE 상태를 점검한다.
출력은 고정 결과 코드만 포함한다. metadata는 최대 10,000행이며 초과 시 실패한다.
Seed 표본 검사는 공개/비공개/자격/삭제 부모, 메뉴 상태, 취소·휴무 회차, 0/null·품절, 비공개 컬럼 거부를 확인한다.
Seed가 없으면 실패하므로 빈 결과를 RLS 성공으로 오인하지 않는다.

## 검증 한계와 활성화 조건

metadata 사전 점검 및 Seed 표본 성공은 전체 DB 보안 검증이 아니다. 특히 함수 실행 권한·SECURITY DEFINER 경로,
sequence/large object, 확장 객체, 정책의 모든 논리 분기와 권한 변경 경쟁 상태를 전부 감사하지 않는다.
별도 관리자 연결로 공개 철회 후 새 요청 차단, 부모 자격 변경, pool 재사용, SQL 취소, Data API 차단,
실제 제한 로그인 연결·TLS 및 목록/상세/메뉴별 최소 SQL 범위를 검증해야 한다.
쓰기 권한은 metadata로 검사하며, read-only transaction에서 UPDATE 실패했다는 사실만으로 GRANT 차단을 주장하지 않는다.
owner/JWT/매장 관리 정책은 미구현이고 점주 API에 이 reader를 재사용하지 않는다.
SQL page source 후보는 limit+1 전역 keyset 선택 후 해당 매장의 완전 회차를 읽어 기존 계산과 비교한다.
카탈로그 각각 5,000행, 상태 회차 총 10,000행 초과는 503이며 부분 snapshot을 성공으로 반환하지 않는다.
상세는 대상 매장·회차, 메뉴는 부모 EXISTS와 대상 page만 조회한다. raw cursor·키는 SQL 공급자에 보내지 않는다.
Backend·Supabase 담당자는 사용자다. 공개 위치·카탈로그 원천·실행 계획/부하·timeout budget 및 Infra 배포 영향을 검토하기 전 기본 Router를 활성화하지 않는다.

## 실패·복구

- Migration은 BEGIN/COMMIT으로 원자 적용한다. 실행 도구는 첫 오류에서 중단하고 같은 연결에서 ROLLBACK을 확인해야 한다.
- 동일 SQL 재실행 시 role/table 충돌은 의도된 실패다. 이미 적용된 Migration을 고쳐 덮어쓰지 않는다.
- Seed도 별도 transaction이며 기존 UUID/code 충돌 시 실패한다. 가상 데이터 초기화 도구는 제공하지 않는다.
- 성공 적용 후 자동 down Migration, CASCADE DROP, DROP ROLE은 제공하지 않는다. 데이터·의존성·활성 연결을 확인한 별도 복구 변경을 검토한다.
- SQL source는 명시적 주입형 후보이며 기본 앱의 DB 경로를 전환하지 않는다. 추후 전환 시 이전 runtime 복귀와 데이터 복구를 구분한다.

## 실제 로컬 검증 명령과 결과

```powershell
backend/.venv/python312-env/Scripts/python.exe backend/scripts/test_public_read_postgres.py --bin-dir backend/.venv/public-read-postgres/pgsql/bin
```

이 검증기는 `.env`를 읽지 않고, 매번 새 임시 localhost 클러스터만 만들며 finally에서 종료한다.
PostgreSQL 공식 [Windows 다운로드](https://www.postgresql.org/download/windows/)가 안내하는
[EDB ZIP](https://www.enterprisedb.com/download-postgresql-binaries)의 17.12-2를 ignored `backend/.venv/`에만 풀었다.
[공식 SHA256](https://get.enterprisedb.com/postgresql/postgresql-17.12-2-windows-x64-binaries.zip.sha256)은
`520c8c6f19abb3b31fa83ec5e486e2f769eedd7593d94e60a7cda8a5bfb4df91`로 대조했다.
시스템 설치·PATH·서비스·방화벽·Supabase 설정 변경이나 새 Python 패키지는 없다.

검증 범위는 Migration 실패 원자성·역할/Seed 충돌·Seed guard·제약·실제 제한 로그인·RLS/컬럼 거부,
read-only를 명시적으로 해제한 transaction에서도 쓰기/DDL/TRUNCATE/역할 상승 거부, 부모 철회·catalog version이다.
가상 매장 40개 등의 HTTP 목록 73페이지를 기존 snapshot 계산과 비교하고 상세·메뉴·0/null·400/404,
카탈로그 변경 cursor 거부·SQL 취소 후 pool 재사용·행 상한 초과503·RLS 해제 시 차단도 검사한다.
Supabase 연결 특성, 전역 쿼리 실행 계획/대규모 부하, 실제 catalog·좌표 정책, 외부 gateway·로그 검증은 포함하지 않는다.

## 지정 개발 DB 적용 전 확인 (2026-12-02)

기존 TLS 연결로 metadata만 읽어 PostgreSQL 17.12, `public` 테이블·뷰 0개,
`quokka_public_read`/`quokka_public_reader` 역할 이름 충돌 0개, PUBLIC의 public Schema CREATE 권한 없음을 확인했다.
기존 접속은 `postgres`이며 이 확인을 제한 역할의 RLS 검증으로 해석하지 않는다.
아래 추가 승인·적용 이력에 따라 이 사전 점검 후 실제 적용을 완료했다.

적용 승인 대상은 이 문서에 연결한 Migration의 6개 신규 테이블·카탈로그 trigger·RLS·column GRANT,
비우회 그룹/LOGIN 역할 2개와 가상 Seed다. 기존 관리 계정과 `.env`는 보존한다.
제한 LOGIN은 생성 직후 PASSWORD NULL이므로, 실제 사용 전 안전하게 별도 비밀값을 공급하고 제한 계정으로 재접속해 검사해야 한다.
공개 API 외부 활성화, 기존 데이터 삭제·reset, 전역 Supabase 설정 변경은 적용 범위에 포함하지 않는다.

## 적용·검증 이력 (2026-12-02)

- 사용자가 테이블 6개·역할 2개·가상 Seed의 실제 개발 DB 적용과 제한 계정 검증을 명시적으로 승인했다.
- 대상: `truck-sekwon` / `dqigijwlalqspzffvrfh`, PostgreSQL 17.12. 관리자 TLS 연결에서 Migration·Seed·제한 로그인 설정을 하나의 transaction으로 commit했다.
- Migration SHA256: `c0ecc9381098122c31a061aa17b71d39022a9d057d852aabee310d6fed22dfc0`.
- Seed SHA256: `275e0210f1bbe915e530df0d060abf8477ca048c205592d3a16d426e51b69a4b`.
- 기존 SQL 파일은 적용 후 수정하지 않는다. 파일 이름/주석의 candidate·NOT APPLIED는 작성 당시 상태이며 현행 적용 상태는 이 이력을 따른다.
- 별도 CLI Migration 이력 테이블은 만들지 않았다. 새 적용/복구 변경은 위 대상·파일 해시와 기존 객체 상태를 확인한 새 Migration으로 관리한다.
- 가상 행 수: `store_categories=1`, `regions=2`, `public_read_catalog=1`, `stores=4`, `menus=6`, `business_sessions=6`.
- 6개 테이블 모두 RLS/FORCE, `anon`·`authenticated`·`service_role`의 새 업무 테이블 접근 권한 0개를 확인했다.
- 제한 계정으로 새 TLS 연결 후 역할 상속·우회 속성·소유권·Schema/컬럼 권한·Seed 행/컬럼 차단 검사를 통과했다.
- READ WRITE transaction에서 쓰기·DDL·TRUNCATE·관리 역할 전환 등 7종이 권한 오류로 차단되었고, 모든 시도는 rollback했다.
- SQL source의 프로세스 내부 HTTP 검사 23개로 공개 필드 allowlist·목록/상세/메뉴·메뉴 cursor page·가격0/null·품절·필터·잘못된 입력·부모404를 확인했다.
- 첫 점검의 통계뷰 경고는 객체 SELECT ACL만 평가한 오탐이었다. `extensions` Schema USAGE가 없어 실제 조회는 거부된다. 점검기를 두 권한의 결합으로 수정했고, 격리 DB에서 Schema 접근을 추가하면 다시 차단하는 회귀도 검증했다. 전역 Supabase 권한은 바꾸지 않았다.
- 제한 비밀값은 공식 libpq의 SCRAM 생성으로 SQL에 평문을 보내지 않고 공급했다. Git 제외 `backend/.env.public-read`에 현재 로컬 사용자 ACL로 저장했으며 기존 `.env`·`.env.example`의 해시가 유지되었다.
- 외부 Uvicorn/ngrok/NGINX 공개 서버·Frontend 전환은 실행하지 않았다. 환경별 cursor key·timeout·로그·origin 보호는 실제 공개 전 검증 대상이다.

근거: [PostgreSQL RLS](https://www.postgresql.org/docs/current/ddl-rowsecurity.html),
[컬럼과 테이블 권한](https://www.postgresql.org/docs/current/ddl-priv.html),
[Supabase 역할](https://supabase.com/docs/guides/database/postgres/roles).

## 대표 이미지 추가 후보의 적용·복구 검토 (2026-12-07)

실제 정책은 [202612070001_thumbnail_relay.sql](../migrations/202612070001_thumbnail_relay.sql) 한 곳에서 관리한다. 이 파일은 설명이며 별도 적용 SQL이 아니다. 기존 적용 Migration은 수정하지 않는다. 대상은 기존 공개 조회 Schema가 있는 개발 DB이며 공유·운영 DB 적용은 실행하지 않았다.

- 목적/영향: 대표 참조와 image_assets/FORCE RLS·복합 FK·불변 자산 trigger, 이미지 전용 제한 그룹/LOGIN을 추가한다. 기존 stores 행의 참조는 null이며 데이터 변환이나 기존 공개 조건 완화는 없다.
- 기존 quokka_public_read에는 참조 UUID 컬럼만 추가한다. quokka_public_image_reader는 별도 비밀번호를 안전한 채널로 공급해야 하며 Migration의 LOGIN 비밀번호는 NULL이다. 원격 서버 비밀번호를 Git이나 SQL 이력에 넣지 않는다.
- 이미지 역할의 stores 공개 정책은 image_assets를 역참조하지 않아 RLS 순환을 피한다. assets는 공개 부모의 현재 참조·저장 완료·적격·미철회·미삭제를 모두 만족해야 보인다. 쓰기/DDL/일반 사용자 Data API 권한은 추가하지 않는다.
- 배포 전 역할명/기존 권한/Schema 충돌, 제약 생성 잠금과 실행 계획, 생산자의 JPEG·SHA-256 보증을 검토한다. 작성 순서와 기존 Schema 업그레이드는 격리 localhost PostgreSQL에서 검증했다.
- 중요 전환: 기존 public_read_dev 감사는 새 컬럼 권한을 의도적으로 거부한다. Migration과 thumbnail_dev factory를 조율해 함께 전환해야 한다. URL 플래그 false만으로 기존 factory가 새 Schema를 수용하는 것은 아니다.
- 적용 순서: 사전 백업/대상 확인 → 기존 Schema 위 새 Migration 단일 transaction → 이미지 LOGIN 비밀 설정과 검증된 TLS 연결 → 새 factory 시작 감사 → Gateway 중계/캐시 우회 → 가상 객체 검증 → Frontend 준비 후 URL 활성화. 적용일·대상 식별·SQL 해시·검증 결과는 실제 실행한 뒤 이력에 추가한다.
- 복구: URL 플래그를 꺼 null 반환부터 복원한다. 전체 이전 factory 복귀는 추가 GRANT·정책·FK·자산을 점검한 별도 승인 복구가 필요하다. 신규 자산 데이터를 임의 DROP/DELETE하는 역 Migration은 제공하지 않는다. tombstone·R2 정리/보관 정책은 별도 협의한다.
- Backend/DB 검토 jins091125, URL 소비자 mackievboy, 운영·TLS·Gateway 검토 seolwoom. 활성화 전 팀 검토를 사용자 파일 수정 승인으로 대체하지 않는다.
