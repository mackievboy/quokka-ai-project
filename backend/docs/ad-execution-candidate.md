# 광고 실행 후보 — 검토 및 재현

이 후보는 [#66](https://github.com/mackievboy/quokka-ai-project/pull/66) 위에 쌓는다. 정식 실행 계약과 운영 채택은 [공통 후보](../../shared/contracts/ad-execution-candidate.md)의 담당자 리뷰를 따른다.

## 구현

- PostgreSQL 영속 큐·전용 제한 executor·전역 admission 한도·원자적 lease/CAS·이력.
- 변경되지 않는 dispatch ID와 스냅샷/원본 해시·채널별 revision/attempt, 불명 결과의 명시적 대조, 안전한 실패 채널만 멱등 재시도.
- 검증된 rendered manifest를 먼저 DB에 저장한 뒤 Backend가 비공개 R2 조건부 PUT 및 인증 GET을 수행. 응답 유실은 같은 키로 확인하며 이전 바이트를 덮어쓰지 않는다.
- Brief 저장 → Image 작업 한 번 접수 → 채널별 회수 → SNS 최종 이미지로 Post 한 번 생성/저장. 모든 현재 채널 저장과 검수 통과 문구·SNS 출처 대조 후에만 확정 참조 전환. 수정 실패·부분 성공·늦은 결과·취소 시 이전 확정본과 자산 보존.

기본 앱·HTTP API·lifespan에 자동 등록하지 않는다. #66의 접수 상태는 그대로다. [LLM/Image HTTP Producer](service-adapters.md)는 별도 내부 어댑터로 구현했다. 검증 패키지·영속 source resolver·서비스 인증/endpoint·쓰기 자격증명 callback·실제 worker 활성화는 여전히 서버에서 준비해야 한다. 원본 registry와 점주 실행 HTTP가 연결됐다는 뜻은 아니다. 이미지 디코딩·프롬프트·Workflow·SNS 게시·랜딩 배포를 Backend에서 중복 구현하지 않는다.

## 내부 조립 예시

아래는 조립 구조이며 존재하지 않는 운영 어댑터나 확정 설정 이름을 안내하지 않는다.

```python
repository = ExecutionRepository(explicit_executor_pool)
# trusted_photo_asset: 서버가 매장 인가/원본 바이트/등록 해시를 확인한 내부 자산
revision = await repository.enqueue(
    store_id, job_id, trusted_photo_asset.id, trusted_photo_asset.sha256,
    explicit_budgets, request_uuid, plan=explicit_workflow_plan, expected_revision=0,
)
async with R2PrivateStore(
    approved_endpoint, private_bucket, scoped_write_credentials,
    max_bytes=approved_asset_limit,
) as storage:
    worker = ExecutionWorker(repository, validated_service_adapter, storage)
    await worker.run_once()  # 별도 worker 프로세스에서 명시적으로 호출
    # 채널 결과 불명: 원래 dispatch_id로 조회. 채널 재시도를 다시 호출하지 않음.
    await worker.reconcile(uncertain_dispatch_id)
    # Image 접수 유실만 원격 조회 가능. LLM Brief/Post unknown에는 적용하지 않음.
    await worker.reconcile_image(job_id, revision)
```

관리자는 엔진 승인 목록과 전역 큐 한도를 명시적으로 공급해야 한다. WorkflowPlan은 engine pin·Brief/Image 접수/Post 시간 예산을 받는다. 원본/스냅샷/엔진 매핑은 enqueue 시 불변 저장하며 LLM 요청에 provenance 칸을 추가하지 않는다. opt-in OwnerRepository의 ad_input_preflight hook은 INSERT 전에 실행하고, 실행 enqueue에서도 다시 검증한다. 기본 #66 factory는 변경하지 않았다.

executor pool은 TLS·대상 환경·`quokka_ad_executor_login`으로 명시적으로 구성해야 한다. 일반 owner 연결이나 service_role fallback을 사용하지 않는다. 시작/종료·운영 scheduler·실제 자격증명 공급은 리뷰 후 별도 실행 환경 변경이다. 호출 예시가 서비스 배포 완료를 의미하지 않는다.

## 검증 명령

기존 Python 3.12 환경에서 실행한다. 추가 패키지 설치가 없다.

```powershell
# backend/에서, 기존 Python 실행기 사용
python -B -m unittest discover -s tests -p test_ad_execution.py -v
# 저장소 루트에서 기존 회귀
python -B backend/scripts/check.py
# 기존 PostgreSQL 바이너리로 새 localhost 전용 임시 TLS DB 생성/검증/종료
python -B backend/scripts/test_ad_execution_postgres.py --bin-dir C:/path/to/postgresql/bin
```

DB 검사기는 #66 및 기존 공개/썸네일 격리 검증을 먼저 실행하고 신규 Migration rollback·전용 계정·동시 claim·복구·버전 참조를 검증한다. .env를 읽지 않으며 공유 DB·GCP·AI·원격 R2·SNS를 호출하지 않는다. R2 요청은 httpx.MockTransport, Producer는 가상 구현이다. 실행 결과는 PR에 최종 기록한다.

2026-12-10 최초 후보에서는 신규 단위/Mock 27개를 포함한 공식 Backend 413개·ComfyUI Mock 7개·pip check가 통과했다. PostgreSQL 17.12 새 localhost TLS cluster에서 기존 공개/썸네일/#66 회귀와 신규 rollback·claim 동시성·재시작 대조·부분 성공/채널 재시도·버전/취소·동시 최종 참조·이력 불변·총예산·권한 drift 검증이 통과했고 서버 종료를 확인했다. Python 본문 구문·문서 상대 링크·git diff --check도 확인했다. 기존 TestClient deprecation 경고는 남아 있다. 실제 Supabase Auth·공유 DB·서비스 인증·LLM/Image·R2/IAM·GPU·배포·SNS는 미검증이다.

## 리뷰 반영 (2026-12-10)

Image·LLM·Frontend 리뷰를 반영했다. 최초 두 dispatch의 단일 Image ID/접수권, revision당 Brief/Post 한 번, DB의 불변 content/issues, synchronous LLM unknown 재호출 차단, Post 시간 예약과 SNS 출처·문구를 포함한 확정 조건을 구현했다. 엔진 승인 pin과 유료 호출 직전 재검사, 파일명/썸네일 출처, 취소 종결 시각/식별자, 안전한 owner_status 내부 투영도 추가했다. 공통 계약은 여전히 리뷰 후보이며 타 담당 소스를 수정하지 않았다.

추가 Migration은 `202612100002_ad_revision_workflow.sql`이며 기존 Migration을 덮어쓰지 않는다. 새 engines/workflows/workflow_events와 executor의 admission version 읽기 권한만 추가한다. 이전 실행에 workflow를 자동 backfill하지 않으므로 운영 중 데이터가 있다면 별도 전환 검토가 필요하다.

리뷰 수정본 검증: Python 3.12.10의 공식 Backend **427개**(실행/저장/리뷰 회귀 41개 포함), ComfyUI Mock **7개**, pip check 통과. PostgreSQL 17.12 localhost TLS에서 두 Migration rollback·동시 단일 Brief/Image 실행권·채널 공유 ID·Post 전 확정 차단·랜딩 재시도 시 문구 보존·Image 응답 유실/재시작 대조·LLM 유실 재호출 차단·held 이전본 보존·취소 증빙·Post 예산 예약·유료 호출 직전 승인 철회·INSERT 전 preflight·점주 내부 조회의 권한/비노출·결과/엔진/이력 불변·기존 계정 격리 및 권한 drift 검증을 통과했고 임시 서버 종료를 확인했다. 실제 외부 연결은 실행하지 않았다.

## 무결성 보류 및 슬롯 해제 (2026-12-10)

Infra의 무결성 오류 고착 리뷰를 반영했다. 종결 rendered manifest가 DB에 저장된 채널의 바이트/MIME/길이/SHA 오류는 명시적 held 사유로 남기고 lease를 해제한다. 원본·기존 객체·manifest·이전 확정본을 보존하며 재생성·덮어쓰기·자동 재시도를 하지 않는다. 원격 응답 유실/HTTP 오류/미확정 종결 증빙은 unknown으로 유지한다. Post는 크기/형식 제한을 호출 전에 검사하고, 이미지 무결성 및 응답 수신 후 결과 검증 오류도 보류한다. 상세 의미는 [단일 계약 후보](../../shared/contracts/ad-execution-candidate.md)를 따른다.

`202612100003_ad_execution_hold_reasons.sql`은 nullable 사유·상태 CHECK와 해당 컬럼의 executor SELECT/UPDATE를 별도 추가한다. 기존 Migration은 수정하지 않는다. Backend/Infra 보안·Frontend 상태 소비자 리뷰 대상이며 공유 환경 적용은 별도다.

Python 3.12.10 공식 Backend **435개**(실행/저장 회귀 **49개** 포함), ComfyUI Mock **7개**, pip check 통과. PostgreSQL 17.12 localhost TLS에서 세 번째 Migration 주입 실패 rollback, 실제 제한 executor, 저장된 manifest로 재시작 대조→손상된 R2 객체 보존/PUT 없음/held, max_active=1에서 다른 매장 실행권 획득, 종결 증빙 없는 unknown 슬롯 유지, 부적합 Post의 호출 없는 보류와 사유 투영을 확인했다. 기존 전체 DB 회귀도 통과했고 임시 서버 종료를 확인했다. R2/LLM/Image는 Mock이며 외부 연결은 실행하지 않았다.

revision 간 조건부 Brief 재사용 및 Image 생성 Post 전용 파생본은 입력/부모 출처·품질 계약 협의 후 연결할 항목이다. 현재 원본을 임의 축소하거나 썸네일로 대체하지 않는다.

## 제한

- enqueue, retry, cancel, status는 신뢰하는 내부 명령이다. owner_status는 검증된 actor의 현재 매장 권한을 별도로 검사하지만 HTTP 경로는 없다. owner HTTP로 바로 노출하지 않는다. 상태 조회를 Frontend에 연결할 때 현재 매장 권한과 허용 필드를 별도로 검증한다.
- source_asset_id/sha는 준비된 서버 자산 연결 경계다. 원본 업로드·실제 자산 인가 registry가 구현됐다고 주장하지 않는다.
- lease 만료·취소·timeout은 원격 종료 증빙이 아니다. unknown 슬롯은 대조 전 해제하지 않는다. 장애 시 전체 처리량이 멈출 수 있는 보수적 후보이며 운영 정책 리뷰 대상이다.
- 길이 preflight는 보수적 코드포인트 상한이며 #54의 정확한 화면 글자/emoji 규칙·전체 메뉴 의미는 후속 합의다. 모든 검수 이슈는 우선 held다.
- /brief·Image·/post HTTP 어댑터와 기존 Producer 경계 연결은 [별도 구현](service-adapters.md)을 참조한다. 승인된 검증 패키지·source resolver·실제 환경 연결, 썸네일 공개 전환, 전체 광고 목록·수정/재시도 HTTP, SNS·랜딩, 비용 정산은 후속이다.
