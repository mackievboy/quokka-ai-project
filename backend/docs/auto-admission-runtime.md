# 접수 작업의 실행 등록 runtime 연결

기준: main `2487765`. Backend 내부 조립 함수이며 HTTP·LLM·Image 계약이나 Migration을 추가하지 않는다.

## 연결 지점

현재 `auto_worker_v6z6.create_runtime()`은 등록된 단일 binding의 native profile을 열고 처리한다.
`public.ad_jobs`의 `accepted` 행만 있는 상태에서는 이 factory를 켜도 실행 등록이 만들어지지 않는다.
native profile을 여는 것보다 먼저 접수→실행 등록 단계가 필요하다.

`app.services.ad_auto_admission_runtime`은 기존 SQL coordinator를 세 전용 풀에 연결한다.

- `executor`: `quokka_ad_executor_login`. 기존 `V6ExecutionRepository`의 정확한 권한 감사를 사용한다.
- `source_reader`: `quokka_owner_source_reader`. 완료·미폐기 JPEG와 해당 작업의 불변 바인딩을 매장·작업 문맥으로 읽는다.
- `cost`: `quokka_auto_cost_login`. 기존 승인 정책에 대한 영속 예약 함수만 사용하며 승인 정책을 생성·수정하지 않는다.
- `store_id`: 필수. 후보 SQL에서 해당 매장으로 제한한다.
- `job_id`: 선택. 기존 접수 한 건을 재개할 때 지정하면 다른 작업을 조회·등록하지 않는다.
- `policy_id`, `budgets`, `plan`: 운영자가 승인한 기존 값으로 공급한다. 코드에 시험 한도나 매장 ID를 하드코딩하지 않는다.

세 풀은 서로 달라야 하며 각 설정은 검증용 CA를 포함한다. 최종 접속은 기존 TLS·호스트명 검증을 그대로 사용한다.
설정과 DSN은 서버의 비공개 설정에서 공급하며 앱 JWT나 HTTP 입력으로 만들지 않는다.

## 상위 factory에서 사용하는 방법

```python
from app.services.ad_auto_admission_runtime import (
    AdmissionRuntimeSettings, open_admission_runtime,
)

settings = AdmissionRuntimeSettings(
    executor=executor_db_settings,
    source_reader=source_db_settings,
    cost=cost_db_settings,
    store_id=approved_store_id,
    job_id=existing_accepted_job_id,
    policy_id=approved_cost_policy_id,
    budgets=approved_budgets,
    plan=approved_workflow_plan,
)

async with open_admission_runtime(settings, enabled=explicit_enabled) as coordinator:
    if coordinator is not None:
        result = await coordinator.register_pending()
        # 실제 DB의 등록 결과를 조회한 뒤 같은 binding으로 native runtime을 조립한다.
        # 또는 등록 전부터 열릴 수 있는 상위 runtime에서
        # AutoWorkerRunner(..., coordinator=coordinator)에 전달한다.
```

`enabled=False`이면 `None`을 반환하며 DB·설정 파일·외부 서비스를 읽지 않는다.
활성화된 context 진입은 세 계정의 권한만 감사한다. 실제 등록은 `register_pending()`을 호출할 때 수행한다.
인증서·로그인·스키마·권한 감사가 실패하면 coordinator를 호출자에게 내주지 않고 풀을 정리한다.

기존 pool을 상위 factory가 이미 소유한다면 `assemble_admission_coordinator(settings, executor_pool, source_pool, cost_pool)`을 사용한다.
이 함수는 풀을 열거나 권한 감사를 대신하지 않으므로, 호출자가 기존 startup 감사와 풀 수명주기를 유지해야 한다.

## 보존하는 실행 경계

접수 재시도나 새 작업 생성은 필요하지 않다. 동일 `(job_id, revision)`의 결정적 요청 키, 영속 비용 예약,
등록 충돌 시 전체 입력 대조는 기존 coordinator를 그대로 사용한다. 등록된 작업은 후보 SQL에서 제외된다.
실패·응답 유실 시 예약을 임의 환불하거나 새 작업으로 대체하지 않는다.

