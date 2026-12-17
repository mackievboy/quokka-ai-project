# RC2 단건 워커 배포 후보

승인된 동결 Brief와 고정 Image 작업 ID 한 건을 기존 RC2 HTTP 경로로 처리한다.
factory는 `app.services.image_trial_config:create_runtime`이며
`QUOKKA_RC2_TRIAL_PROFILE` 환경변수로 비공개 프로필의 절대 경로를 지정한다.

## 2026-12-16 로컬 검증 기록

- 소스는 #97 `511969fa5d7c3a897ffb24d078eac8923c5fcb8f` 기반이며 Backend 소유 경로에만 변경을 추가한다.
- 로컬 Linux amd64 이미지: `quokka-rc2-worker:local-20261216`
- Docker inspect 이미지 ID 및 로컬 RepoDigest: `sha256:bfcb21ab20ff752bc431951c4cf5cde955a53b03ef396f141ba1257a7293ed90`
- Linux amd64 manifest: `sha256:a9d76816a3678d1a4b9f2682c650737faca683dc6144b1dd3b7b7d66db32b014`
- image config: `sha256:404431d17f0a7ddcc008551b21c4242ee4d79e19346c8e034931ce0ef12e1d53`
- Docker Desktop 로컬 빌드와 pip check, 네트워크 차단 컨테이너의 CLI help·설정 누락 거절을 확인했다.
- 같은 Linux 이미지에서 인계 ZIP의 고정 SHA·manifest 전체 파일·실제 Image 검증기를 로드하고 합성 PNG 디코딩과 손상 바이트 거절을 확인했다.
- Python 3.12 백엔드 550개·보조 7개 테스트와 합성 데이터의 localhost TLS PostgreSQL에서 고정 Image ID 등록·재실행·충돌·RLS·복구 검증을 통과했다.

위 digest는 로컬 Docker 저장소의 값이다. 원격 registry push·개발 VM 배포·실제 인증 readyz·작업 등록·생성은 수행하지 않았다.
이번 승인 원본·동결 Brief·스냅샷·인증 프로필이 아직 없어 실제 Backend 작업 ID와 Image ID도 등록하지 않았다.
Infra에 인계할 때 원격 registry 주소와 그곳의 digest, 실제 배포 SHA는 별도로 확정한다.

## 이미지와 실행 명령

저장소 루트에서 Backend 소유 Dockerfile로 빌드한다.

```text
docker build -f backend/Dockerfile.rc2 -t quokka-rc2-worker:<commit> backend
docker image inspect quokka-rc2-worker:<commit> --format '{{.Id}}'
```

Infra가 승인한 네트워크, CA·원본·프로필·인증정보의 읽기 전용 마운트를 지정해 컨테이너를 실행한다.
이미지의 기본 명령은 `preflight`이며 한 번 실행한 뒤 종료한다.
같은 Python 환경의 Backend 디렉터리에서도 실행할 수 있다.

```text
python -B -m app.services.image_trial_runtime --factory app.services.image_trial_config:create_runtime preflight
python -B -m app.services.image_trial_runtime --factory app.services.image_trial_config:create_runtime register
python -B -m app.services.image_trial_runtime --factory app.services.image_trial_config:create_runtime advance
python -B -m app.services.image_trial_runtime --factory app.services.image_trial_config:create_runtime reconcile-image
python -B -m app.services.image_trial_runtime --factory app.services.image_trial_config:create_runtime reconcile-channel <dispatch_uuid>
```

- `preflight`는 승인 원본·Brief·매장·현재 점주 권한을 검사하고 접수가 닫힌 상태의 인증 readyz GET을 한 번 수행한다.
- `register`는 이미 정상 점주 API에서 접수한 Backend 작업에 실행 revision 1과 승인된 Image ID를 등록한다. 동일 registration key의 재실행은 같은 등록을 반환하고 다른 Image ID는 충돌로 거절한다.
- `advance`는 승인된 작업의 한 단계만 실행한다. 처음에는 동결 Brief 저장, 다음에는 Image 접수, 이후에는 채널 회수·저장을 진행한다.
- 접수 응답 유실은 `reconcile-image`, 저장 복구는 해당 dispatch의 `reconcile-channel`로 대조한다.

등록은 DB 쓰기다. 공유 개발 DB의 등록·실제 생성은 승인된 대상과 시험 창에서 실행한다.
접수 담당자는 이 워커 한 개만 사용한다. 일반 큐 워커가 같은 시험 작업을 먼저 가져가지 않도록 Infra와 실행 구성을 대조한다.
새 LLM 호출은 factory에서 차단하며 동결 Brief의 전체 지문과 기존 저장 형식을 검증한다.

## 비공개 입력

`inputs_dir`에 아래 JSON을 둔다. 실제 내용은 Git·이미지 레이어에 넣지 않고 읽기 전용으로 마운트한다.

