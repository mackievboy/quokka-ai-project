# 광고 실행 Migration 검토 안내

`202612100001_ad_execution_candidate.sql`은 **미적용 Draft 후보**다. #66의 `202612080001_owner_ad_jobs.sql` 뒤에 적용한다. 공유/운영 DB 적용·계정/Secret 생성·서버 배포는 이번 PR 생성 승인에 포함되지 않는다.

## 변경과 보안

- 새 `ad_execution` schema에 control, heads, runs, attempts, events를 추가한다. 원본 바이트·사업자 정보·JWT·자격증명은 저장하지 않는다.
- 전용 NOLOGIN 그룹 및 PASSWORD NULL LOGIN을 만든다. 모든 새 테이블에 ENABLE/FORCE RLS. executor는 시스템 작업 전용이며 사용자 요청에 공급하지 않는다.
- executor는 #66 작업/현재 membership과 삭제 상태만 읽고 기존 테이블을 변경할 수 없다. 새 컬럼별 SELECT/INSERT/UPDATE만 허용하며 DELETE·TRUNCATE·테이블 SELECT·role/DDL·history 쓰기는 허용하지 않는다.
- 이벤트 append trigger만 좁은 SECURITY DEFINER이며 고정 SQL과 pg_catalog search_path를 사용한다. 직접 EXECUTE는 회수한다. 이벤트 수정·삭제를 거부한다. 일반 작업 함수에는 definer 권한을 부여하지 않는다.
- 기존 owner/worker/public/image 계정은 새 schema 사용·테이블 조회 권한이 없다. 기존 읽기/접수 감사와 JSON은 유지한다. 실제 Supabase 기본 grants·role 상속·객체 소유권은 적용 전 재검사한다.
- Backend는 각 짧은 transaction에서 실제 LOGIN/상속/권한/컬럼/강제 RLS를 검사하고 drift면 중단한다. executor가 공급한 actor ID를 사용자 인증으로 간주하지 않는다. 이 역할은 모든 실행 작업을 볼 수 있는 별도 시스템 권한이다.

## 적용·복구 후보

1. #66 기준과 신규 Migration의 rollback·기존 데이터 호환을 격리 DB에서 검증한다. 현재 기존 ad_jobs는 자동 실행하거나 수정하지 않는다.
2. Infra/Backend 보안 리뷰 후 지정 환경에 별도 적용 승인. 대상 DB·TLS·관리 주체·기존 계정과 소유권을 확인한다.
3. 관리자만 control 한도와 제한 LOGIN의 Secret을 공급한다. control 행이 없으면 fail closed. Migration에 환경 기본 수치나 실제 비밀값을 넣지 않는다.
4. 실패 시 한 transaction 전체 rollback. 성공 후 실제 역할로 기존 공개·점주 격리와 새 executor 감사/차단을 검증한다. 자동 다운 Migration으로 이력을 지우지 않는다.
5. 운영 중단이 필요하면 scheduler를 멈추고 executor 자격증명 사용을 통제한다. 실행 중/unknown 원격 작업을 임의로 cancelled 처리하지 않는다. 임시 생성물 정리·보관 기간·삭제/탈퇴 복구는 별도 정책이다. 이 문서는 실행 지시가 아니다.

임시 localhost 검증은 `backend/scripts/test_ad_execution_postgres.py`다. 새 cluster·가상 로그인·Mock R2/Producer만 쓰고 종료한다. 원격 Supabase 권한 호환을 입증하는 결과와 구분한다.

## PR #69 리뷰 후속 Migration

`202612100002_ad_revision_workflow.sql`을 첫 실행 Migration 다음에 별도 추가했다. engines의 승인 pin, workflows의 revision 공통 Brief/Image/Post 실행권·불변 원본/엔진 연결·content/issues·Post SNS 출처와 workflow_events를 관리한다. 모든 새 테이블 FORCE RLS·최소 컬럼 grants·append-only 이벤트를 적용한다. 관리자만 엔진 승인 목록을 변경할 수 있다. 기존 executor만 접수 version을 추가로 읽는다.

Brief/Post를 한 번 저장하면 관리자 직접 UPDATE도 trigger가 원문 변경을 거부한다. Image ID·부모·revision·engine pin·준비 입력·단계별 예산도 불변이다. workflow 이벤트의 좁은 definer append 외에는 권한 상승 경로를 추가하지 않았다. 기존 일반 owner/worker/public 계정의 grants는 유지한다.

기존 실행에 대한 자동 workflow backfill과 원격 작업 재접수는 하지 않는다. 이전 후보 DB가 있다면 old run이 실행/확정 조회에 노출되는 범위를 별도로 대조한 뒤 전환한다. 두 Migration 모두 주입 실패 전체 rollback, 제한 LOGIN·불변 결과/엔진·이력·동시 실행·권한 철회/확대 차단을 격리 localhost에서 검증한다. 공유 DB 적용 승인은 별도다.

추가 `202612100003_ad_execution_hold_reasons.sql`은 두 실행 테이블에 nullable 사유와 held/allowlist CHECK를 더하며 기존 executor에 사유 컬럼 SELECT/UPDATE만 부여한다. 새 역할·definer·공개 경로는 없다. 기존 행 NULL을 유지하고 기존 Migration/결과를 덮어쓰지 않는다. 적용 전 worker 실행을 멈추고 세 번째 Migration과 코드의 정확한 권한 감사를 함께 전환해야 한다. 구버전/신버전 감사는 컬럼 grants가 맞지 않으면 fail closed한다. 공유 환경의 실행 중/unknown 작업 보존·전환·중단은 Infra와 별도 검토/승인한다.

세 번째 Migration도 주입 실패 rollback과 제한 LOGIN 재검증을 포함한다. max_active=1에서 종결 manifest를 저장한 뒤 R2 GET 해시가 틀린 작업은 객체를 보존한 held로 전환되고 다른 매장의 Brief 실행권을 얻는다. 반대로 종결 증빙 없는 unknown은 슬롯을 계속 차지한다. Post 입력 사전 보류의 lease 해제·사유 저장과 점주 투영도 localhost/Mock으로 검증한다. 원격 R2/IAM 동작을 검증했다는 의미는 아니다.
