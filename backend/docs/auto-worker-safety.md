# 자동 워커 등록·원본 조회·비용 예약 보완

기준: PR #113 → #115 → #116 `c0eff218` → 이 보완. 공용 계약과 다른 서비스 코드는 변경하지 않는다.
실행 factory·Image permit·R2 발급기·실제 정책 승인은 이 변경으로 활성화되지 않는다.

## 후보 순회

`SQLAdmissionSourceProvider`는 마지막으로 검사한 작업 UUID 이후부터 읽는다.
원본 미완료·정책 거절 작업도 커서를 전진시킨다. 끝에서는 처음으로 돌아가므로
뒤의 정상 작업, 나중에 업로드가 완료된 작업, 작은 UUID로 신규 등록된 작업도 다시 조회한다.
한 호출의 조회는 최대 2페이지이며 행 수 상한은 기존과 같다. 커서는 배타적 claim이 아니고
프로세스 재시작 시 처음부터 재개해도 기존 DB 멱등 등록으로 중복을 방지한다.

## source-reader 범위와 전환

후속 Migration `202612170003_source_reader_job_scope.sql`은 기존 SELECT 컬럼을 늘리지 않고
보조 테이블의 `USING(true)`를 제거하고, 사용하지 않는 binding `created_by`·`created_at` 조회 권한도 회수한다.
`SourceReaderDatabase.transaction(store_id=...,job_id=...)`는
UUID를 검증하고 읽기 전용 트랜잭션 안에서 `quokka.source_store_id`·`quokka.source_job_id`를 설정한다.
컨텍스트가 없으면 조회는 0행이다. 작업 생성자의 현재 유효 멤버십과 삭제되지 않은 매장,
완료·미폐기 원본 및 해당 작업의 불변 binding을 계속 검증한다. 풀 반환 시 설정은 초기화된다.

이 설정은 비공개 시스템 reader의 조회 범위이며 사용자 인증을 대체하지 않는다.
해당 자격증명 보유자는 다른 작업 컨텍스트를 설정할 수 있으므로 점주·클라이언트에 공급하지 않는다.
UUID를 아는 사실만으로 점주 HTTP 인가를 허용하지 않는다.

Infra는 #115 적용 후 이 Migration과 보완 런타임을 함께 전환한다. 구 reader는 새 정책에서
컨텍스트가 없어 거절되므로 중간 실패 시 실행을 닫는다. 구 바이너리 복구만으로 정책을 넓히지 않는다.
기존 원본·작업·결과는 보존한다. 공유 DB 적용 이력과 다른 진행 중 Migration 번호는 적용 직전 재확인한다.

## 영속 비용 예약

Migration `202612170004_auto_worker_cost_reservations.sql`은 빈 정책·예약 저장소만 만든다.
실제 매장·기간·횟수·금액·통화·Budgets·WorkflowPlan은 생성하거나 승인하지 않는다.
정책은 기본 `approved=false`이며 지정 매장과 유효 기간, 실행 설정이 일치해야 예약 가능하다.

- `SQLExecutionPolicyProvider(pool, policy_id, budgets=..., plan=...)`를 coordinator의 `policy_provider`에 연결한다.
- `AUTO_COST_DATABASE_URL`은 별도 `quokka_auto_cost_login` DSN이다. CA·TLS는 기존 DB 설정을 따른다.
- LOGIN은 정책 테이블 SELECT/UPDATE나 예약 테이블 직접 INSERT/DELETE 권한이 없다.
  `reserve`·`request_release` 함수만 실행한다. 각 트랜잭션에서 역할·grant·함수 소유자·search_path를 감사한다.
- 함수 소유자는 LOGIN 불가·NOBYPASSRLS인 별도 역할이다. 비용 테이블에만 명시적 RLS와 권한을 갖는다.
  일반 점주 요청에 이 계정을 사용하지 않는다. 정책 승인·수정은 신뢰된 운영 경로에서 별도 수행한다.
- 정책 행 잠금과 `(job_id,revision)` PK·결정적 예약 키로 프로세스가 달라도 한 번만 예약한다.
  기존 예약과 입력 원문 지문·매장·정책·설정·통화·예약액이 달라지면 차단한다.
- 실행 횟수와 정수 통화 최소 단위의 예약액 합계가 상한을 넘지 않도록 같은 트랜잭션에서 검사한다.
  통화·단가·설정·상한 등 정책 핵심값과 예약 원문은 불변이다. 새 승인은 새 정책으로 관리한다.
- 실패·응답 유실·프로세스 재시작 후에도 기존 예약과 합계가 남는다.
  release 요청은 기록만 하고 한도를 반환하지 않는다. 동일 작업·입력의 재시도는 기존 예약을 재사용한다.
  다른 작업에 한도를 재배분하려면 실제 전송·실행 여부를 운영자가 대조하고 별도 승인해야 한다.

`max_cost_minor`·`per_execution_cost_minor`는 승인된 실행 비용 상한의 **예약 장부**다.
외부 서비스의 실제 청구액을 측정하거나 제한하는 기능은 아니다. 승인된 건당 상한이 실제
LLM/Image 호출 설정·서비스 비용 제한과 일치하는지는 factory·서비스 담당자와 검증해야 한다.
실제 시험 매장(닭강정), 기간·횟수·총비용이 미정인 동안은 정책을 공급하지 않고 실행을 닫는다.

## 검증

`python -m unittest discover -s backend/tests -p test_ad_auto_safety.py -v`

`python backend/scripts/test_ad_auto_safety_postgres.py --bin-dir <portable PostgreSQL bin>`

두 번째 명령은 localhost 전용 임시 TLS PostgreSQL에서 기존 회귀, 정책·계정 Migration 롤백,
source-reader 범위, 별도 풀·독립 OS 프로세스·재시작의 멱등 예약, 횟수·금액 동시 상한,
과도한 grant 거절과 정책 거절을 검증한다. 공유 DB·실제 R2·모델·SNS 호출은 없다.
