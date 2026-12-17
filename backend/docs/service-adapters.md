# LLM/Image 호출 어댑터 — Backend 내부 연결 후보

## 2026-12-11 리뷰 반영과 LLM 계약 상태

LLM 담당자가 #54를 병합 없이 닫았다고 정정했다. 아래 #54의 `9d02c46`은 현재 계약이 아닌 레거시 호환 검토 기준이다. 새 v6t/cx68 PR의 필드·검증 패키지가 확정되기 전에는 Brief→Post의 appeal/experience 매핑을 운영에 연결하지 않는다. hero_appeal/visual_appeals 등 새 필드를 추정·이름 변경해 넘기지 않는다. incompatible Brief는 전송 전에 거부한다. 새 계약에 대한 코드 변경은 생산자/소비자 협의 후 별도로 진행한다.

현재 레거시 `/brief`·`/post`의 400은 `/generate`의 오류 parser로 envelope/code/status를 확인하되, 단계별 안전한 field allowlist를 추가로 적용한다. brief의 photo/data/media_type, post의 image/data/media_type·appeal·experience 및 알려진 하위 경로를 보존한다. 임의 필드·토큰/URL·미확정 새 필드명은 전달하지 않는다. `/generate`의 필터·의미는 바꾸지 않았다.

검증 패키지 배포 방식(JSON Schema와 서버 검증 또는 독립 검증 패키지), 경고 issues 목록, LLM 서비스 인증 정책은 새 LLM PR·Infra 협의 사항이다. 현재 full validator 필수·issues 전체 보류를 유지한다. credentials 생략이 서버 인증 구현 완료를 뜻하지 않는다. 새 인증을 가정하거나 내부망만으로 안전하다고 단정하지 않는다.

Image 리뷰의 Archive revision 바인딩·등록 시 승인 pin·접수 자료 인계 보완은 [Archive 조립 문서](archive-source-candidate.md)를 따른다. 실제 LLM/Image/R2 실행은 이번 리뷰 수정에 포함하지 않는다.

기존 [실행 후보](ad-execution-candidate.md)의 `Producer`를 실제 HTTP 호출로 구현한다. 기본 앱·점주 HTTP Router·worker 프로세스·공유 DB·외부 서비스를 자동 활성화하지 않는다. #66 접수 API와 공통 계약 파일은 변경하지 않는다.

