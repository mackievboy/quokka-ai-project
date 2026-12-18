# 점주 승인 기반 Instagram 연동 후보

Backend 내부 연동용이다. 두 API 모두 JSON과 `Authorization: Bearer <LLM_SERVICE_TOKEN>`을 사용한다. 기존 HTTP 상태 및 `error.code`에 prepare 결과 필드가 추가된다. Backend는 인증, 승인, 자산 보관 및 영속 상태를 담당하고, LLM은 JPEG 변환, 게시 문구 조립 및 Meta 요청 결과 반환을 담당한다.

## POST /instagram/convert-jpeg

| 요청 필드 | 타입 및 조건 |
| --- | --- |
| `png_base64` | 문자열. 비어 있지 않은 표준 Base64. 원본 PNG 최대 5 MiB, 인코딩 문자열 최대 6,990,508자 |
| `expected_png_sha256` | 문자열. Backend가 확정 PNG에서 계산한 소문자 16진수 SHA-256 64자리 |

16비트 알파 PNG(색상 유형 4·6)와 tRNS가 있는 16비트 회색조·RGB(유형 0·2)는 디코딩 전 HTTP 422 SOURCE_ALPHA_UNSUPPORTED로 거부한다. 불투명 16비트 회색조는 밝기 포화를 피하기 위해 지원 범위에서 제외하고 HTTP 422 SOURCE_PNG_INVALID로 거부한다. IHDR는 최초 청크·13바이트·정확히 한 번이어야 하며 중복 IHDR도 SOURCE_PNG_INVALID로 거부한다. 압축 텍스트·ICC 확장 제한 등 Pillow 디코딩의 ValueError는 기존 변환 오류 코드를 보존하면서 HTTP 422 SOURCE_PNG_INVALID로 반환한다.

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
| `images` | 문자열 배열. 확정 JPEG의 서명된 HTTPS 주소. 1~10장이며 배열 순서를 사용 |
| `stores` | 객체 배열. `images`의 인덱스와 일치. 각 객체에 `name`, `place`, 시간대 포함 `start_at`·`end_at`, `post`, 선택 `short_post`와 최대 5개의 `hashtags`를 전달 |
| `region` | 문자열 또는 생략. 캐러셀에는 `region`과 각 매장의 `short_post`가 필요 |
| 헤더 `Idempotency-Key` | 선택 문자열. 같은 값은 같은 `prepare_request_id`를 얻는다. Backend가 요청 고유성을 관리한다 |

| 응답 필드 | 타입 및 의미 |
| --- | --- |
| `request_id`, `prepare_call_id` | 기존 Backend ID를 반환. 인증 또는 본문 파싱 단계에서 종료되면 생략될 수 있음 |
| `prepare_request_id` | 문자열. 키가 있으면 일정한 값, 없으면 요청별 UUID. 영속 중복 방지는 Backend 책임 |
| `outcome` | `PRECHECK_FAILED`, `META_REJECTED`, `META_UNKNOWN`, `PREPARED` 중 하나 |
| `meta_attempted` | 불리언 또는 `null`. 확인된 전송 증거는 `true`, 요청 단계 전 종료는 `false`, 전송 시도 여부가 불명인 경우는 `null`. Backend도 세 값을 구분해 보존 |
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

아래 JSON은 저장 fixture의 실제 모의 HTTP 응답에서 발췌했다. 성공의 기존 상세 필드와 시각은 생략했다. 전체 응답은 fixture에 있으며 모든 ID는 합성 값이다.

#### PRECHECK_FAILED · HTTP 409

