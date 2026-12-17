# 점주 승인 기반 Instagram 연동 후보

Backend 내부 연동용이다. 두 API 모두 JSON과 `Authorization: Bearer <LLM_SERVICE_TOKEN>`을 사용한다. 기존 HTTP 상태 및 `error.code`에 prepare 결과 필드가 추가된다. Backend는 인증, 승인, 자산 보관 및 영속 상태를 담당하고, LLM은 JPEG 변환, 게시 문구 조립 및 Meta 요청 결과 반환을 담당한다.

## POST /instagram/convert-jpeg

| 요청 필드 | 타입 및 조건 |
| --- | --- |
| `png_base64` | 문자열. 비어 있지 않은 표준 Base64. 원본 PNG 최대 5 MiB, 인코딩 문자열 최대 6,990,508자 |
| `expected_png_sha256` | 문자열. Backend가 확정 PNG에서 계산한 소문자 16진수 SHA-256 64자리 |

16비트 알파 PNG(색상 유형 4·6)는 디코딩 전 HTTP 422 SOURCE_ALPHA_UNSUPPORTED로 거부한다. 압축 텍스트·ICC 확장 제한 등 Pillow 디코딩의 ValueError는 기존 변환 오류 코드를 보존하면서 HTTP 422 SOURCE_PNG_INVALID로 반환한다.

입력은 단일 프레임의 불투명 PNG이며 한 변 최대 8,192픽셀, 전체 최대 16,000,000픽셀이다. PNG 청크 길이와 CRC를 검사하며 길이가 0인 IEND가 파일 끝에 있어야 한다. 변환 시 자르기, 여백 추가, 확대를 금지한다. 허용 비율은 4:5부터 1.91:1까지이며 `width * 5 < height * 4` 또는 `width * 100 > height * 191`이면 거부한다. JPEG는 quality 92, subsampling 0으로 인코딩하며 최대 8,000,000바이트다.

HTTP 200의 `Cache-Control`은 `no-store`다.

| 응답 필드 | 타입 및 의미 |
| --- | --- |
| `jpeg_base64` | 문자열. 변환된 JPEG 바이트의 표준 Base64 |
| `source_png_sha256`, `jpeg_sha256` | 문자열. 원본 PNG와 출력 JPEG 각각의 SHA-256 |
| `byte_length` | 정수. Base64 인코딩 전 JPEG 바이트 수 |
| `width`, `height` | 정수. 보존한 원본 치수 |

HTTP 400은 `INVALID_REQUEST`, 401은 `UNAUTHORIZED`, 503은 서비스 토큰 설정 또는 변환기 사용 불가 시 `SERVICE_UNAVAILABLE`이다. HTTP 422는 `SOURCE_HASH_MISMATCH`, `SOURCE_PNG_INVALID`, `SOURCE_TOO_LARGE`, `SOURCE_ALPHA_UNSUPPORTED`, `PUBLISH_IMAGE_UNSUPPORTED`다. `PUBLISH_IMAGE_UNSUPPORTED`는 비율 위반 또는 출력 게시 규격 위반을 나타낸다.

Backend는 Base64 디코딩 전후 크기, JPEG 매직 헤더·EOI, 재디코딩 치수, RGB/sRGB, EXIF 방향, 비율 및 해시를 독립 검증한다. PNG와 JPEG의 해시·치수·크기를 연결해 기록하고 R2에 저장한다. HTTP 412가 발생하면 기존 객체의 바이트를 대조한다. 미리보기, 승인, 게시에서 동일한 JPEG 자산을 재사용한다.

## POST /instagram/prepare

점주 승인 및 Backend의 prepare 시작 기록 커밋 뒤 호출한다. LLM은 Meta 컨테이너를 만들고 상태를 확인한다. 게시 실행에는 별도 `/instagram/publish` 요청이 필요하다.

| 입력 | 타입 및 의미 |
| --- | --- |
| `request_id` | 문자열. Backend 요청 추적 ID |
| `prepare_call_id` | UUID. Backend가 개별 호출마다 생성하는 식별자 |
| `deadline_at`, `url_expires_at` | 시간대 포함 날짜·시각 문자열. 각각 응답 마감과 이미지 URL 중 가장 빠른 만료 시각 |
| `images` | 문자열 배열. 확정 JPEG의 서명된 HTTPS 주소. 1장 이상이며 배열 순서를 사용 |
| `stores` | 객체 배열. `images`의 인덱스와 일치. 각 객체에 `name`, `place`, 시간대 포함 `start_at`·`end_at`, `post`, 선택 `short_post`와 최대 5개의 `hashtags`를 전달 |
| `region` | 문자열 또는 생략. 캐러셀에는 `region`과 각 매장의 `short_post`가 필요 |
| 헤더 `Idempotency-Key` | 선택 문자열. 같은 값은 같은 `prepare_request_id`를 얻는다. Backend가 요청 고유성을 관리한다 |

