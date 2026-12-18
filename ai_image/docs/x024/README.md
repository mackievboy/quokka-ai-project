# X-024 실제 Backend 연동 준비

2026-12-10 · Image 측 연결 후보. 운영 공용 API 규격은 팀 합의 대상이다.

## 확인한 실제 구현

| 경계 | 현재 근거 |
| --- | --- |
| Backend #66 | Draft `9e67ae8`. 점주 Supabase JWT와 살아 있는 매장 membership을 검사한다. `POST /owner/stores/{store_id}/ad-jobs`의 신규 접수는 202, 동일 키·같은 입력은 200, 다른 입력은 409다. 개별 조회와 이벤트 조회가 있으며 불변 v1 스냅샷에 매장·선택 메뉴·대표 메뉴·영업 회차·mood·promotion을 저장한다. 공개된 상태는 `accepted`, `processing`, `needs_reconciliation`, `failed`다. `version`은 상태 이벤트의 CAS 값이다. 원본 사진 연결, 실제 LLM/Image 호출, queue/lease/attempt, 성공 상태, 결과·R2, 취소·재시도·수정 경로는 후속이다. |
| X-024 / #64 | 배포 후보는 기존 연구 호스트를 사용한다. 작업별 결과·파일·영업정보 API가 있으며 `rendered`는 Image 검증 완료를 뜻한다. 서비스 간 인증은 별도 매장 범위 Bearer로 시험했다. 점주 JWT는 Backend 경계에서 끝나며 실제 서비스용 자격증명·권한 매핑은 미합의다. `lab` 같은 연구 스코프와 Backend 매장 UUID를 운영에서 같은 문자열로 가정하지 않는다. |
| R2 / #51·52 | 합쳐진 계약은 공개 적격 JPEG의 별도 **읽기** 발급·중계다. #52의 `image_assets`에는 매장·자산 UUID, `content_type`, `byte_length`, `sha256`, 크기, 확인된 `stored_at`, 공개 적격 여부가 있다. 공개 키는 `stores/{store_id}/thumbnails/{asset_id}.jpg`이고 불변이다. PNG·SVG·랜딩 등 비공개 작업 결과의 쓰기 계약은 별도다. |
| LLM #54 | Draft `9d02c46`. 현행 검토 기준은 다섯 필드의 `/brief.content`와 완성 이미지를 받는 `/post`다. 새 rewrite 출력으로 전환하지 않았다. |