```json
{
  "request_id": "prep-0001",
  "prepare_call_id": "0b6f3c2e-1d4a-4c5b-9e8f-7a6b5c4d3e2f",
  "prepare_request_id": "aa5202b289da5cdba4d8573bf3ed83c70bc32c3332b3b77b803e3e488335f945",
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
  "prepare_request_id": "ca1817a6f74f4f2f332e568c40c6a43f0d327761ac2ad67281576279b01ad317",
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
  "prepare_request_id": "76b4966af9d38e011b86f484fc933321329c90d312ea8bd7dd5e4dfc86eaf38e",
  "outcome": "META_UNKNOWN",
  "meta_attempted": true,
  "meta_request_id": null,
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
  "prepare_request_id": "cd81b9b37252d97124b1b6f8e9d42af223b1381168547b37c4e181924bd047b5",
  "outcome": "PREPARED",
  "meta_attempted": true,
  "meta_request_id": null,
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
- 실패 단계와 상태 코드 일부는 클라이언트 내부 예외와 조회 결과에 있으며 공통 외부 열거형 및 마지막 컨테이너 상태 필드는 협의 중이다. `meta_attempted=null`은 Backend와 합의한 응답 값이다. 현재 응답을 읽을 때는 `null`을 `false`로 취급하지 않는다.
- 확정된 색정보·방향 정책은 아래 지원 기준을 따른다. Pillow 12.3.0에서 검증하며 허용 ICC 목록 밖의 프로파일은 거부한다.
- 사용자 인계에 따르면 세희님이 실제 SNS 출력 표본 3개의 확정 정책 충족을 확인했다. 이번 검증은 합성 입력과 모의 transport를 사용했다. 실제 Meta 게시, R2, 점주 승인부터 게시까지의 운영 E2E는 별도 검증 범위다.


## 확정된 JPEG 색정보 및 방향 정책

무태그 RGB PNG는 서비스 계약상 sRGB로 해석한다. 원본 픽셀 방향·해상도·비율을 유지하고 색변환이나 자동 회전을 수행하지 않는다. 출력은 기존 RGB JPEG이며 입력 메타데이터는 제거한다. Backend가 sRGB를 판정할 때 이 생산자 입력 검증과 무태그 출력 해석을 함께 적용해야 한다.

| PNG 입력 | 허용 기준 |
| --- | --- |
| EXIF 없음 | 허용 |
| eXIf | Classic TIFF II/MM, magic 42, 유효한 IFD 범위·자료형·데이터 길이. orientation이 없거나 SHORT 타입·개수 1·값 1일 때 허용 |
| EXIF orientation 2~8 및 기타 값·타입·손상 | HTTP 422 SOURCE_PNG_INVALID. SubIFDs는 지원 범위 밖으로 거부. IFD 순환·중복 태그·잘린 포인터도 거부 |
| sRGB | 정확히 1바이트, rendering intent 0~3 |
| gAMA | 정확히 4바이트인 PNG 정수값 45455만 허용. 오차 허용 범위 없음 |
| cHRM | 정확히 32바이트. 백색점·원색 xy 정수값이 (31270,32900,64000,33000,30000,60000,15000,6000)과 일치 |
| iCCP | PNG 프로파일 이름 1~79바이트와 압축 방식 0, 정상 종료한 단일 zlib 스트림. 확장된 ICC는 588바이트이며 아래 정규화 해시 허용 목록과 일치 |
| 복수 색정보 | 각 값이 위 기준과 일치해야 한다. sRGB와 iCCP 동시 포함, 같은 메타데이터 청크 중복, 색정보의 IDAT 뒤 배치를 거부 |
| cICP·mDCv·cLLi | 현재 지원 범위 밖이므로 거부 |

ICC 판정은 이름이나 설명을 비교하는 방식으로 대체할 수 없다. LittleCMS가 생성한 기준 sRGB ICC의 전체 내용을 SHA-256으로 검사한다. 프로파일 생성 시각인 24~35번 바이트와 프로파일 ID인 84~99번 바이트만 0으로 정규화한다. 나머지 헤더, 태그 표, 색도 행렬, TRC, 백색점, 색순응 행렬 및 모든 태그 데이터는 허용된 기준 바이트와 일치해야 한다.

검증한 두 기준의 헤더 플랫폼 값은 MSFT와 APPL이며, 색변환 태그의 SHA-256이 동일함을 확인했다. 다른 프로파일 형식으로 표현한 sRGB도 현재 허용 목록에 없으면 422로 거부한다. LittleCMS 변형에 대한 지원 확장은 별도 검증 후 목록에 추가한다.

- MSFT 기준 정규화 SHA-256 `215d9fadbfc938862a82f2633b51fee128b58767f7d7ac55d32cb7e00031bb0d`
- APPL 기준 정규화 SHA-256 `f05e871ae8d9f56127c6d4c5af6e77b7a2980e1fce8c2155188a813b71e323df`

미지원·충돌·손상된 색정보는 HTTP 422 SOURCE_PNG_INVALID로 응답한다. 기존 원본 PNG와 지문은 Backend에서 보존하고 게시 준비를 중단한다. SOURCE_ALPHA_UNSUPPORTED 등의 기존 코드는 유지하며 새 오류 코드는 추가하지 않았다. 아래는 스키마 설명용 응답 예시다.

```json
{"error":{"code":"SOURCE_PNG_INVALID","message":"올바른 PNG 이미지가 아닙니다","fields":[]}}
```

정상 JPEG 응답은 위 응답 필드 표의 6개 필드를 제공한다. 정상·방향 거부·감마 거부의 실제 API 요청/응답은 `tests/fixtures/sns_jpeg.json`에 있다. JPEG 전체 Base64·두 지문·크기·치수의 실측 검증 위치는 `tests/test_instagram_api.py::test_convert_jpeg_converts_webp_derived_png_and_preserves_dimensions`다. Backend 환경변수 LLM_PUBLISH_JPEG_CONVERT_PATH에는 `/instagram/convert-jpeg`를 연결한다.

지원 기준을 정할 때 참고한 PNG 색정보 형식은 [W3C PNG 명세](https://www.w3.org/TR/png/)를 따른다. 위 ICC 허용 목록과 EXIF 지원 범위는 서비스의 보수적인 입력 정책이다.

## Backend에서 사용하는 응답 fixture

파일은 `llm/tests/fixtures/instagram_prepare/`에 있다.

- `responses.json`은 모의 Meta transport와 실제 LLM HTTP API에서 생성한 8개 정상 생산자 사례다. request_identifiers, http_status, response_headers, response_json, expected_backend 및 재호출·재승인 허용 여부, 관련 테스트 위치를 포함한다.
- `availability.json`은 요청한 9개 조합 중 발생 불가인 `META_UNKNOWN / null / 최종 container_id 있음`의 이유를 기록한다. 최종 ID를 확보한 실제 응답은 전송 증거를 true로 만들고 후속 오류에도 보존된다. 임의 ID를 정상 fixture로 만들지 않는다.
- `decoder-negative.json`은 correlation 불일치, 잘못된 타입, 필수 필드 누락, 미등록 필드 및 과대 응답의 합성 데이터다. 미등록 필드 자체의 허용 여부는 소비자의 전방 호환 정책을 따르며, 알려진 필드 검증을 우회하는 근거가 될 수 없다. 과대 응답 fixture는 65,536바이트 제한을 설정한 소비자 시험에 사용한다.
- fixture의 expected_backend는 소비자가 적용해야 할 계약상 기대 결과다. Backend decoder 실행 결과를 의미하지 않는다. 토큰이나 실제 서명 URL은 포함하지 않는다.
- 재현 테스트는 `tests/test_instagram_fixtures.py`다. 기본 실행은 저장 JSON과 실제 API 응답을 비교한다. 의도적 재생성 시에만 QUOKKA_WRITE_FIXTURES=1을 설정한다. 요청 ID는 합성 값이고 시각은 고정 가짜 시계다.

## 30분 서명 GET URL 호환성

prepare의 images 배열은 HTTPS와 hostname이 있어야 하고 user/password를 포함할 수 없다. 서명 쿼리는 파싱·재작성하지 않고 원문 문자열을 Meta 요청의 image_url 폼 필드로 전달한다. 테스트에서 percent escape와 +가 포함된 쿼리가 원문과 같은 것을 확인한다.

url_expires_at에는 서명 URL 중 가장 빠른 실제 만료 시각을 전달한다. 30분 URL은 LLM 수신 시 최소 20분이 남아 있어야 하므로 발급 후 지연을 포함해 판정한다. 최대 prepare 처리 시간은 960초이고 새 Meta 요청은 마감 60초 전까지 시작한다. 시작 시 1,200초 잔여는 허용하고 1,199초는 IMAGE_URL_EXPIRING으로 거부한다. 전달 직전 만료 여부도 재검사한다. Meta의 명시적인 다운로드 실패는 기존 IMAGE_FETCH_FAILED 정책을 따른다.

LLM은 images URL을 직접 다운로드해 자산 지문과 대조하지 않는다. Backend·Infra가 승인 JPEG에서 30분 GET URL을 발급하고 다운로드 바이트의 SHA-256을 승인 지문과 대조해야 한다. 이 문서의 URL 검증은 코드·모의 Meta 수준이며, 실제 VM·서명 발급·다운로드·R2 연동 및 Meta 접근 성공은 공동 검증 대상으로 남아 있다.
