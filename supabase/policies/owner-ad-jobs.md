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
