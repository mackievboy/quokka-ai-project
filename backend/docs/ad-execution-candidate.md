# 광고 실행 후보 — 검토 및 재현

이 후보는 [#66](https://github.com/mackievboy/quokka-ai-project/pull/66) 위에 쌓는다. 정식 실행 계약과 운영 채택은 [공통 후보](../../shared/contracts/ad-execution-candidate.md)의 담당자 리뷰를 따른다.

## 구현

- PostgreSQL 영속 큐·전용 제한 executor·전역 admission 한도·원자적 lease/CAS·이력.
- 변경되지 않는 dispatch ID와 스냅샷/원본 해시·채널별 revision/attempt, 불명 결과의 명시적 대조, 안전한 실패 채널만 멱등 재시도.
- 검증된 rendered manifest를 먼저 DB에 저장한 뒤 Backend가 비공개 R2 조건부 PUT 및 인증 GET을 수행. 응답 유실은 같은 키로 확인하며 이전 바이트를 덮어쓰지 않는다.
- 모든 현재 채널 저장 확인 후에만 확정 참조 전환. 수정 실패·부분 성공·늦은 결과·취소 시 이전 확정본과 자산 보존.

기본 앱·HTTP API·lifespan에 자동 등록하지 않는다. #66의 접수 상태는 그대로다. 실제 Producer(LLM/Image 호출·서비스 인증·원본 registry)와 쓰기 자격증명 callback은 아직 연결하지 않았다. pipeline은 그 경계를 주입받는 실행 로직이다. 이미지 디코딩·프롬프트·Workflow·SNS 게시·랜딩 배포를 Backend에서 중복 구현하지 않는다.

## 내부 조립 예시

아래는 조립 구조이며 존재하지 않는 운영 어댑터나 확정 설정 이름을 안내하지 않는다.

```python
repository = ExecutionRepository(explicit_executor_pool)
# trusted_photo_asset: 서버가 매장 인가/원본 바이트/등록 해시를 확인한 내부 자산
revision = await repository.enqueue(
    store_id, job_id, trusted_photo_asset.id, trusted_photo_asset.sha256,
    explicit_budgets, request_uuid, expected_revision=0,
)
async with R2PrivateStore(
    approved_endpoint, private_bucket, scoped_write_credentials,
    max_bytes=approved_asset_limit,
) as storage:
    worker = ExecutionWorker(repository, validated_service_adapter, storage)
    await worker.run_once()  # 별도 worker 프로세스에서 명시적으로 호출
    # 결과 불명: 원래 dispatch_id로 대조. render를 호출하지 않음.
    await worker.reconcile(uncertain_dispatch_id)
```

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

2026-12-10, 기존 Python 3.12.10 환경에서 신규 단위/Mock 27개를 포함한 공식 Backend 413개·ComfyUI Mock 7개·pip check가 통과했다. PostgreSQL 17.12 새 localhost TLS cluster에서 기존 공개/썸네일/#66 회귀와 신규 rollback·claim 동시성·재시작 대조·부분 성공/채널 재시도·버전/취소·동시 최종 참조·이력 불변·총예산·권한 drift 검증이 통과했고 서버 종료를 확인했다. Python 본문 구문·문서 상대 링크·git diff --check도 확인했다. 기존 TestClient deprecation 경고는 남아 있다. 실제 Supabase Auth·공유 DB·서비스 인증·LLM/Image·R2/IAM·GPU·배포·SNS는 미검증이다.

## 제한

- enqueuing, retry, cancel, status는 신뢰하는 내부 명령이다. owner HTTP로 바로 노출하지 않는다. 상태 조회를 Frontend에 연결할 때 현재 매장 권한과 허용 필드를 별도로 검증한다.
- source_asset_id/sha는 준비된 서버 자산 연결 경계다. 원본 업로드·실제 자산 인가 registry가 구현됐다고 주장하지 않는다.
- lease 만료·취소·timeout은 원격 종료 증빙이 아니다. unknown 슬롯은 대조 전 해제하지 않는다. 장애 시 전체 처리량이 멈출 수 있는 보수적 후보이며 운영 정책 리뷰 대상이다.
- 이번 후보는 실행/저장 안전성에 집중한다. actual /brief·Image·/post 어댑터, 썸네일 공개 전환, 전체 광고 목록·수정/재시도 HTTP, SNS·랜딩, 비용 정산은 후속이다.