| 파일 | 구성 |
| --- | --- |
| `registration.json` | 실제 점주 접수로 얻은 store_id·job_id, revision 1, 승인받을 고정 image_job_id·image_revision 1, source_asset_id·source_sha256·snapshot_sha256, engine_version·engine_package_sha256, operation_id |
| `snapshot.json` | Backend 작업이 저장한 전체 input_snapshot |
| `submission.json` | 기존 Image의 job·photo_base64·photo_sha256. job.design_brief는 동결 Brief의 content와 일치 |
| `brief-response.json` | 승인된 전체 content·issues·meta. issues는 빈 배열 |
| `photo-asset.json` | 승인 원본의 id·store_id·sha256·byte_length·content_type·width·height |
| `image-approval.json` | Image 승인 기록의 store_id·scope·image_job_id·runtime_sha256·photo_sha256·owner_sha256·brief_sha256·expires_at·allow_purchased_credits |

Image ID는 승인 전에 고정해서 공유한다. 원본 지문은 실제 바이트 SHA-256,
snapshot 지문은 기존 compact JSON 규칙, owner·Brief 지문은 기존 Image의 sorted JSON 규칙으로 계산한다.
factory는 이 지문과 실제 DB 스냅샷·접수자·활성 매장 권한을 각각 대조한다.
사진·영업정보·Brief를 선정하고 승인받은 뒤 정상 점주 API로 Backend 작업을 접수한다.
접수에서 받은 실제 작업 ID와 동결 스냅샷으로 입력 묶음을 준비한 뒤 `register`를 수행한다.

## 프로필

프로필은 아래 필드를 가진 JSON 객체다. 프로필·토큰·DB URL·R2 자격증명 파일은 운영자가 소유하며
컨테이너에는 읽기 전용으로 제공한다. 프로세스 환경과 .env에서 비밀값을 추정하지 않는다.

| 필드 | 값 |
| --- | --- |
| `origin`, `scope` | 이번 승인 창의 Image HTTPS origin과 매장 scope |
| `ca_file`, `token_file`, `token_expires_at` | Image CA·서비스 Bearer 파일의 절대 경로와 timezone 포함 만료 시각 |
| `database_url_file`, `database_ca_file` | 제한 executor DSN 파일과 DB CA 절대 경로. 사용자명은 quokka_ad_executor_login 또는 Supabase 접미사가 붙은 동일 계정 |
| `inputs_dir` | 위 입력 파일을 둔 절대 경로 |
| `validation_root` | 기존 Image RC2 readyz handoff ZIP을 검증 후 푼 절대 경로 |
| `actor_id` | 해당 Backend 작업을 접수한 검증된 사용자 UUID |
| `max_pixels` | 승인된 실제 디코딩 픽셀 상한 |
| `r2_endpoint`, `r2_bucket`, `r2_credentials_dir` | Infra가 공급한 비공개 R2 대상과 객체별 임시 자격증명 디렉터리 |
| `budgets` | 기존 Budgets의 total_seconds·generation_seconds·storage_seconds·max_attempts. 이번 단건의 max_attempts는 1로 설정 |
| `plan` | 기존 WorkflowPlan의 brief_seconds·image_submit_seconds·post_seconds. 총예산과 시험 창에 맞춰 명시 |
| `registration_key` | 이 등록의 멱등 UUID |

R2는 기존 WriteCredentials의 object_key·access_key_id·secret_access_key·session_token·expires_at를 사용한다.
키의 UTF-8 SHA-256에 `.json`을 붙인 파일명으로 해당 키의 임시 자격증명을 공급한다.
예를 들어 객체 키의 해시가 H이면 `r2_credentials_dir/H.json`이다.
실제 워커에서 각 객체의 읽기·쓰기 범위와 TTL을 Infra와 대조한다.
기존 읽기 전용 썸네일 issuer의 권한을 광고 결과 쓰기 권한으로 사용하지 않는다.
저장 결과는 기존 R2PrivateStore의 동일 키 인증 GET으로 바이트까지 확인한다.

## Image 검증기

기존 인계 `x051-ocr-service-rc2-readyz-handoff.zip`의 바이트 SHA-256은
`1ca8863a5c5082ae1dc1dcf6317dc666fd5f16f5e62d966b8745d0fc7e15f027`이다.
프로필의 validation_root에서 `RC2_HANDOFF_SHA256SUMS`의 고정 SHA와 모든 등록 파일을 확인하고
Image의 원본 ReadbackValidation·bind_dispatch·delivery_receipt·verify_bytes를 로드한다.
Image 코드와 manifest를 수정하지 않는다. Pillow 11.1.0은 기존 Image 인계에서 승인된 디코더 버전이다.
이 런타임은 기존 RC2 pin만 허용한다.

## 권한과 복귀

새 Migration과 추가 DB grants는 없다. #97의 기존 실행 스키마와 202612110004 pin 테이블이 필요하다.
워커는 실제 제한 executor 로그인·정확한 기존 권한·RLS를 감사한다.
프로필의 고정 입력을 바꾸거나 권한을 회수하면 다음 원본 조회에서 차단한다.
시험 창이 끝나면 신규 단계 접수를 중단하고 같은 Image ID·dispatch의 대조와 회수를 수행한다.
이미 저장된 자산과 실행 이력을 보존하고, 기존 접수·결과 API는 별도 실행 단위로 유지한다.