소비한 생산자 기준: [LLM #54 스키마](https://github.com/mackievboy/quokka-ai-project/blob/9d02c4658966a5a88fff4e87317db59192582a83/llm/app/schemas.py), [Image #68 전달 검증기](https://github.com/mackievboy/quokka-ai-project/blob/979a1cfd26785d600423e422b010491299970da7/ai_image/app/delivery_receipt.py), [Image의 compact 해시 호환 리뷰](https://github.com/mackievboy/quokka-ai-project/pull/69#pullrequestreview-6276116564). 이 파일들은 참조만 했으며 수정하지 않았다.

## 구현한 경계

- `app/services/service_http.py`: 서버가 지정한 HTTPS base URL, CA, 요청/응답 byte·시간·연결 예산을 사용한다. redirect·환경 proxy·cookie·자동 retry를 차단하고 기존 비공개 HTTP 로그 필터를 적용한다. 서비스 Bearer는 만료 시각을 가진 별도 `ServiceCredential`이며 점주 JWT를 전달하지 않는다. Image 요청은 네 pin 헤더와 성공 응답의 같은 헤더·Content-Length를 본문 처리 전에 대조한다.
- `app/services/llm_stages.py`: #54의 `/brief`와 `/post`를 호출한다. Brief에는 실제 원본 사진, Post에는 검증된 현재 SNS 최종 바이트와 저장된 Brief의 appeal/experience를 보낸다. provenance·DB 컬럼·Image owner JSON은 LLM 요청에 넣지 않는다. 기존 `/generate` 클라이언트는 그대로 둔다.
- `app/services/image_client.py`: 명시적 Backend store UUID↔Image scope↔engine pin↔mode 매핑과 범위/만료를 검증한 서비스 인증을 사용한다. 인증된 `/readyz`, 같은 영속 Image ID의 POST/GET, 자산 GET과 낮은 수준의 retry HTTP 함수를 제공한다. endpoint·scope·키를 사용자 본문에서 받지 않는다. 생성·재시도 허가는 상위 Producer의 책임이다.
- `app/services/execution_producer.py`: 위 호출을 기존 worker 단계에 연결한다. 준비된 record/원본/제출 지문·검수 통과 Brief를 대조하고 Image 202 뒤에도 같은 ID를 GET해 바인딩을 검증한다. 응답 유실은 기존 worker의 unknown 경로로 전달하며 새 ID·재POST·모델 재호출을 하지 않는다. 원격 종결 증빙 계약이 없는 현재 채널 retry는 네트워크 호출 전에 `TERMINAL_EVIDENCE_REQUIRED`로 차단한다.
- `pipeline.py`: archive Producer를 기존 운영 확정 worker에 넣으면 즉시 거부한다. 현재 DB에 archive/live 구분이 없으므로 archive가 confirmed_revision에 들어가는 연결을 제공하지 않는다.

## 반드시 서버에서 준비할 입력

다음은 새로운 원격 wire schema가 아닌 Backend 내부 주입 인터페이스다. 미설정 시 사용할 수 있는 fallback이나 메모리 registry를 만들지 않는다.

1. 두 `ServiceHTTPSettings`: 승인된 LLM/Image HTTPS base URL, 유효한 CA, 전체/연결 시간, byte/연결 상한. LLM prefix가 있다면 base URL에 넣으며 `/brief`·`/post`가 뒤에 붙는다. Image `/readyz`와 작업 경로에도 같은 서버 지정 prefix가 적용된다.
2. `LLMContracts(validate_request, validate_response)`: LLM 담당자가 승인한 검증 패키지의 동기 함수. request 함수는 `(stage, owned_payload)`에 #54의 정확한 grapheme/emoji·날짜·이미지 규칙을 적용하고 잘못되면 예외를 낸다. response 함수는 `(stage, response)`를 검사하고 검증된 content/issues/meta dict를 돌려준다. false/비동기 검증기는 거부한다. Backend에서 LLM 소스 트리를 import하거나 Schema를 복제하지 않는다. 현재 저장소에는 이 재사용 패키지가 배포돼 있지 않으며 패키지/배포 방식의 LLM 협의가 필요하다.
3. `ImageRoute` 또는 `{store_uuid: ImageRoute}` 서버 매핑과 credential callback `(binding, purpose, remaining)`: 선택된 매장의 `ImageAccess`를 반환한다. 같은 endpoint를 쓰는 여러 매장을 지원하며 각 scope·engine·pixel 예산을 구분한다. live/archive를 한 client에 혼합하지 않는다. purpose는 readyz/submit/reconcile/asset/retry이며 권한·발급·회수는 신뢰된 공급자가 보장해야 한다. 문자열 scope 비교만으로 실제 서버의 매장 격리를 증명하지 않는다.
4. `ImageClient` ready validator: `(binding, response, route)`에서 readiness 본문과 mode를 확인한다. HTTP 계층이 별도로 매장 UUID·엔진 버전·봉인 package SHA·mode 응답 헤더를 확인한다. 200 JSON만으로 준비 완료로 처리하지 않는다. 실제 패키지/배포는 Image·Infra와 확정해야 한다.
5. `ImageValidation`: Image 소유의 bind_dispatch/delivery_receipt/verify_bytes 함수. 실제 래스터 디코딩과 채널/attempt/원본/썸네일 출처 검증을 수행해야 한다. #68 함수 시그니처를 소비하며 코드나 Pillow 의존성을 Backend에 복제/추가하지 않는다. Image가 `quokka-image-validation==0.1.0rc1` Archive 검토 wheel을 전달했으며 접근·바이트 길이·첨부 SHA-256을 확인했다. 정식 설치/의존성 pin은 미확정이고 현재 Backend 환경에 설치하지 않았다. Archive의 `ArchiveValidation(approved_archive_stores).bind_dispatch`를 주입하면 승인된 매장별 엔진 pin이 전달되며 같은 객체의 `ready_validator`를 사용한다. Archive 전용 패키지를 live 검증기로 쓰지 않는다. 현재 검증된 #68 디코딩 경계에 맞춰 Producer의 원본/최종 이미지는 PNG/JPEG로 제한한다. 독립 LLM 클라이언트의 #54 magic 검사는 WebP도 지원하지만 Producer WebP 디코딩 지원을 뜻하지 않는다.
6. 영속 source resolver `(binding, *, purpose, remaining)`: `PreparedExecution`을 반환한다. 현재 인가·철회·revision/취소/엔진 승인 검사와 같은 매장의 실제 record/input_snapshot·원본 asset 메타데이터/바이트를 공급한다. byte length/MIME/SHA/치수와 snapshot hash를 다시 대조한다. `can_generate`는 현재 생성 허가이며 worker의 단계 CAS/권한 재검사와 함께 사용한다. readyz 후 실제 최초 생성 요청 직전에도 다시 조회한다. read 목적은 별도 대조 권한 아래 불변 입력을 조회한다. 이 callback 자체는 원본 registry 구현이 아니며 실제 registry/인가 저장소는 후속 준비가 필요하다.

`PreparedExecution.submission`은 승인된 Image owner 매핑을 마친 `job/photo_base64/photo_sha256`이다. Backend가 누락된 facts/매장명/날짜를 만들어 채우지 않는다. **제출 전** submission의 키 정렬 compact UTF-8 SHA-256을 같은 작업 바인딩에 영속 보관해 `submission_sha256`으로 공급한다. validated_brief는 저장된 content/issues와 실제 source_sha256/compact input_snapshot_sha256을 가진다. expected_attempts는 Backend가 보관한 sns/landing 값이며 원격 응답에서 역으로 만들지 않는다. 최초/개정 Image parent ID도 별도로 보관한다.

## PR #69 요청·응답 헤더 및 회수 보완

[Infra 요청](https://github.com/mackievboy/quokka-ai-project/pull/69#issuecomment-7582232072)과 [Image 검토](https://github.com/mackievboy/quokka-ai-project/pull/69#pullrequestreview-6277655300)의 기존 HTTP 규격을 Backend 소비 경계에 연결했다. wire schema·공통 계약·다른 pipeline·DB는 변경하지 않는다. 생산자는 기존 Image 서비스, 소비자는 Backend이며 Image·Infra/보안 리뷰 대상이다.

| 요청/응답 헤더 | 신뢰한 서버 설정에서 사용하는 값 |
| --- | --- |
| `X-Image-Store-Id` | Backend 매장 UUID. URL의 Image scope와 구분 |
| `X-Image-Engine-Version` | 해당 매장의 승인된 `EnginePin.version` |
| `X-Image-Engine-Sha256` | 같은 pin의 `package_sha256` |
| `X-Image-Execution-Mode` | 내부 `archive` → `archive`, 내부 `live` → 기존 Image wire 값 `personal-live` |

readyz·접수·상태 조회·파일 회수·낮은 수준의 retry HTTP 요청에 같은 네 헤더를 넣는다. 성공 응답에도 네 헤더가 각각 정확히 한 개 있어야 하며 요청 값과 일치해야 한다. HTTP 계층은 JSON 파싱/파일 수신 전에 대조하고 누락·중복·불일치를 거부한다. 헤더 인자는 이 네 이름만 허용하여 Authorization·Host·MIME 등 transport 설정을 덮어쓰지 못하게 한다. LLM 요청에는 Image 헤더를 넣지 않는다.

Image 성공 응답의 Content-Length는 단일 ASCII 숫자·최대 10자리의 양수여야 하며 응답 상한 이하여야 한다. Transfer-Encoding과 중복된 길이 헤더는 거부한다. 스트림 누적 길이와 선언 길이가 같아야 하며, 파일 회수는 manifest의 `byte_length`와도 같아야 한다. 기존 MIME·SHA·디코딩/치수·썸네일 출처 검증을 유지한다. 응답 거부·초과·취소 시 스트림을 닫는다. 일반 LLM 응답은 Content-Length가 있을 때 형식/상한/실제 길이를 확인하며, 없으면 기존 유한 스트림 상한을 사용한다.

저장된 rendered manifest의 파일 길이 헤더가 없거나 실제 길이가 다르면 기존 `ARTIFACT_INTEGRITY_MISMATCH`/held 경로로 처리하여 R2 저장을 막는다. 응답 pin 불일치로 원격 상태 자체가 확인되지 않으면 기존 결과 불명/대조 경로를 유지한다.

## compact 스냅샷과 기존 Image owner 해시

#69 Backend snapshot hash를 먼저 확인한다. `ImageValidation.legacy_snapshot_hash=True`는 #68 기존 bind_dispatch를 위한 호환 선택이다. 이때 검증기에 전달할 **Brief 증빙 복사본의 스냅샷 해시만** 기존 공백 포함 직렬화로 계산한다. 저장된 record·원본 증빙·제출 본문은 수정하지 않는다. owner_sha256은 Image의 기존 전체 job 직렬화 방식 그대로이며, submission 파일 SHA 및 사진 바이트 SHA와 섞지 않는다. Image가 compact native 검증기를 별도 배포하면 false를 명시하고 동일 벡터/호환 검증 후 전환한다.

## 수명주기 조립

아래 함수의 인자는 모두 서버의 승인된 구현·설정이다. 실제 설치되지 않은 검증 패키지 import나 운영 endpoint/Secret 이름을 예제로 만들지 않는다.

```python
from app.services.service_http import ServiceHTTP
from app.services.llm_stages import LLMStages
from app.services.image_client import ImageClient
from app.services.execution_producer import ExecutionProducer
from app.services.pipeline import ExecutionWorker

async def worker_tick(repository, storage, llm_settings, image_settings,
                      llm_contracts, image_route, image_credentials,
                      image_ready_validator, image_validation, source_resolver,
                      llm_credentials=None):
    async with ServiceHTTP(llm_settings) as llm_http, ServiceHTTP(image_settings) as image_http:
        llm = LLMStages(llm_http, llm_contracts, credentials=llm_credentials)
        image = ImageClient(image_http, image_route, image_credentials, image_ready_validator)
        producer = ExecutionProducer(llm, image, source_resolver, image_validation)
        worker = ExecutionWorker(repository, producer, storage)
        await worker.run_once()
```

실제 worker 프로세스는 두 HTTP client와 기존 제한 executor pool/R2 client를 lifespan 동안 재사용한다. 위 함수는 한 번의 명시적 조립 예이며 scheduler·배포·운영 수치가 아니다. localhost 평문 HTTP·verify=False·관리 DB fallback은 없다. LLM 인증 callback이 생략되면 인증 헤더를 보내지 않으므로 실제 서비스 정책과 맞는지 연결 전에 확인한다.

## archive와 실패 처리

- archive mode에서는 Producer의 생성 단계/채널 retry와 기존 `ExecutionWorker` 연결을 거부한다. `preflight`·동일 ID 조회·파일 회수만 가능하며 LLM POST·Image POST·R2 PUT은 호출하지 않는다. preflight는 source/Brief/제출 바인딩 및 인증된 readyz를 점검하며 Image 작업을 만들지 않는다.
- 기존 DB에 mode·fixture 출처를 영속 보존하고 운영 확정과 분리하는 후속 설계 없이 archive 전체 workflow를 실행하지 않는다. 별도 허가된 실제 archive 접수·R2 쓰기를 이 코드 추가로 승인하지 않는다. Post fixture는 준비된 것으로 간주하지 않는다.
- Image HTTP client의 submit은 낮은 수준의 명시적 서버 호출이다. registry 인가·제출 영속 증빙·실제 접수 승인 없이 owner Router나 archive worker에 직접 노출하지 않는다.
- Image #68 및 제공된 Archive receipt의 레거시 `failed/retry_safe=true`는 원격 종결 증빙이 아니다. failed/cancelled/cancel_requested/interrupted/pending/running은 모두 대조용 unknown으로 매핑하고 retry_safe=false, observed_at=None을 유지한다. 로컬 계산 observation UUID는 중복 대조 식별자이며 종결 영수증이나 새 attempt 허가가 아니다. 현재 Producer의 retry_channel은 항상 사전 차단한다. Image·Backend가 원격 종결 증빙/검증 계약을 합의하기 전에는 재시도를 활성화하지 않는다.
- 최초 Image 접수와 같은 ID 조회를 연결한다. 낮은 수준의 retry HTTP 함수는 같은 Image ID·previous_attempt·안정된 dispatch retry_id 형식을 보존하지만 현재 Producer가 호출하지 않는다. 부모/revisions 편집 endpoint의 입력·영업정보 수정 매핑은 아직 연결하지 않는다. 비최초 Image revision의 Brief/submit을 새 생성 POST로 대체하지 않고 네트워크/유료 호출 전에 거부한다. 이미 등록된 revision 조회는 별도 바인딩 검증으로 가능하다.
- malformed/유실/timeout/잘못 바인딩된 응답은 worker의 보수적 unknown 경로를 따른다. 이미 DB에 rendered manifest가 저장된 파일 회수의 MIME/크기/SHA/디코딩 오류는 ARTIFACT_INTEGRITY_MISMATCH로 전달해 기존 held·lease 해제 정책을 사용한다. 새 보류 사유·DB 상태는 추가하지 않는다.

## 검증 범위

`backend/tests/test_service_adapters.py`는 합성 source·검증기와 HTTP Mock으로 실제 Backend 어댑터·worker 조립을 확인한다. Brief→Image POST 한 번→SNS 회수/저장 경계→Post 순서, 응답 유실 후 동일 ID 읽기, source/Brief/attempt/서비스 인증·엔진/예산·byte 한도·취소/stream 정리·비밀 로그 및 archive 차단을 검증한다. 요청 pin 누락/설정 덮어쓰기, 성공 응답 pin 누락/중복/불일치, Content-Length 누락/형식/중복/실제 길이/manifest 불일치, 레거시 실패의 unknown/재시도 차단 및 R2 저장 차단 회귀를 추가했다. 테스트용 검증기는 실제 #54 grapheme/emoji나 #68 래스터 디코딩을 독립 검증한 것이 아니다.

```text
# backend/에서 기존 Python 3.12 환경 사용
python -B -m unittest discover -s tests -p test_service_adapters.py -v
# 저장소 루트의 기존 공식 회귀
python -B backend/scripts/check.py
```

실제 LLM/Image·공유 DB·R2·Kakao·GPU·VM/Gateway·배포는 실행하지 않는다. 새 점주 실행 POST/GET·원본 registry·공통 계약/검증 패키지 배포와 실제 worker 구동은 본 내부 호출 어댑터와 별도 완료 항목이다.

2026-12-10 Python 3.12.10 최종 검증: Backend **464개**(신규 어댑터 **29개** 포함), ComfyUI Mock **7개**, pip check 통과. 기존 PostgreSQL 17.12 localhost TLS 검사에서 공개/대표 이미지/#66 및 #69의 세 Migration·큐/CAS·대조/복구·권한·저장 증빙 회귀가 통과했고 임시 서버 종료를 확인했다. PostgreSQL 검사는 기존 가상 Producer/Mock R2를 사용했으며 새 어댑터의 실제 생산자 패키지/원격 서비스를 검증한 것은 아니다. UTF-8·Python 구문·문서 상대 링크·diff 검사를 통과했다. 기존 Starlette TestClient deprecation 경고는 남아 있다.

같은 날 PR #69 후속 리뷰 보완 검증은 Python 3.12.10의 `backend/scripts/check.py`로 Backend **474개**(어댑터 **39개**, 기존 대비 **10개** 추가), ComfyUI Mock **7개**, pip check를 통과했다. 위 464개 및 PostgreSQL 검증은 앞선 구현 당시 기록이다. 이번에는 SQL/DB 경계를 변경하지 않아 PostgreSQL 검사를 반복하지 않았고, 실제 LLM/Image/R2·공유 DB·GPU·배포를 실행하지 않았다. 검증기 wheel과 소형 Archive 연동 ZIP의 첨부 체크섬 대조는 자료 확인이며, wheel 설치·실제 디코더 연동 검증과 구분한다. 기존 Starlette TestClient deprecation 경고는 유지된다.

## X-051 후보 후속

기존 X-024 소비자 위에 명시적 후보 조립을 추가했다. Brief 원문 meta 보관, 기존 입력 지문과 확장 HTTP 본문의 구분, 불변 runtime pin과 admission 중단 후 조회, 검증 한계는 [후보 연동 문서](image-candidate-integration.md)를 참조한다. 기본 client·운영 worker를 자동 활성화하거나 실제 생성/공유 DB 적용을 수행하지 않는다.
