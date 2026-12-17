# v6z6 native 단건 실행 후보

`app.services.v6z6_native_config:create_runtime`는 승인된 private profile 한 개에서
고정된 Backend job/revision/Image ID를 읽는다. import만으로 연결하거나 작업을 등록하지
않는다. 프로필 및 참조 JSON·토큰·DSN 파일은 실행 UID가 소유하는 일반 파일, 권한
`0600`, 절대 경로여야 한다. 인증 값은 Git·명령행·로그에 넣지 않는다.

## Profile 입력

필수 최상위 필드(추가 필드 거절):

- `actor_id`, `binding_file`, `snapshot_file`, `submission_file`, `photo_asset_file`,
  `approval_file`: 승인된 원본과 고정 작업 ID. `submission_file`에는 Image HTTP의
  `binding/snapshot/prepared/job/photo_base64`가 들어간다. 점주 입력값은 여기서
  공급받으며 코드에는 매장명·가격·장소·날짜·시간을 넣지 않는다.
- `executor_dsn_file`, `executor_ca_file`: 기존 제한 executor login. 기존
  `V6ExecutionRepository`의 역할·권한 감사가 적용된다.
- `current_dsn_file`, `current_ca_file`, `current_read_login`: **별도로 승인된**
  현재 매장·메뉴·영업 세션 읽기 login. 시작 시 RLS 및 필요한 SELECT·쓰기 권한
  부재를 감사한다. 기존 owner/executor 권한이 부족하면 실패하며 이 코드가 권한을
  생성하거나 확대하지 않는다.
- `intake_manifest_file`, `intake_sha256`: 공식 wheel 모듈과 바이트를 대조한다.
- `llm`: `origin`, `ca_file`, `token_file`, `token_expires_at`.
- `image`: 위 4개 필드에 `scope`, `http_sha256`, `worker_sha256` 추가.
- `r2`: `endpoint`, `bucket`, `issuer`. 자동 발급은 개발 결과 버킷
  `quokka-dev-ad-results`에서 사용한다. `issuer`에는 내부 HTTPS `origin`(예:
  `https://r2-issuer:8443`), 발급기 CA의 `ca_file`, 작업 발급 전용 Bearer의
  `token_file`, 시간대가 포함된 `token_expires_at`을 지정한다.
  기존 단건 프로필은 `issuer` 대신 `credentials_dir`과
  `sha256(object_key).json` 파일을 계속 사용할 수 있다.
- `limits`: `max_width`, `max_height`, `max_pixels`.
- `registration`: 기본값 `null`. 등록을 승인할 때만 `budgets`, `plan`,
  `request_key`가 있는 private 객체와 명령의 `--allow-register`를 함께 사용한다.

`approval_file`은 기존 RC2 private 승인 필드 `store_id`, `image_job_id`,
`scope`, `runtime_sha256`, `photo_sha256`, `owner_sha256`,
`allow_purchased_credits`, `expires_at`을 고정 binding과 대조한다. 저장 Brief를
사용할 때는 `brief_body_sha256` 또는 `brief_sha256`이 **실제 Brief 원문 바이트**의
SHA-256과 일치해야 한다. 승인 파일의 실제
발급·갱신 절차와 새로운 시험 권한은 담당자 확인 전 적용하지 않는다.

## 실행 순서

아래의 `--factory` 값과 `QUOKKA_V6Z6_NATIVE_PROFILE`은 모든 단계에서 동일하다.
Docker 실행 시 마운트는 별도 승인된 읽기 전용 경로만 사용하고, 프로필 파일 소유
UID와 컨테이너 UID를 일치시킨다.

```text
python -B scripts/run_v6z6_native_once.py --factory app.services.v6z6_native_config:create_runtime preflight
python -B scripts/run_v6z6_native_once.py --factory app.services.v6z6_native_config:create_runtime --allow-register register
python -B scripts/run_v6z6_native_once.py --factory app.services.v6z6_native_config:create_runtime advance
python -B scripts/run_v6z6_native_once.py --factory app.services.v6z6_native_config:create_runtime reconcile-image
python -B scripts/run_v6z6_native_once.py --factory app.services.v6z6_native_config:create_runtime reconcile-channel <기존-dispatch-UUID>
python -B scripts/run_v6z6_native_once.py --factory app.services.v6z6_native_config:create_runtime reconcile-storage <기존-dispatch-UUID>
```

