# 점주 권한·광고 작업 RLS 검토와 적용 후보

2026-12-08. 사용자 승인으로 작성·로컬 검증한 개발 후보다. 공유 개발 DB와 운영 DB에는 이 Migration을 적용하지 않았다.
정책 SQL의 단일 원본은 [202612080001_owner_ad_jobs.sql](../migrations/202612080001_owner_ad_jobs.sql)이다.
외부 의미는 [계약 후보](../../shared/contracts/owner-ad-jobs.md), 실행·검증은 [Backend 안내](../../backend/docs/owner-ad-jobs.md)를 참조한다.
소유자 Backend(jins091125), 역할·Secret·배포 보안 검토 Infra(seolwoom), API 소비 검토 Frontend(mackievboy)다.

## 의존·대상·적용 순서

1. 별도 적용 결정 때 프로젝트·개발 환경·기준 커밋·기존 Schema와 백업/복구 가능 여부를 확인한다. 연결 문자열은 출력하지 않는다.
2. 기존 공개 조회 Migration과 `202612070001_thumbnail_relay.sql`이 먼저 적용된 기준이다. 이 변경은 기존 파일을 고치지 않는다.
3. 실제 Supabase의 `auth.users(id)`와 기존 stores·menus·business_sessions·store_categories, postgres·anon·authenticated·service_role을 확인한다.
4. 새 역할·함수·테이블과 충돌이 없는지 확인한다. 파일은 BEGIN/COMMIT 단위로 한 번 적용하며 오류 시 ROLLBACK한다. 기존 객체를 IF NOT EXISTS로 채택하지 않는다.
5. 새 두 LOGIN은 PASSWORD NULL 상태다. 적용 후 별도 안전한 절차로 비밀번호를 정하고 전용 Secret으로 공급한다. 기존 공개 읽기·이미지·관리 계정은 바꾸지 않는다.
6. 별도 검증·승인 절차를 거쳐 가상 사용자에 최소 membership을 부여한다. 점주 역할·worker 역할에는 membership 쓰기 권한이 없다.
7. 실제 제한 로그인으로 TLS·권한 감사·A/B 매장 격리·철회·취소·기존 공개 조회를 검증한 뒤 opt-in 앱을 연결한다.

위 순서는 후속 적용 안내다. SQL 작성 승인은 공유 환경 적용·계정 생성/교체·배포 승인이 아니다.
Migration은 새 빈 테이블과 역할·정책·trigger만 추가하며 기존 매장·공개 여부·대표 이미지·가상 fixture 행을 갱신하지 않는다.
정책 추가에 따른 기존 테이블 잠금·권한 감사 비용·실제 Supabase 권한 호환은 적용 전 확인한다.

## 데이터·권한

| 대상 | 점주 그룹 quokka_owner_api | 신뢰된 worker 그룹 quokka_ad_job_worker |
|---|---|---|
| store_memberships | 본인의 활성 관계 SELECT | 시작 시 권한 확인에 필요한 최소 컬럼 SELECT |
| stores | 활성 관리 관계의 미삭제 매장 id/name/category_code | id/deleted_at SELECT |
| store_categories | code/name/is_active SELECT | 없음 |
| menus·business_sessions | 관리 매장의 미삭제 행, 스냅샷용 컬럼 SELECT | 없음 |
| ad_jobs | 현재 관리 매장 SELECT, 본인 명의 신규 접수 컬럼 INSERT | 최소 컬럼 SELECT, state/version만 UPDATE |
| ad_job_events | 현재 관리 매장의 작업 이력 SELECT | SELECT |

두 LOGIN은 해당 그룹 하나만 상속하고 객체 소유·SUPERUSER·BYPASSRLS·CREATEDB·CREATEROLE·REPLICATION·Schema CREATE 권한을 갖지 않는다.
기본 transaction은 읽기 전용이며 접수·상태 변경 코드만 명시적으로 READ WRITE로 전환한다.
RLS는 행, column GRANT는 열과 쓰기 범위를 각각 제한한다. 신규 테이블은 FORCE RLS이며 PUBLIC·Data API 세 역할의 권한을 회수한다.
실제 런타임은 매 transaction에서 역할·상속·소유권·Schema CREATE·전체 접근 가능한 컬럼·RLS/FORCE를 감사한다.
이 감사가 모든 함수 경로·정책 의미나 관리자의 의도적 변경까지 증명하지는 않는다.

Backend가 JWT를 검증하고 transaction-local `quokka.user_id`에 UUID를 바인딩한다. 문맥 누락은 행을 허용하지 않는다.
**이 GUC는 DB에서 JWT를 독립 검증하는 수단이 아니다.** DB 자격증명은 신뢰된 Backend만 보유한다.
이 계정으로 직접 접속 가능한 주체는 GUC의 사용자를 위조할 수 있으므로 브라우저·점주·다른 서비스에 계정을 주지 않는다.
pool 재사용·실패·취소 후 문맥 누출은 실제 격리 DB에서 검증한다.