| 응답 필드 | 타입 및 의미 |
| --- | --- |
| `request_id`, `prepare_call_id` | 기존 Backend ID를 반환. 인증 또는 본문 파싱 단계에서 종료되면 생략될 수 있음 |
| `prepare_request_id` | 문자열. 키가 있으면 일정한 값, 없으면 요청별 UUID. 영속 중복 방지는 Backend 책임 |
| `outcome` | `PRECHECK_FAILED`, `META_REJECTED`, `META_UNKNOWN`, `PREPARED` 중 하나 |
| `meta_attempted` | 불리언 또는 `null`. 확인된 전송 증거는 `true`, 요청 단계 전 종료는 `false`, 증거 없이 요청 결과가 불명인 경우는 후보 구현에서 `null` |
| `meta_request_id` | 문자열 또는 `null`. 실제 응답의 마지막 비어 있지 않은 `x-fb-request-id`. 실패 뒤에도 이미 확보한 값을 보존 |
| `container_id` | 숫자로 이루어진 문자열 또는 `null`. 확보한 최종 컨테이너 ID만 반환하며 캐러셀 자식 ID는 제외. `PREPARED`에는 필수 |
| `error_code` | 문자열 또는 `null`. 실패에서는 기존 `error.code`와 동일하며 성공에서는 `null` |

성공 응답의 `result=prepared`, `account_id`, `included_indexes`, `excluded_images`, `single_image_fallback`, `caption`, `prepared_at`, `execution_finished_at`, `expires_at`도 유지한다. 기존 오류의 `error.message`, `error.fields`와 해당 시점에 확보한 `execution_finished_at`, 오류 세부 정보도 유지한다. `media_publish_sent`는 publish에 한정된다.

| Outcome | 판정 및 기존 HTTP 상태·코드 예 |
| --- | --- |
| `PRECHECK_FAILED` | Meta 요청 없이 종료. 400 `INVALID_REQUEST`, 401 `UNAUTHORIZED`, 409 `DEADLINE_TOO_CLOSE`·`IMAGE_URL_EXPIRING`, 422 `CAPTION_INVALID`, 503 `SERVICE_UNAVAILABLE` 등 |
| `META_REJECTED` | Meta의 명시적 거절을 확인. 424 `META_REJECTED` 또는 422 `IMAGES_REJECTED`·`IMAGE_FETCH_FAILED`·`CAPTION_INVALID` 등 |
| `META_UNKNOWN` | 요청 전송 또는 결과를 확정할 수 없거나 컨테이너 준비 결과를 확인하지 못함. 424 `META_UNAVAILABLE`, 409 `CONTAINER_NOT_READY`, 422 `IMAGE_CONTAINER_FAILED`, 500 `INTERNAL_ERROR` 등. 잘못된 Meta 응답은 기존 HTTP·`error.code`와 별개로 이 outcome을 받을 수 있음 |
| `PREPARED` | HTTP 200. 최종 컨테이너가 준비됐고 실제 ID를 확보 |

`meta_attempted=true`는 앞선 Meta 응답 수신 또는 요청 헤더 쓰기 완료로 확인한다. 요청 헤더 쓰기 완료는 Meta 응용 프로그램이 요청을 처리했다는 보장이 없다. 프록시 CONNECT, 인증 단계 진입, HTTP 상태 코드만으로 전송을 판정하지 않는다. 추적이 없거나 부분 쓰기의 결과를 확인할 수 없으면 `null`을 반환할 수 있다. 앞선 요청에서 전송이 확인된 경우 이후 요청의 타임아웃이나 응답 유실에도 `true`를 보존한다.

### 모의 HTTP 응답에서 기록한 예시

아래 JSON은 `test_instagram_api.py`에서 캡처한 응답의 발췌이며 시각과 성공의 기존 상세 필드는 생략했다. 모든 ID는 테스트 값이다.

#### PRECHECK_FAILED · HTTP 409