`preflight`는 현재 입력·승인·공식 패키지·LLM health와 Image `readyz`의
`new_generation_admission=false`를 확인하며 POST를 보내지 않는다. `register`는
별도 명령과 private 승인 설정이 있을 때만 기존 고정 Image ID를 등록한다. 시험
전에 승인·DB 마감·Image 접수 상태를 다시 확인해야 한다. `advance` 한 번은
`run_once()` 한 번, 즉 **한 단계 또는 한 dispatch**만 진행하며 전체 파이프라인
완료를 뜻하지 않는다. 응답 불명 Image 단계는 동일 ID `reconcile-image`, 채널
저장 불명은 기존 dispatch ID `reconcile-channel`을 사용한다. LLM 응답 불명을
자동 재호출하지 않는다.

Image 조회가 종료됐거나 Image·LLM 자격증명이 만료됐으면 기존 dispatch ID로
`reconcile-storage`를 실행한다. 기존 프로필의 고정 작업 바인딩, executor DB 연결,
유효한 R2 자격증명만 사용한다. DB에 커밋된 렌더링 결과의 키·MIME·길이·SHA-256을
인증 GET으로 대조하고 모든 객체가 일치할 때 채널 저장 상태를 복구한다. Image·LLM
호출과 R2 PUT은 발생하지 않는다. 메타데이터 또는 객체가 없으면 기존 미확정 상태를
유지하며, 해시가 다르면 무결성 오류로 보류한다. 다음 단계 진행과 결과 확정에는
기존 권한·리비전·다른 채널 상태 검사가 계속 적용된다.

자동 발급 모드에서는 등록 트랜잭션이 SNS·랜딩의 최초 dispatch ID를 확정한다.
검증된 자산을 처음 저장할 때 워커는 현재 작업·리비전의 dispatch ID 두 개를
DB에서 읽어 R2 키 8개를 계산한다. 첫 인증 GET 전에 내부 발급 서비스로부터
해당 키의 `PutObject`·`GetObject`를 허용하는 120초 세션을 받아 메모리에서
재사용한다. 갱신할 때는 DB 범위를 다시 확인한다. 발급 실패나 키 불일치 시 R2
접근이 중단되며 기존 저장 대조 절차로 같은 dispatch를 복구할 수 있다.


## 관리 API와 자동 워커 컨테이너

저장소 루트에서 `docker build -f backend/Dockerfile.v6z6 -t <tag> backend`로 두 런타임이
사용할 이미지를 빌드한다. 관리 API 명령은
`uvicorn app.owner_management_dev:create_app --factory --host 0.0.0.0 --port 8000`이다.
원본 저장소 설정은 [내부 R2 발급기 안내](../../infrastructure/cloudflare/r2_issuer/README.md)를
따른다. 기본 이미지 명령은 검증 패키지 점검을 실행한다.

자동 워커는 사전에 등록한 v6z6 작업 한 건을 대상으로, 아래 명령과
`QUOKKA_AUTO_WORKER_ENABLED=true` 및 `QUOKKA_AUTO_WORKER_PROFILE=<절대 경로>`를
함께 사용한다.

```text
python -m scripts.run_ad_auto_worker --enable-auto-worker --factory app.services.auto_worker_v6z6:create_runtime
```

자동 워커 프로필은 실행 UID가 소유하는 `0600` 파일이다. 다음 값을 공급한다.

| 필드 | 값 |
| --- | --- |
| `native_profile_file` | 위 계약을 따르는 단건 native 프로필의 절대 경로 |
| `execution_window` | 승인 여부 `approved`, 승인 정책 UUID `policy_id`, UTC ISO 8601 문자열 `valid_from`·`expires_at`, 프로세스당 단계 상한 `max_steps` |
| `signals_root`, `open_signal_file`, `receipt_state_dir` | 승인된 Image 신호 디렉터리, open 신호 파일, 중복 응답 검사 상태 디렉터리의 절대 경로 |
| `permit_request_id`, `permit_reservation_id` | 사전 승인된 Image 요청 및 예약 UUID |

워커 컨테이너에는 `OWNER_SOURCE_DATABASE_URL`에 별도 source-reader DSN을 설정하고,
원본 발급기에는 조회 전용 Bearer를 사용한다. 기동 시 이미 등록된 리비전의 동결 입력과
원본 JPEG를 대조한다. 실행 시에는 고정한 작업만 조회한다. Brief 이후 단계에는 기존
Image 승인·permit·인증된 readyz 검사가 필요하다. 신규 작업 등록과 비용 예약은 별도로
진행하고, 이 프로세스의 단계 상한은 등록 시 적용되는 DB 실행·비용 한도와 별개다.