[Backend #66 원본 계약](https://github.com/mackievboy/quokka-ai-project/blob/9e67ae87c42ed111305741cd5e63e2cbb50e6f80/shared/contracts/owner-ad-jobs.md) · [Backend 접수·조회 코드](https://github.com/mackievboy/quokka-ai-project/blob/9e67ae87c42ed111305741cd5e63e2cbb50e6f80/backend/app/api/ads.py) · [Image #64](https://github.com/mackievboy/quokka-ai-project/pull/64) · [R2 #51](https://github.com/mackievboy/quokka-ai-project/pull/51) · [공개 JPEG #52](https://github.com/mackievboy/quokka-ai-project/pull/52) · [LLM #54 스키마](https://github.com/mackievboy/quokka-ai-project/blob/9d02c4658966a5a88fff4e87317db59192582a83/llm/app/schemas.py)

## 이번 Image 측 연결 후보

[`delivery_receipt.py`](../../app/delivery_receipt.py)는 호출자에게서 준비된 Image 요청을 받아 연결 정보를 계산하고, 기존 Image 응답이 그 값과 일치하는지 검증한다. 파일을 검사하고 전달 명세를 만들며 현재 서비스의 엔드포인트, 데이터베이스, 인증, 작업 발행 방식에는 연결하지 않았다.

- Backend 매장 UUID, 작업 UUID, 불변 `input_snapshot` SHA-256, 사진 자산 UUID와 사진 SHA-256을 Image 작업 ID, 부모 Image ID, Image `revision`, 제출 `owner_sha256`에 연결한다. 사진 참조의 매장·등록 해시와 실제 제출 바이트를 대조한다. 여기서 쓰는 스냅샷 해시는 별도 제안값이며 #66 내부의 정규화 접수 지문과 구분한다. 사진 자산의 실제 권한과 동결은 Backend/Infra 확인 대상이다.
- `attempt`는 SNS/랜딩별 기대값과 대조한다. 썸네일은 SNS 파일을 파생하며 SNS `attempt`를 따른다. 현재 선택된 매핑, 스냅샷, revision 및 채널 attempt를 저장 또는 참조 확정 시점에 다시 원자적으로 비교하는 책임은 Backend에 둔다. 이 모듈은 다른 리비전·이전 시도·잘못 연결된 파일을 거절한다.
- `pending`, `running`, `cancel_requested` 중에도 이미 완성된 채널의 파일을 구분한다. 전체 `partial`에서 성공 채널만 전달한다. `interrupted`는 전체가 `partial`이어도 별도로 대조가 필요하다. `published:false`와 관측된 파일을 유지한다. 이 명세의 `storage_confirmation=not_observed`는 R2 완료를 주장하지 않는다.
- 파일 이름, 채널, attempt, MIME(`media_type`을 `content_type`으로 매핑), 바이트 길이, SHA-256을 기록한다. PNG·JPEG는 실제 포맷과 픽셀 크기·디코딩을 확인한다. 512×512 JPEG가 그 버전의 SNS SHA-256에서 파생됐는지도 대조한다. SVG·JSON은 기존 Image 검증을 거친 바이트의 무결성을 확인한다.

## 작업 및 저장 경계

Image 기준 경로는 `/stores/{image_scope}/internal/research/image-operations/v1/jobs`다. 아래 동작은 기존 연구 호스트 기준이다.

| 동작 | 현재 Image 동작과 Backend 연결 조건 |
| --- | --- |
| 접수·조회 | `POST /{image_job_id}`에 `job, photo_base64, photo_sha256`을 보내고 `GET /{image_job_id}`로 조회한다. 같은 ID·같은 입력의 Image 재접수도 202, 다른 입력은 409다. #66의 200/202와 구분한다. 응답 유실 시 기존 ID를 조회하고, 새 ID를 자동 할당하지 않는다. |
| 부분 성공·파일 | `GET /{image_job_id}/assets/{name}`에서 현재 확인된 자산만 회수한다. 랜딩 보류여도 SNS·썸네일은 보존한다. 썸네일은 현재 포스터에서 파생한 512 JPEG다. 공개 매장 대표로 승격할지는 별도 승인·계약 대상이다. |
| 취소 | `POST /{image_job_id}/cancel`의 202는 요청 접수다. 대기 채널은 `cancelled`, 실행 중은 `cancel_requested`가 될 수 있다. 이미 완료한 파일을 지우지 않는다. 종료와 결과 반영이 경합하면 상태를 재조회하고, 별도 취소 확인 영수증과 처리 방법은 팀 합의가 필요하다. |
| 재시도 | `POST /{image_job_id}/channels/{sns\|landing}/retry`에 `previous_attempt, retry_id`. 실제 실패와 `retry_safe=true`, 일치하는 이전 attempt가 전제다. 같은 실패 선택만 새 attempt로 실행한다. `hold`, 취소, `interrupted` 및 응답 유실의 자동 재실행은 하지 않는다. |
| 영업정보 수정 | `POST /{parent_id}/revisions/{new_image_job_id}`에 `base_revision, base_svg_sha256, allow_generation:false, changes`. 부모가 전체 `rendered`여야 한다. 지원되는 독립 정보는 엔진이 조판한다. 랜딩 이미지·기존 SNS 원화는 유지한다. 새 SNS 수정이 보류되면 이전 확정 버전을 유지하며, 복사된 랜딩만으로 새 버전을 게시 가능으로 처리하지 않는다. 랜딩 방문정보와 후속 콘텐츠는 현재 승인된 영업정보 버전을 사용한다. |
| 비공개 R2 | 기존 연구 호스트에는 `GET/POST /{image_job_id}/channels/{sns\|landing}/storage`가 있고 POST는 revision·attempt를 요구한다. X-024 오프라인 호스트의 원격 저장 객체는 연결돼 있지 않다. 운영 쓰기 주체와 불변 키를 정한 후 같은 바이트를 확인된 키에 조건부 저장하고 인증 GET으로 MIME·크기·SHA-256을 대조한다. PUT 응답 유실 시 같은 키를 조회한다. 바이트가 다르면 보류하며 재렌더하지 않는다. 저장·검증 완료와 Backend 참조 확정, 공개 승인은 별도 상태다. |

## Brief와 후속 콘텐츠

- 실제 생성은 성공하고 검수된 `/brief`가 먼저다. 검증된 `content`의 `keep, visual, appeal, experience, mood` 전체를 `job.design_brief`로 전달한다. 후보 바인딩은 원본 사진과 입력 스냅샷이 같은 응답인지 확인한다. Image가 기획서 스키마를 다시 정의하거나 고정 제작문으로 변환하지 않는다. 검증된 응답의 저장과 provenance 발행은 Backend가 맡는다.
- `GET /{image_job_id}/content-handoff`는 내부 반환이다. 현재 job·revision·상품·영업정보·Brief와 채널별 확정 카피·콘셉트·파일, 랜딩 alt·디자인 정보를 대조한다. `post_image_eligible`는 크기 확인이며 `post_ready:false`를 유지한다. X-024 실물 저장본에는 Brief가 없어서 `BRIEF_REQUIRED`다.
- #54의 실제 `/post`는 `store, today, image:{media_type,data}, appeal, experience`만 받는다. `data`는 실제 최종 이미지의 표준 Base64이고 디코딩 후 5 MiB 이하의 PNG·JPEG·WebP가 필요하다. Image의 카피·콘셉트·디자인 JSON은 내부 보존 자료다. 이미지가 크면 별도 파생본 계약과 판독 검수가 필요하며 최종 원본을 바꾸지 않는다. 수정 후에는 새 버전의 SNS와 현재 `store/today`를 맞춘다. `/post` 오류, `issues`, 이미지 `fact_check`는 완성 이미지를 유지하고 게시 콘텐츠를 보류한다.
- #66과 LLM의 입력 허용 범위가 다르다. 예를 들어 #66은 `place_name:null`을 보존하지만 #54의 `today.place`는 필수다. #54의 영업 회차는 최대 24시간이고 mood·promotion은 화면 글자 기준 20·100자다. #66의 접수 상한 100·1,000자와 다르다. 품절 대표 메뉴, 가격 0/null, 매장명과 날짜·시간의 실제 의미를 보존하고 누락값을 채워 넣지 않는다. 어느 조건을 접수 이후 보류할지와 필드 변환은 Backend·LLM·Image 협의 대상이다.

## 다음 담당자 확인

| 담당 | 서비스 연결 전 남은 경계 |
| --- | --- |
| Backend | 불변 사진 자산 연결과 Image 실행 요청 기록, 성공·부분 성공 및 대조 상태, 동일 작업의 재시도·수정 버전 비교 조건, 취소 종료 증빙, 자산 참조 확정의 트랜잭션. 기존 점주 인가와 접수 멱등성은 #66을 사용한다. |
| Backend·Infra | Image 스코프/매장 인가, 서비스 TLS·Bearer 발급/회수, R2 쓰기 주체·키·최소 권한과 실제 GET 검증. X-024 운영 인증과 실생성은 별도 승인 환경이 필요하다. |
| LLM·Backend | #54의 검수 완료 응답과 provenance, `/post`의 실제 현재 영업정보와 이미지 검증, 가격·프로모션 및 문자열 검수 리뷰, 새 rewrite 규격 채택 시점. |
| Image | 승인된 식별·인증·저장 규격을 받은 뒤 본 검증기 연결 위치를 확정하고, 실제 Backend→Image→저장 흐름에서 채널별 증빙을 회수한다. GCP RC2 경로는 이 후보의 실행 범위 밖이다. |

## 호출부 연결 예제

[요청·응답 예제](examples.json)는 기존 Image HTTP 입력, 저장된 X-024의 전체 조회 응답, 부분 성공 모의 응답, 수정과 오류, 새 전달 메타데이터 제안을 구분한다. 요청의 Base64 자리표시자를 승인된 사진의 실제 Base64로 대체하고 사진의 SHA-256을 맞춘다. 예제 기획서는 모의 값이고 저장본 조회 예제에는 기획서가 없다. 수정 응답 예시는 필드를 일부 생략했으므로 검증기에는 원문 전체를 넘긴다.

1. 먼저 Backend에서 점주·매장·작업 인가와 동결된 사진·입력 스냅샷을 확정한다. 현재 운영 경계의 HTTPS·서비스 인증은 Infra 및 Backend가 협의한다. 엔진의 Image 범위 토큰을 Backend 점주 토큰으로 대체하지 않는다.
2. `bind_dispatch`에 준비한 Image 요청과 모의 예제와 같은 형태의 Backend 작업, 사진 자산, 확정할 Image ID·부모 ID·revision을 넘긴다. `validated_brief`는 검수 통과한 응답과 그 출처를 함께 담은 **내부 값**이다. `content`, `issues`, 원본 `source_sha256`, 스냅샷 `input_snapshot_sha256`를 담으며 #54 HTTP 본문에 추가하지 않는다. `allow_archive_fixture=True`는 명시적인 저장본 검증 전용이다.
3. 호출부는 기존 Image 경로로 접수·조회한다. 조회에서는 Backend가 보관한 기대 attempt와 현재 Image 상태를 `delivery_receipt`로 확인한다. 조회 응답의 attempt를 그대로 기대값으로 복사하면 지연 응답 검사가 무력화된다.
4. 반환 명세의 성공 파일만 기존 자산 API에서 회수한다. `verify_bytes`로 실제 응답 바이트와 MIME·길이·해시를 대조한다. 이 함수는 이후 정해질 R2 인증 GET에도 같은 기준으로 사용할 수 있다. 저장 상태나 완료 참조는 Backend의 트랜잭션에서 별도로 확정한다.
5. `check_content_handoff`로 조회와 후속 콘텐츠 반환의 리비전·상품·영업정보·카피·이미지를 대조한다. Backend가 Brief와 현재 승인 영업정보를 확인한 뒤 #54 계약으로 `/post`를 구성한다.

```python
from delivery_receipt import bind_dispatch, delivery_receipt, verify_bytes

binding = bind_dispatch(
    owner_job, photo_asset=photo_asset, submission=image_request,
    job_id=image_job_id, validated_brief=validated_brief,
)
receipt = delivery_receipt(binding, image_status, expected_channel_attempts)
name = "app-512.jpg"
if name in receipt["assets"]:
    verify_bytes(
        receipt["assets"][name], downloaded_bytes,
        content_type=download_content_type, content_length=download_byte_length,
    )
```

`delivery_receipt.py`는 Pillow가 포함된 기존 X-024 검증 환경에서 사용한다. 기본 서비스 import, 공용 의존성 파일, 앱 시작 경로에는 연결하지 않았다. 예제의 R2 메타데이터는 생산자 확인 자료이며 R2 key, 공개 자산 ID, 업로드 인증값은 합의된 저장 후속 단계에서 다룬다.

## 오류 및 재시도

| 상황 | 관측 응답·검사 | 처리 |
| --- | --- | --- |
| 잘못된 인증/범위 | Image 401 `UNAUTHORIZED`, 또는 매핑된 경로 없음 | 매장 범위·서비스 인증 대조 |
| 사진·본문 입력 거부 | 422 `INVALID_PHOTO`, `INVALID_OWNER_JOB`, `INVALID_REQUEST` | 같은 입력의 자동 재접수 보류 |
| 같은 ID에 다른 값 | 409 `JOB_INPUT_CONFLICT` | 기존 입력과 작업 대조 |
| 자산 미도착·변조 | 404 `ARTIFACT_NOT_AVAILABLE`, 무결성 실패 시 500 | 상태를 다시 읽고 원본 보존. 다른 작업에서 파일 대체 금지 |
| 수정 기준 불일치 | 409 `INVALID_REVISION_BASE` | 부모 상태 및 revision·SVG SHA 확인. 이전 확정 버전 보존 |
| 재시도 조건 불일치 | 409 `RETRY_NOT_CONFIRMED_SAFE` 또는 `RETRY_INPUT_CONFLICT` | 현재 시도 상태 조회. 검증된 실패만 같은 채널 재시도 |
| 응답 유실·시간초과·중단 | 클라이언트 오류 또는 `interrupted` | 동일 ID 조회와 결과 대조. 접수/생성을 반복하지 않는다 |
| 연결 검증기 거부 | 예를 들어 `STALE_OR_MISBOUND_IMAGE_RESULT`, `STALE_OR_UNEXPECTED_CHANNEL_ATTEMPT`, `FILE_INTEGRITY_MISMATCH` | 새 Image HTTP 오류 코드를 추가하지 않는다. 보존된 상태·파일을 사용해 원인을 대조한다 |

## 검증

고정 Linux AMD64 이미지에서 네트워크를 차단하고 기존 저장 작업 DB의 사본에 상태·content-handoff·자산 GET만 실행했다. 실제 X-024 자산 8개의 메타데이터와 바이트를 대조했다. 전체 상태와 후속 콘텐츠 JSON 예시를 실제 응답과 비교했다. Backend ID·스냅샷은 모의 값이며 12개 모의 검증 항목은 기존 성공 파일 보존, stale job/attempt, 취소·중단, 실패한 수정, 해시·형식·치수, Brief 출처를 포함한다. [검증 결과 및 전달 명세 예제](verification.json)

팀 저장소 루트에서 실행한다. 기존 X-024 연구 자료와 보존 작업 DB가 포함된 작업공간을 `X024_RESEARCH_ROOT`로 지정한다. DB를 별도 경로에 둘 경우 `--archive-db`에 컨테이너에서 읽을 수 있는 경로를 지정한다. [기존 X-024 비공개 인계 초안](https://github.com/mackievboy/quokka-ai-project/releases/tag/untagged-65bb799c84e9616a1d05)

```sh
docker run --rm --pull=never --platform linux/amd64 --network=none --read-only \
  --tmpfs /tmp:rw,nosuid,nodev --cap-drop ALL --security-opt no-new-privileges \
  --user 10001:10001 \
  --mount type=bind,source="$PWD",target=/review,readonly \
  --mount type=bind,source="$X024_RESEARCH_ROOT",target=/research,readonly \
  --entrypoint python trucksekwon-image-c:x024-art1-rc1-linux-research -B \
  /review/ai_image/tests/verify_x024_saved_host.py --research-root /research
```

실제 Backend #66 워커·서비스 인증·LLM·R2 요청과 GCP 생성은 이 시험의 범위 밖이다.
