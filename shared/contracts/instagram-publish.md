# 인스타 게시 계약 (LLM ↔ Backend)

- 상태: **초안**. #74에서 합의한 6단계 계약 가운데 Backend가 응답을 검증할 때 필요한 규칙을 모은다.
- 생산자: LLM (`llm/app/publishing/`, #76 `POST /instagram/*`)
- 소비자: Backend (#73 `SNSHTTPAdapter`)
- 기준 코드: #76 `77a0bbe` (`llm/app/publishing/api_schemas.py`, `api.py`, `instagram.py`)
- 이 문서는 지금 **준비 응답(`/instagram/prepare`) 검증 규칙**만 다룬다. 게시·대조·한도 응답과 오류 표는 뒤에 이어서 옮긴다(아래 "남은 것").

## 1. 준비 응답 검증 규칙

`POST /instagram/prepare`가 HTTP 200으로 돌려준 본문을 Backend가 받을 때 확인할 것이다.
하나라도 맞지 않으면 **이 준비 결과를 쓰지 않는다**. 준비는 게시 요청을 보내지 않으므로 올라간 것은 없고, 만들어진 컨테이너는 24시간 뒤 Meta에서 만료된다.

### 1.1 칸과 값

| 칸 | 타입 | 규칙 |
|---|---|---|
| `result` | 문자열 | `"prepared"`만 |
| `request_id` | 문자열 | 요청의 `request_id`와 같음 |
| `prepare_call_id` | 문자열 | 요청의 `prepare_call_id`와 같음 (UUID 문자열 표기) |
| `account_id` | 문자열 | 숫자만 1~32자 (`^[0-9]{1,32}$`). Backend가 아는 게시 계정과 같음 |
| `container_id` | 문자열 | 숫자만 1~32자 (`^[0-9]{1,32}$`) |
| `included_indexes` | 정수 목록 | 1개 이상. 아래 1.2 |
| `excluded_images` | 객체 목록 | 0개 이상. 아래 1.2 |
| `single_image_fallback` | 불리언 | 아래 1.3 |
| `caption` | 문자열 | 실제로 Meta에 넣은 최종 게시글 전체. 비어 있지 않음, 최대 2,200자 |
| `prepared_at` | 시각 (UTC, ISO 8601) | 최종 컨테이너를 만든 시각 |
| `execution_finished_at` | 시각 (UTC, ISO 8601) | 이 호출이 보낸 Meta 요청이 모두 끝난 뒤의 LLM 서버 시각 |
| `expires_at` | 시각 (UTC, ISO 8601) | `prepared_at` + 24시간 (Meta 컨테이너 만료) |

- 위에 없는 칸이 오면 무시한다. 칸이 빠지면 맞지 않는 것으로 본다.

### 1.2 사진 위치 (`included_indexes`, `excluded_images`)

위치는 **요청 `images`의 순서(0부터)** 다. 사진 주소는 응답에 넣지 않는다.

- 모든 위치는 `0 ≤ index < len(images)`.
- `included_indexes`: 1개 이상, 중복 없음, 작은 수부터 차례대로(받은 순서).
- `excluded_images[].index`: 중복 없음, 작은 수부터 차례대로.
- 두 목록은 **겹치지 않고, 합치면 `0 … len(images)-1` 전체**다.
- `excluded_images[]` 한 항목:

  | 칸 | 규칙 |
  |---|---|
  | `index` | 위 규칙 |
  | `reason` | 지금은 `"image_rejected"` 하나 (Meta가 사진 내용 code로 거절). 모르는 값이 오면 맞지 않는 것으로 본다 |
  | `http_status` | 정수 또는 `null` |
  | `meta_code` | 정수 또는 `null` |
  | `meta_subcode` | 정수 또는 `null` |

  성공 응답에서는 세 숫자 칸이 값 없이 `null`로 올 수 있다. 검증기는 `null`을 받아야 한다.

### 1.3 1장 게시로 바뀜 (`single_image_fallback`)

| 요청 `images` | 남은 사진 | `single_image_fallback` | 게시 형태 |
|---|---|---|---|
| 1장 | 1장 | `false` | 1장 게시 |
| 2장 이상 | 2장 이상 | `false` | 캐러셀 |
| 2장 이상 | 1장 | `true` | 1장 게시 (남은 가게의 `post`로 글을 씀) |

- 요청이 1장인데 `true`면 맞지 않는다.
- 2장 이상 요청에서 `len(included_indexes) == 1`이면 반드시 `true`, 2개 이상이면 반드시 `false`.

### 1.4 시각

- 모두 시간대가 붙은 시각이다.
- `prepared_at ≤ execution_finished_at ≤ deadline_at` (`deadline_at`은 요청 값)
  - LLM은 `deadline_at`(또는 받은 때부터 960초 중 이른 쪽)을 넘긴 준비를 성공으로 답하지 않는다.
  - 두 서버의 시계가 다르므로 비교할 때 **허용 폭**을 둔다. 값은 Backend와 정한다 (남은 것 ①).
- `expires_at == prepared_at + 24시간`
  - Backend 승인 만료가 더 이르면 Backend가 더 이른 쪽을 쓴다(어댑터가 이미 함). LLM 값은 Meta 만료만 뜻한다.

## 2. 지켜야 할 것 (보안)

- 응답과 로그에 **사진 주소·토큰·Meta 원문 메시지·`fbtrace_id`를 넣지 않는다**. 사진은 위치로만 가리킨다.
- `caption`은 점주가 확인한 글에 가게 줄·해시태그만 붙인 것이다. LLM이 내용을 고치지 않는다.
- 인증은 서비스 토큰으로 한다. 응답의 식별자는 대조용이며 인증 수단이 아니다.

## 3. 남은 것

| # | 내용 | 누구와 |
|---|---|---|
| ① | 1.4의 시계 오차 허용 폭 | Backend |
| ② | `/publish`가 4xx + `media_publish_sent:false` + 돌려준 네 값(`account_id`·`container_id`·`plan_hash`·`send_id`)이 claim과 같으면 "안 보냄"으로 받을지, 어느 code부터 받을지 ([#73 댓글](https://github.com/mackievboy/quokka-ai-project/pull/73#issuecomment-7616641813)) | Backend |
| ③ | 게시·대조·한도 응답 검증 규칙과 오류 표를 이 문서로 옮기기 | LLM |