## 이력 trigger·보안 검토

일반 역할은 이력을 직접 INSERT/UPDATE/DELETE하지 못한다.
`quokka_record_ad_job_event`만 postgres 소유 SECURITY DEFINER trigger로 고정된 `public.ad_job_events` INSERT를 수행한다.
search_path는 pg_catalog, 동적 SQL·외부 호출은 없고 PUBLIC·런타임 역할의 직접 EXECUTE는 회수한다.
postgres 전용 INSERT 정책은 소유자가 FORCE RLS를 우회하지 않는 경우에도 동작하도록 한정했다.
이 좁은 권한 상승은 접수/전이와 이벤트를 같은 transaction에 저장하기 위해 필요하며 함수 소유·본문·호출 trigger를 Infra 보안 리뷰에 포함한다.
업무 입력 불변·전이·version 검사는 SECURITY INVOKER guard가 담당한다. worker도 membership을 변경할 수 없다.

매장·Auth 사용자 FK는 RESTRICT, 이력은 복합 FK `(store_id,job_id)`로 타 매장 연결을 막는다.
작업 물리 삭제·이력 변조를 차단하는 것은 현재 후보의 감사 보존 수단이다. 영구 보관이나 회원 탈퇴 정책의 확정이 아니다.
계정 삭제·개인정보 삭제·이력 정리·백업 보관은 운영 전 별도 절차와 후속 Migration으로 정한다.

## 실패·복구

적용 중 실패하면 같은 세션에서 ROLLBACK 후 객체·역할 잔존을 확인한다. COMMIT 후 재실행은 충돌로 실패해야 한다.
앱 시작·API 검증이 실패하면 새 점주 앱 연결을 중단하고 기존 공개 읽기 앱으로 유지/복귀한다.
이미 저장된 jobs·events·membership은 보존한다. 이 작업 때문에 공개 여부나 기존 대표 이미지 등록을 철회하지 않는다.
새 테이블 DROP·역방향 SQL·권한 확대·FORCE RLS 해제로 장애를 우회하지 않는다. DB 보완은 별도 검토한 전진 Migration으로 수행한다.
외부 실행 결과가 불명확하면 processing을 자동 재실행하지 않는다. 대조 실행기와 성공 상태는 아직 구현하지 않았다.

격리 PostgreSQL에서 적용 중 오류 rollback, 실제 두 제한 LOGIN·RLS·컬럼 제한·타 매장 차단·권한 상승 거부,
동시 접수·CAS·이력 무결성·철회·취소·문맥 격리·재시작·기존 공개/이미지 역할 회귀를 검사한다.
실제 Supabase Auth·Data API·VM·Gateway·R2의 종합 검증 완료를 뜻하지 않는다.

## PR #66 Infra 리뷰: 적용 기록과 실제 Supabase 확인

2026-12-10. Backend/DB(jins091125)는 Schema·권한·업무 검증을, Infra(seolwoom)는 관리 연결·Secret 분리·TLS·Gateway·VM 복구를 검토한다. 아래는 **별도 적용 승인 후의 실행 절차**다. 이번 문서 수정에서 공유 DB·계정·서비스를 변경하지 않았다.

실행 구현 기준은 `9e67ae87c42ed111305741cd5e63e2cbb50e6f80`이며 후속 문서 수정 head로 적용할 때는 승인한 전체 SHA를 기록한다. 적용 전 프로젝트 ref·개발 환경·적용 담당자·시간·기존 공개/이미지 앱 SHA와 실행 명령·백업/복구 확인·승인 대상 Migration을 비밀값 없는 적용 기록에 남긴다. 새 Secret 버전 식별자는 보안 운영 기록에만 남기고 값은 출력하지 않는다.

적용 의존 순서는 다음과 같다. 이미 적용된 Migration은 다시 실행하지 않고 해당 원문과 실제 객체·권한을 비교한다. Supabase Migration 이력에 자동 등록된다고 가정하지 않는다.

1. `202612020001_public_read_candidate.sql`: 기존 공개 조회 기반.
2. `202612070001_thumbnail_relay.sql`: 대표 이미지 기반. 기존 이미지 앱·권한 감사와의 정합성은 [대표 이미지 적용 안내](../../backend/docs/thumbnail-rollout.md)를 따른다. 수동 fallback/resume 파일을 일반 Migration 순서에 끼워 넣지 않는다.
3. `202612080001_owner_ad_jobs.sql`: 이번 점주 역할·membership·작업·이력. `BEGIN/COMMIT` 원문을 변경하지 않고 지정된 단일 관리 세션에서 실행한다.

