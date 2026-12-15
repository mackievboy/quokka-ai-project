# Image 후보 runtime pin 적용·권한 검토

정책 원본은 [202612110004_image_runtime_candidate.sql](../migrations/202612110004_image_runtime_candidate.sql)이다. Backend 조립·지문 의미와 검증은 [후보 연동 문서](../../backend/docs/image-candidate-integration.md)를 참조한다. 실제 공유 환경에 적용하지 않았다.

- 목적/소비자: #69 Backend 후보 client가 같은 작업/revision의 승인 origin·scope·전체 binding·엔진/런타임·attempt를 재시작 후에도 유지하도록 한다. HTTP 응답이나 owner 입력으로 승인 값을 만들지 않는다.
- 영향: ad_execution.image_runtime_pins 신규 테이블과 불변 trigger만 추가한다. 기존 public 업무 테이블/정책/trigger를 수정하지 않는다. owner/기존 intake worker/Supabase 공개 역할에 새 권한을 주지 않는다.
- 기존 executor에는 job_id/revision/pin_hash/pin의 SELECT/INSERT만 준다. 시스템 역할은 원래 매장 전반의 실행 권한을 갖는 전용 역할이다. 해당 RLS 정책의 true를 점주 인가로 해석하지 않는다. 신뢰하는 조립과 기존 source/worker 인가가 별도로 필요하다.
- 신규 테이블은 ENABLE/FORCE RLS이고 UPDATE/DELETE는 권한과 immutable trigger로 차단한다. Backend transaction 감사는 예상치 못한 grants/상속/소유권·BYPASSRLS·RLS 해제를 거부한다.
- 등록 전 actual workflow의 source/engine/Image binding을 대조한다. 커밋 이후 exact JSON/hash를 비교하며 변경된 pin으로 같은 작업을 재사용하지 않는다. 외부 I/O 동안 DB transaction을 유지하지 않는다. callback 실패·커밋 응답 유실 시 HTTP로 진행하지 않는다.
- 적용 순서: #69 실행/revision/hold-reason 이후. 구버전 executor는 신규 grants에서 감사 실패할 수 있으므로 새 Backend binary와 적용 순서를 담당자와 조율한다. 적용 실패는 한 transaction으로 rollback한다.
- 등록 데이터가 있으면 DROP·행 삭제·pin 재작성으로 복구하지 않는다. 신규 접수를 멈추고 기존 후보 endpoint/pin으로 조회한다. 승인 철회·보존/삭제 정책·실제 shared/운영 적용은 별도 진행한다.
- 이미 알려진 #69/#73/#78 번호 충돌은 이번 파일로 정리하지 않는다. 전체 Migration 번호·환경 이력을 적용 전에 다시 확인한다.
- 검증: 새 localhost TLS DB의 실제 executor·기존 owner/worker 역할로 감사/RLS/원문 meta 복원·pin 고정/충돌/불변성·권한 drift를 검사한다. 이는 원격 Image/GPU·공유 DB·실제 생성 시험이 아니다.