이 모듈은 **등록 단계만 연결**한다. LLM·Image·R2 클라이언트를 만들거나 생성·게시하지 않는다.
상위 factory가 등록 결과에서 binding·Image 작업 ID·출력 객체 키를 읽어 해당 작업의 profile과 권한을 연결해야 한다.
다른 작업의 profile·permit·원본 ID를 재사용해서는 안 된다.

실제 가동 전에는 다음을 확인한다.

1. 기존 Migration 001~003 및 `202612170004_auto_worker_cost_reservations.sql` 실제 적용 여부.
2. 별도 executor/source/cost 자격증명·CA와 기존 엔진 승인·큐 상한.
3. 시험 매장·실행 기간·생성 횟수·총비용·통화·건당 예약액이 정해진 승인 정책.
4. 같은 작업의 Image 서비스·intake/permit·원본 GET·결과 8개 객체 권한과 LLM 서비스 인증.
5. 등록 전 단계와 등록된 binding의 생성 단계가 연결된 상위 runtime 및 명시적 실행 설정.

`ad-observer`의 인계 신호 기록은 이 coordinator 또는 실제 생성 워커의 실행을 대신하지 않는다.

## 검증

```text
python -B -m unittest discover -s tests -p test_ad_auto_admission_runtime.py -v
python scripts/test_ad_auto_safety_postgres.py --bin-dir <PostgreSQL bin>
```

첫 명령은 `backend/`에서 실행한다. 두 번째는 localhost 전용 임시 TLS PostgreSQL을 만들고 종료한다.
공유 DB 적용·실제 작업 등록·모델 호출·Image 생성·SNS 게시 검증과 구분한다.

확인한 결과(2026-12-18, main 2487765 기준):

- Linux Python 3.12 네트워크 차단 CPU 컨테이너: Backend 810건·ComfyUI Mock 7건·의존성 검사 통과.
- 새 runtime·범위 제한 회귀 14건 포함. 기존 후보 순회·동시 등록·비용 예약 검사를 유지했다.
- 임시 localhost TLS PostgreSQL: 신규 runtime의 실제 세 제한 계정 연결·감사, 작업 등록 1건·예약 1건,
  재시작 후 중복 없음, 선택하지 않은 작업 미등록, 미승인 정책의 등록·예약 0건 확인.
- Windows 전체 검사에는 기존 main에서도 재현되는 private-file 권한 관련 실패가 있어 Linux 결과와 구분했다.

공유 VM 읽기 전용 점검에서는 비용 스키마·전용 LOGIN과 Image 18443 TCP 리스너가 없는 것을 확인했다.
이는 이 변경의 구현 완료와 실제 생성 환경의 기동 완료가 다름을 의미한다.

## 제출과 회수의 독립 검증

신규 Image 제출은 permit·open.json·nonce·submit_until과 인증된 readyz의
접수 개방 검증을 유지한다. Image가 수락 직후 추가 POST를 닫아도 기존
open.json·nonce·permit 증빙은 회수 종료까지 보존해야 한다.

channel/post는 동일 바인딩·scope·runtime pin·회수 permit 유효기간을 검증하며,
submit_until이나 신규 접수용 readyz/launcher 상태를 다시 요구하지 않는다.
상태·자산 GET 응답의 기존 바인딩·runtime·receipt·바이트 검증은 유지한다.
원본·승인 철회와 회수 permit 만료는 계속 차단한다. Image wire 계약은 바꾸지 않는다.

제출 응답 유실은 unknown을 보존하고 기존 `reconcile-image` 또는
`reconcile-channel`로 동일 Image job의 GET 결과를 대조한다. 자동 신규 POST나
재생성으로 바꾸지 않으며, 자동 selector가 unknown을 새 제출 후보로 재접수하지 않는다.
회수용 readyz 우회는 신규 제출 권한을 부여하지 않는다.

지정 작업의 `run_once_for(binding, stage_kind='channel' 또는 'post')`도 같은 회수
검증을 적용한다. `stage_kind` 생략 시 기본값은 기존대로 image이므로 제출 마감 이후
실행은 거부한다. 내부 permit 검증은 단계 인자를 필수로 받아 전달 누락을 차단한다.
