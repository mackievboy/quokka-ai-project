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