```json
{
  "request_id": "prep-0001",
  "prepare_call_id": "0b6f3c2e-1d4a-4c5b-9e8f-7a6b5c4d3e2f",
  "prepare_request_id": "35d4df8f41fda99f9492ba3804c48dba358ef62488c3f081892876e316cafec7",
  "outcome": "PRECHECK_FAILED",
  "meta_attempted": false,
  "meta_request_id": null,
  "container_id": null,
  "error_code": "DEADLINE_TOO_CLOSE",
  "error": {
    "code": "DEADLINE_TOO_CLOSE",
    "message": "마감 시각이 가까워 준비를 시작하지 않았습니다",
    "fields": []
  }
}
```

#### META_REJECTED · HTTP 424

```json
{
  "request_id": "prep-0001",
  "prepare_call_id": "0b6f3c2e-1d4a-4c5b-9e8f-7a6b5c4d3e2f",
  "prepare_request_id": "d19ff106-c414-44d6-a786-17243ed8d87e",
  "outcome": "META_REJECTED",
  "meta_attempted": true,
  "meta_request_id": null,
  "container_id": null,
  "error_code": "META_REJECTED",
  "error": {
    "code": "META_REJECTED",
    "message": "Meta가 요청을 거절했습니다",
    "fields": [],
    "meta": {
      "http_status": 400,
      "code": 190,
      "subcode": 463
    }
  }
}
```

#### META_UNKNOWN · HTTP 424

```json
{
  "request_id": "prep-0001",
  "prepare_call_id": "0b6f3c2e-1d4a-4c5b-9e8f-7a6b5c4d3e2f",
  "prepare_request_id": "f0a4a975-41ee-4744-8246-7d9f81f519e7",
  "outcome": "META_UNKNOWN",
  "meta_attempted": true,
  "meta_request_id": "created-id",
  "container_id": "400",
  "error_code": "META_UNAVAILABLE",
  "error": {
    "code": "META_UNAVAILABLE",
    "message": "Meta에 일시적으로 연결할 수 없습니다",
    "fields": []
  }
}
```

#### PREPARED · HTTP 200

```json
{
  "request_id": "prep-0001",
  "prepare_call_id": "0b6f3c2e-1d4a-4c5b-9e8f-7a6b5c4d3e2f",
  "prepare_request_id": "44a3effd-c0b1-424d-a42e-67c1e8762b72",
  "outcome": "PREPARED",
  "meta_attempted": true,
  "meta_request_id": "actual-id",
  "container_id": "400",
  "error_code": null,
  "result": "prepared"
}
```

## 승인, 복구, 미확정 사항

- 승인 발급자 본인만 철회할 수 있다. Backend는 account/store 소유권과 승인 발급자 일치를 확인하고, `sending`, `unknown`, `published_id_unknown`, `published`의 철회를 HTTP 409로 차단한다.
- prepare 시작 이력이 없는 승인만 만료 또는 철회 이력을 보존한 뒤 동일 리비전으로 재승인할 수 있다. 시작 기록이 한번이라도 커밋된 `(account_id, job_id, revision, sns_attempt)`의 신규 승인은 결과와 관계없이 차단한다.
- Backend는 실패 이력을 보존한다. `PRECHECK_FAILED`도 자동 재호출하지 않는다. 별도 복구 API가 합의될 때까지 수동 복구 경로도 열지 않는다. `META_UNKNOWN`에는 조회 기반 reconcile만 허용하며 자동 재호출, 재승인, 재게시를 차단한다.
- 최종 컨테이너 ID를 얻지 못한 `META_UNKNOWN`은 기존 reconcile을 호출할 수 없다. `PUBLISHED`인데 게시물 `media_id`가 없어도 게시 사실을 보존하고 재게시하지 않는다. reconcile은 상태를 조회하며 `media_id` 복구를 보장하지 않는다.
- 실패 단계와 상태 코드 일부는 클라이언트 내부 예외와 조회 결과에 있으며 공통 외부 열거형 및 마지막 컨테이너 상태 필드는 협의 중이다. `meta_attempted=null`을 Backend의 최종 응답 계약에서 허용할지도 협의 대상이다. 현재 응답을 읽을 때는 `null`을 `false`로 취급하지 않는다.
- ICC 변환, 비표준 감마 및 EXIF 방향 처리 정책은 협의 대상이다. 후보의 RGB 변환 및 메타데이터 제거 경로만으로 sRGB 색 보정이나 방향 보존을 보장할 수 없다. Pillow 12.3.0은 검증에 사용한 후보 버전이다.
- 실물 JPEG 표본 검증은 세희님의 기존 표본 1건에서 수행했다. 실제 Meta 게시, R2, 점주 승인부터 게시까지의 운영 E2E는 별도 검증 범위다.