#69의 `20261210000*` 실행 Migration은 이 적용 범위가 아니다. 다른 브랜치·후속 Schema를 포함하면 별도 전환 계획을 검토한다. 단순히 migrations 폴더 전체를 실행하지 않는다.

Supabase 관리자 연결이 역할 생성·그룹 GRANT·`auth.users` FK·함수 소유권 변경을 허용하는지 먼저 확인한다. 생성되는 그룹은 `quokka_owner_api`, `quokka_ad_job_worker`, LOGIN은 `quokka_owner_api_login`, `quokka_ad_job_worker_login`이다. 객체 충돌이나 권한 오류가 나면 중단한다. `postgres` 소유 trigger와 `TO postgres` append 정책을 다른 소유자로 임의 치환하거나 service_role로 우회하지 않는다.

### 관리 연결의 읽기 전용 메타데이터 확인 SQL

아래 쿼리는 비밀번호·JWT·작업 본문을 읽지 않는다. 승인 후 Migration 적용 결과를 **읽기 전용**으로 확인하는 예다. Supabase 관리 연결에서의 통과가 실제 제한 LOGIN의 검증을 대신하지 않는다.

```sql
BEGIN READ ONLY;
SELECT rolname,rolcanlogin,rolsuper,rolinherit,rolcreatedb,rolcreaterole,
       rolreplication,rolbypassrls
FROM pg_roles
WHERE rolname IN ('quokka_owner_api','quokka_owner_api_login',
                 'quokka_ad_job_worker','quokka_ad_job_worker_login')
ORDER BY rolname;

SELECT member.rolname AS login, parent.rolname AS inherited_role, m.admin_option
FROM pg_auth_members m
JOIN pg_roles member ON member.oid=m.member
JOIN pg_roles parent ON parent.oid=m.roleid
WHERE member.rolname IN ('quokka_owner_api_login','quokka_ad_job_worker_login')
ORDER BY member.rolname,parent.rolname;

SELECT c.relname,c.relrowsecurity,c.relforcerowsecurity
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public'
  AND c.relname IN ('store_memberships','ad_jobs','ad_job_events')
ORDER BY c.relname;

SELECT t.tgname,t.tgenabled,pg_get_userbyid(p.proowner) AS function_owner,
       p.prosecdef,p.proconfig
FROM pg_trigger t JOIN pg_proc p ON p.oid=t.tgfoid
WHERE t.tgrelid='public.ad_jobs'::regclass AND t.tgname='record_ad_job';

SELECT r.rolname,has_function_privilege(r.oid,
       'public.quokka_record_ad_job_event()','EXECUTE') AS direct_execute
FROM pg_roles r
WHERE r.rolname IN ('anon','authenticated','service_role','quokka_owner_api',
                   'quokka_owner_api_login','quokka_ad_job_worker',
                   'quokka_ad_job_worker_login')
ORDER BY r.rolname;
COMMIT;
```

기대 결과: 역할 4개 중 LOGIN은 2개이고 모든 역할의 super/createDB/createRole/replication/bypassRLS는 false다. 그룹은 inherit=false, LOGIN은 true다. 각 LOGIN은 대응 그룹 하나에만 속하며 admin_option=false다. 세 테이블 모두 RLS/FORCE=true다. record_ad_job은 한 행이며 활성(tgenabled=O), 함수 owner=postgres, SECURITY DEFINER=true, proconfig는 search_path=pg_catalog여야 한다. 직접 EXECUTE는 7개 역할 모두 false여야 한다.

위 쿼리는 메타데이터 예비 확인이며 추가 컬럼 권한·소유권·함수 경로 전체를 검증하지 않는다. 실제 LOGIN으로 기존 `audit_owner_connection(connection)`과 worker=True 감사를 통과해야 한다. 예상과 다른 결과를 권한 확대로 맞추지 않는다.

### 실제 제한 LOGIN과 trigger의 업무 검증

1. 관리자가 두 LOGIN의 별도 비밀번호를 보안 절차로 설정하고 점주/worker Secret을 분리한다. 비밀번호를 SQL 파일·명령 인자·Git·로그에 넣지 않는다. 아직 실행기를 사용하지 않으면 worker 프로세스를 띄우지 않되, worker 역할 검증은 별도로 수행한다.
2. 각각의 실제 LOGIN으로 인증서·호스트 검증을 켠 연결을 사용한다. 각 연결에서 아래 SQL의 tls=true와 예상 session_user/current_user를 확인한다. 이어 기존 OwnerDatabase의 read-only transaction과 전체 권한 감사를 통과시킨다. 점주는 worker=False, worker는 worker=True로 분리하고 관리 연결로 대체하지 않는다.

