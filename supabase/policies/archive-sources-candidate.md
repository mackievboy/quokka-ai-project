# Archive 입력 registry 권한·적용 검토

정책 원본은 [신규 Migration](../migrations/202612110001_archive_sources.sql) 하나다. 별도 정책 적용 사본을 만들지 않는다. [Backend 조립 문서](../../backend/docs/archive-source-candidate.md)를 함께 검토한다.

- 목적: #66 실제 작업에 승인된 비공개 JPEG·fixture·고정 Image ID를 연결하고 원접수자의 현재 권한과 철회를 재검사한다.
- 의존성: 기존 공개 조회, 대표 이미지, #66 `202612080001_owner_ad_jobs.sql`. #69 실행 Migration·#73 SNS Migration은 필요하지 않다. 신규 파일 순번은 기존 12/10 Migration을 수정하지 않는다.
- 영향: 신규 `archive_source` 스키마/두 테이블/불변 trigger, registrar와 reader의 그룹·LOGIN 각 1개, 기존 public의 stores/memberships/ad_jobs에 신규 역할 한정 SELECT grants·정책. 기존 owner/executor/public/Supabase 역할에는 권한을 추가하지 않는다. 기존 public 테이블에 영구 trigger를 추가하지 않는다.
- 일반 owner·worker·anon·authenticated·service_role에는 스키마 접근을 부여하지 않는다. NOINHERIT 그룹·제한 LOGIN·row_security·FORCE RLS·컬럼 grants를 실제 로그인으로 검증한다. default_transaction_read_only는 registrar도 on이며 등록 transaction만 명시적으로 read-write다.
- registrar는 관리 프로세스 전용이다. 사용자가 arbitrary actor를 지정할 수 있는 공개 API·SQL 계정이 아니다. membership나 Auth 사용자, 기존 업무 테이블을 변경하는 권한이 없다. actor는 기존 작업의 created_by이자 현재 활성 관리자여야 한다. reader는 등록·수정·철회할 수 없다.
- 엔진의 형식 검사만으로 승인하지 않는다. Backend 등록·조회 서비스는 서버가 별도로 공급한 매장별 승인 version/SHA 목록을 필수로 받고, 등록 write transaction 안에서도 실제 작업 매장과 대조한다. 목록은 등록 인자에서 추론하지 않는다. 미승인 pin은 asset/binding INSERT 전에 거부한다. 이번 수정은 DB 역할·정책이나 공통 엔진 계약을 변경하지 않는다.
- 담당자 UUID는 지정 사실의 보존용이다. 이 값만으로 접수권을 부여하지 않으며 실제 Image 접수의 단일 담당자 통제는 별도 승인 경로로 남는다.
- 원본과 바인딩은 수정/삭제를 금지하고 revoked_at을 한 번만 설정한다. 보존 기간·최종 삭제 정책은 확정하지 않았다. 정책 합의 없이 영구 보존이나 자동 정리를 운영에 적용하지 않는다.
- 모든 변경은 하나의 transaction이다. 적용 실패는 rollback하며 재적용은 충돌로 실패한다. 일부 객체가 있으면 임의 채택/덮어쓰기하지 않는다. shared/운영 적용은 별도 검토·승인·TLS·Secret 공급 후 진행한다.
- 적용 후 문제 발생 시 신규 등록/조회를 비활성화하고 기존 public/owner 서비스를 유지한다. 등록 데이터가 있으면 DROP을 자동 복구로 사용하지 않는다. 역할 자격증명 회수·데이터 보존·복구는 별도 승인한다.
- 관련 리뷰: Backend(권한/무결성), Image(원본 디코더·release facts 매핑), Infra(private blob 공급/TLS/제한 LOGIN), Frontend(시험 데이터 추가 후 기존 공개 조회 비노출). 공통 ERD/SECURITY의 공식 변경은 별도 협의이며 본 후보는 해당 파일을 수정하지 않는다.

## 영속 접수권 후속 Migration

정책 원본은 [202612110003_archive_dispatch.sql](../migrations/202612110003_archive_dispatch.sql)이다. 입력 registry 다음에 적용하며 기존 Migration·public 테이블·기존 역할의 grants/정책은 변경하지 않는다. 신규 `archive_dispatch` 스키마의 approvals/consumptions와 불변 trigger, approver/dispatcher 그룹·LOGIN 각 1개만 추가한다. 비밀번호는 NULL이며 실행 계정 공급·공유 환경 적용은 별도 승인 대상이다.

두 테이블은 ENABLE/FORCE RLS이고 사용자 정책·직접 테이블 grants가 없다. postgres 소유 SECURITY DEFINER 함수가 의도된 시스템 권한으로 명시적인 원접수자/매장/membership/원본/담당자/고정 ID/제출 지문을 검사한다. 이 함수의 postgres 권한을 일반 사용자 RLS 검증으로 해석하지 않는다. search_path는 pg_catalog로 고정하며 동적 SQL과 사용자 경로를 사용하지 않는다. 내부 lock_input은 두 실행 역할과 PUBLIC 모두 실행할 수 없다. approve는 approver만, consume은 dispatcher만 호출한다. 일반 owner/worker/reader/registrar/anon/authenticated/service_role에는 신규 스키마 권한을 부여하지 않는다.

승인 발급 정책은 Backend에서 명시적으로 주입하고 시스템 pool은 관리 조립에만 공급한다. 접수 담당자 UUID 보관만으로 승인되지 않는다. 소비는 관련 원본/인가 행에 SHARE lock을 잡고 승인 행을 FOR UPDATE로 잠근 뒤 고정 Image ID PK에 한 행을 추가한다. 이 커밋 이후에는 소비를 삭제/갱신하거나 lease 만료로 되돌릴 수 없다. 원격 I/O는 잠금 밖에서 수행하며 커밋 응답이 유실되면 동일 ID 조회만 허용한다. 새 ID 재발급이나 실제 Image/R2 전송은 이 Migration이 허가하지 않는다.

적용 실패는 역할·스키마를 포함해 rollback한다. 데이터가 생긴 이후 자동 DROP/역 Migration은 제공하지 않는다. 문제 발생 시 신규 승인·소비 조립을 중지하고 이력을 보존한다. 자격증명 회수·데이터 보관/삭제·공통 ERD/SECURITY 반영은 관련 리뷰 후 별도 진행한다.