```sql
SELECT session_user,current_user,
       (SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()) AS tls;
```

3. 승인된 합성 Auth 사용자 A/B, 각 매장·메뉴·영업 회차, 권한 관계를 관리 절차로 준비한다. 실제 점주 앱에서 A 접수 202 후 A/공동 관리자의 작업·이력 조회에 version=0 이벤트가 정확히 한 건인지 확인한다. 동일 키/입력 200은 작업/이력을 늘리지 않아야 한다. B의 A 매장 조회·접수는 404여야 한다. fixture 생성·membership 부여는 이번 문서 승인이 포함하지 않는다.
4. 별도 승인된 worker 점검에서 기존 `JobWorkerRepository`로 accepted→processing의 version CAS를 수행하고 version=1 이벤트가 작업과 함께 한 번 저장되는지 확인한다. worker에는 HTTP 경로가 없다. stale version·금지 전이·이력 직접 쓰기는 거부돼야 하며, 일반 owner/worker가 이력 trigger를 직접 실행할 수 없어야 한다. 이 검사는 실제 AI 실행을 유발하지 않는다.
5. 권한 회수·실패/취소 rollback·pool 문맥 격리·기존 공개/이미지 역할은 격리 테스트와 동일한 합성 시나리오로 확인한다. 실서비스 데이터로 장애를 주입하지 않는다. 실제 Supabase의 두 제한 LOGIN에서 접수/전이+이력이 성공해야 postgres 소유 trigger의 실제 호환성을 확인했다고 기록할 수 있다.
6. DB 검사 뒤 VM·Gateway 인수와 시간 측정은 [Backend 실행 안내](../../backend/docs/owner-ad-jobs.md)의 절차를 따른다. 성공/오류·검증 환경·SHA·미실행 항목을 구분해 기록하고 Backend/Infra가 확인한 뒤 점주 경로를 활성화한다.

### 실패 시점별 복구와 재개 조건

- **적용 전 충돌/권한 불충분:** 새 점주 경로를 연결하지 않는다. 기존 객체/역할과 Migration 원문을 대조하고 소유자/적용 권한을 재검토한다. IF NOT EXISTS로 채택하거나 기존 역할을 삭제하지 않는다.
- **COMMIT 전 SQL 실패:** 같은 관리 세션에서 ROLLBACK 후 신규 네 역할·함수·테이블·정책의 잔존 여부를 적용 전 기록과 대조한다. 실패 원인을 해결하고 전체 원문의 재실행 가능 여부를 검토한다. 오류 뒤 나머지 구문만 이어 실행하지 않는다.
- **연결 유실로 COMMIT 결과 불명:** 재접속 후 적용 기록과 역할·객체·정책·trigger 전체를 대조해 commit/rollback을 확인한다. 일부 객체가 보이면 성공이나 실패로 단정하지 않는다. 원문을 무조건 재실행하거나 부분 DROP으로 정리하지 않는다.
- **COMMIT 후 Secret 설정/제한 LOGIN 감사 실패:** DB·이력은 보존하고 점주 연결을 보류한다. Secret·TLS·허용 역할/권한을 원문과 비교해 수정한다. 재실행 대신 별도 승인된 전진 Migration 또는 자격증명 수정으로 복구한다. 자격증명 수정·회전은 보안 절차를 따르고 기존 공개 계정은 임의 변경하지 않는다.
- **앱 startup/API/Gateway 검사 실패:** 새 점주 라우팅을 비활성화하고 점주 프로세스만 중단한다. 기존 공개/이미지 프로세스·명령·Secret과 경로를 유지한다. 이미 잘못 교체했다면 적용 전 기록한 공개 앱 SHA·factory·설정으로 복구하고 기존 공개/이미지 회귀를 통과시킨다. 점주 경로를 공개 upstream으로 자동 fallback시키지 않는다.
- **POST 전달 후 응답 유실:** 저장된 작업/이력을 보존하고 동일 사용자·키·입력 재접수 또는 확인된 job ID 조회로 대조한다. 새 키·강제 상태 초기화·processing 재실행으로 우회하지 않는다. 활성화 전후 진행 중 요청은 결과 불명으로 인계한다.

재개는 DB 감사·합성 업무/이력·기존 공개/이미지 회귀·no-store/캐시·로그 보호·예산 측정을 통과하고 Backend/Infra가 대상 SHA와 재개 여부를 확인한 뒤 진행한다. 자동 down Migration·DROP·이력 삭제·RLS 해제는 복구 절차가 아니다. 실제 Supabase 적용 및 VM 실행 증빙은 아직 없으며 로컬 결과와 구분한다.
