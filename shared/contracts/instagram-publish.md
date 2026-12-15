# 인스타 게시 계약 (LLM ↔ Backend)

- 상태: **합의** ([#88](https://github.com/mackievboy/quokka-ai-project/pull/88) 병합 `fc67bfd`, Backend 승인). #74에서 합의한 6단계 계약 가운데 Backend가 응답을 검증할 때 필요한 규칙을 모은다.
- 버전: **v1**. 바꿀 때의 규칙은 9절.
- 생산자: LLM (`llm/app/publishing/`, #76 `/instagram/*`)
- 소비자: Backend (#73 `SNSHTTPAdapter`)
- 기준 코드: main `3a1ff68` (#75 `d161750`, #76 `3a1ff68` 머지) (`llm/app/publishing/api_schemas.py`, `api.py`, `instagram.py`)
- 배경과 결정 이유: [`llm/docs/instagram-publish-proposal.md`](../../llm/docs/instagram-publish-proposal.md) (#74). 이 문서와 다르면 이 문서와 코드를 따른다.

## 1. 공통

### 1.1 경로

| Method·경로 | 하는 일 | 공개 게시 | 자동 재전송 |
|---|---|---|---|
| GET `/instagram/limit` | 남은 게시 한도 조회 | 없음 | 켜도 됨 |
| POST `/instagram/prepare` | 최종 컨테이너를 FINISHED까지 만들고 멈춤 | 없음 | **끔** |
| POST `/instagram/publish` | 준비한 컨테이너 게시 | 있음 | **끔** |
| POST `/instagram/reconcile` | 컨테이너 상태 한 번 읽기 | 없음 | 켜도 됨 |

- LLM 서비스 내부 전용이다. Backend만 부른다.
- `/publish`는 Backend가 `sending`을 커밋한 뒤 **한 번만** 부른다. 프록시와 HTTP 클라이언트의 자동 재전송을 끈다.

### 1.2 서비스 인증

- 요청 헤더 `Authorization: Bearer <LLM_SERVICE_TOKEN>`.
- LLM 서버에 토큰이 설정되지 않았거나 32자보다 짧으면 → `503 SERVICE_UNAVAILABLE` (모든 `/instagram/*`가 닫힘).
- 헤더가 없거나 토큰이 틀리면 → `401 UNAUTHORIZED`.
- 응답의 식별자(`request_id`, `account_id` 등)는 대조용이며 인증 수단이 아니다.

### 1.3 오류 응답 모양

```json
{
  "error": {
    "code": "IMAGE_FETCH_FAILED",
    "message": "Meta가 사진을 가져오지 못했습니다",
    "fields": [],
    "meta": {"http_status": 400, "code": 9004, "subcode": 2207052},
    "indexes": [1]
  },
  "request_id": "prep-0001",
  "prepare_call_id": "(요청 값 그대로)",
  "execution_finished_at": "2026-12-16T08:10:02Z"
}
```

| 칸 | 있을 때 | 뜻 |
|---|---|---|
| `error.code` | 항상 | 6절 표의 code |
| `error.message` | 항상 | code마다 정해진 안내 문장. 요청 값·Meta 원문을 넣지 않는다 |
| `error.fields` | 항상 | 문제가 있는 요청 칸. 특정할 수 없으면 `[]` |
| `error.meta` | Meta가 준 값이 있을 때 | `{http_status, code, subcode}`, 각각 정수 또는 `null` |
| `error.indexes` | 준비를 멈추게 한 사진이 있을 때 | 요청 `images` 위치 (`IMAGE_FETCH_FAILED`, `IMAGE_CONTAINER_FAILED`, `CONTAINER_NOT_READY`) |
| `error.excluded_images` | `IMAGES_REJECTED`일 때 | 2.2와 같은 항목 목록 |
| 식별자 (맨 위) | 경로마다 다름 (아래) | 요청 값을 그대로 돌려준다 |
| `execution_finished_at` | 준비 오류 | 2.1과 같은 뜻 |
| `media_publish_sent` | `/publish` 오류 | 3.3 |

- 값이 없는 칸은 응답에서 뺀다(`null`로 넣지 않는다).
- 식별자를 넣는 경우와 빼는 경우는 1.4를 본다.

### 1.4 오류별로 돌려주는 칸

경로별 식별자 묶음:

| 경로 | 식별자 |
|---|---|
| `/prepare` | `request_id`, `prepare_call_id`, `execution_finished_at` |
| `/publish` | `account_id`, `container_id`, `plan_hash`, `send_id` |
| `/reconcile` | `account_id`, `container_id` |
| `/limit` | 없음 |

| 경우 | HTTP·code | `/prepare` | `/publish` | `/reconcile` | `/limit` |
|---|---|---|---|---|---|
| 서비스 토큰이 서버에 설정되지 않음 | 503 `SERVICE_UNAVAILABLE` | 없음 | `media_publish_sent: false`만 | 없음 | 없음 |
| 토큰이 없거나 틀림 | 401 `UNAUTHORIZED` | 없음 | `media_publish_sent: false`만 | 없음 | 없음 |
| 요청을 해석하지 못함 (JSON·칸 모양) | 400 `INVALID_REQUEST` | 없음 | `media_publish_sent: false`만 | 없음 | 해당 없음 |
| 모양은 맞지만 칸끼리 맞지 않음 (가게 수 ≠ 사진 수 등) | 400 `INVALID_REQUEST` | 식별자 | 해당 없음 | 해당 없음 | 해당 없음 |
| Meta 설정(`IG_*`)이 없음 | 503 `SERVICE_UNAVAILABLE` | 식별자 | 식별자 + `media_publish_sent: false` | 식별자 | 없음 |
| 409·422·424 | 6절 표 | 식별자 | 식별자 + `media_publish_sent` (3.3) | 식별자 | 없음 |
| 예상 밖 오류 | 500 `INTERNAL_ERROR` | 없음 | 없음 (`media_publish_sent`도 없음) | 없음 | 없음 |

- 서비스 토큰은 요청 본문을 읽기 전에 검사한다. 그래서 토큰 미설정 503과 401에는 돌려줄 식별자가 없다. 해석하지 못한 요청과 500에도 지어내 채우지 않는다.
- 같은 503이라도 Meta 설정 미비는 본문을 읽은 뒤에 나므로 식별자가 있다.
- Backend 검증 규칙
  - 식별자가 있으면 요청 값과 같아야 한다.
  - 식별자가 빠져도 되는 것은 위 표에서 "없음"인 경우뿐이다. 그 밖의 응답에서 빠지거나 값이 다르면 맞지 않는 응답이고, `/publish`면 결과 불명으로 본다.

### 1.5 시간과 자동 재전송

| 경로 | LLM 쪽 상한 | Backend 호출 timeout | 사이 프록시 timeout | 자동 재전송 |
|---|---|---|---|---|
| `/prepare` | 받은 때부터 960초와 `deadline_at` 중 이른 쪽. 새 Meta 요청은 끝 60초 전까지만 | 1,020초 (= `deadline_at` + 60초, 초기 검증값) | 1,020초보다 길게. 격리 시험값 1,050초 | **끔** |
| `/publish` | 150초 | 180초 (초기 검증값) | 180초보다 길게. 격리 시험값 210초 | **끔** |
| `/reconcile` | Meta 요청 1번 (연결 10초·읽기 60초) | 180초 | 180초보다 길게. 격리 시험값 210초 | 켜도 됨 |
| `/limit` | Meta 요청 1번 (연결 10초·읽기 60초) | 180초 | 180초보다 길게. 격리 시험값 210초 | 켜도 됨 |

- 자동 재전송을 끈다는 것은, `/prepare`·`/publish`에서 연결 끊김·timeout·5xx·프록시 오류 등 어떤 경우에도 프록시와 Backend HTTP 클라이언트가 같은 요청을 다시 보내지 않는다는 뜻이다.
- 다시 부를지는 Backend가 정한다.
  - `/prepare`: 6절의 "자동 1번 다시 준비"에 해당할 때만 새 `prepare_call_id`로 부른다.
  - `/publish`: v1에서는 같은 게시 요청에 대해 **다시 부르지 않는다.** 새 `send_id`를 발급하거나 `CONTAINER_EXPIRED` 뒤 컨테이너를 다시 준비한 경우에도 마찬가지다. Backend 쪽 timeout이나 해석할 수 없는 응답은 `unknown`으로 두고 `/reconcile`로 확인한다.
  - 미전송 응답(3.4)은 기록과 원인 확인에 쓴다. 다시 올릴지는 Backend가 정하며 자동 재게시는 하지 않는다. 새 `send_id`로 다시 부르는 예외는 다음 버전 후보다(8절).
- 1,020초·180초는 초기 검증값이며 실측한 뒤 조정한다.
- Infra 격리 시험 (2026-12-14, 개발 VM과 같은 NGINX 1.30.8 + #73 Backend 어댑터, 실제 Meta 호출 없음. [결과](https://github.com/mackievboy/quokka-ai-project/pull/76#issuecomment-7687578427))
  - 프록시 timeout을 위 "격리 시험값"으로 두고 `nginx -t`가 통과했다. `/reconcile`·`/limit`은 격리 HTTPS에서 200을 받았다.
  - 자동 재전송을 끈 상태에서, LLM 쪽이 요청을 받은 뒤 연결 끊김·읽기 timeout·503을 내도 `/prepare`·`/publish` 모두 LLM 호출은 1번이었고 Backend는 결과 불명으로 처리했다. 재전송을 켠 비교 시험에서는 2번이었다.
  - 격리 시험값은 개발 경로를 연결한 뒤 실제 설정에서 다시 확인하고 정한다(8절 ④).

## 2. 준비 (`POST /instagram/prepare`)

`/instagram/prepare`가 HTTP 200으로 돌려준 본문을 Backend가 받을 때 확인할 것이다.
하나라도 맞지 않으면 **이 준비 결과를 쓰지 않는다**. 준비는 게시 요청을 보내지 않으므로 올라간 것은 없고, 만들어진 컨테이너는 24시간 뒤 Meta에서 만료된다.

### 2.1 칸과 값

| 칸 | 타입 | 규칙 |
|---|---|---|
| `result` | 문자열 | `"prepared"`만 |
| `request_id` | 문자열 | 요청의 `request_id`와 같음 |
| `prepare_call_id` | 문자열 | 요청의 `prepare_call_id`와 같음 (UUID 문자열 표기) |
| `account_id` | 문자열 | 숫자만 1~32자 (`^[0-9]{1,32}$`). Backend가 아는 게시 계정과 같음 |
| `container_id` | 문자열 | 숫자만 1~32자 (`^[0-9]{1,32}$`) |
| `included_indexes` | 정수 목록 | 1개 이상. 아래 2.2 |
| `excluded_images` | 객체 목록 | 0개 이상. 아래 2.2 |
| `single_image_fallback` | 불리언 | 아래 2.3 |
| `caption` | 문자열 | 실제로 Meta에 넣은 최종 게시글 전체. 비어 있지 않음, 최대 2,200자 |
| `prepared_at` | 시각 (UTC, ISO 8601) | 최종 컨테이너를 만든 시각 |
| `execution_finished_at` | 시각 (UTC, ISO 8601) | 이 호출이 보낸 Meta 요청이 모두 끝난 뒤의 LLM 서버 시각 |
| `expires_at` | 시각 (UTC, ISO 8601) | `prepared_at` + 24시간 (Meta 컨테이너 만료) |

- 위에 없는 칸이 오면 무시한다(준비 성공 응답에만 해당). 칸이 빠지면 맞지 않는 것으로 본다.

### 2.2 사진 위치 (`included_indexes`, `excluded_images`)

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

### 2.3 1장 게시로 바뀜 (`single_image_fallback`)

| 요청 `images` | 남은 사진 | `single_image_fallback` | 게시 형태 |
|---|---|---|---|
| 1장 | 1장 | `false` | 1장 게시 |
| 2장 이상 | 2장 이상 | `false` | 캐러셀 |
| 2장 이상 | 1장 | `true` | 1장 게시 (남은 가게의 `post`로 글을 씀) |

- 요청이 1장인데 `true`면 맞지 않는다.
- 2장 이상 요청에서 `len(included_indexes) == 1`이면 반드시 `true`, 2개 이상이면 반드시 `false`.

### 2.4 시각

- 모두 시간대가 붙은 시각이다.
- `prepared_at ≤ execution_finished_at ≤ deadline_at` (`deadline_at`은 요청 값)
  - LLM은 `deadline_at`(또는 받은 때부터 960초 중 이른 쪽)을 넘긴 준비를 성공으로 답하지 않는다.
  - 두 서버의 시계가 다르므로 비교할 때 **허용 폭**을 둔다. 값은 Backend·Infra가 정한다 (8절 ①).
- `expires_at == prepared_at + 24시간`
  - Backend 승인 만료가 더 이르면 Backend가 더 이른 쪽을 쓴다. LLM 값은 Meta 만료만 뜻한다.

### 2.5 준비 오류

준비는 게시 요청을 보내지 않으므로 **어떤 오류든 올라간 것은 없다.** LLM이 오류로 답했다면 그 준비는 끝난 것이다.
code별 뜻은 6절 표를 본다.

## 3. 게시 (`POST /instagram/publish`)

### 3.1 요청

| 칸 | 규칙 |
|---|---|
| `account_id` | 숫자만 1~32자 |
| `container_id` | 숫자만 1~32자 |
| `plan_hash` | `^[A-Za-z0-9._:+/=-]{1,256}$` |
| `send_id` | `^[A-Za-z0-9._:-]{1,128}$` |

- 네 값은 Backend가 `sending`에 커밋한 값이다. 모르는 칸이 있으면 `400 INVALID_REQUEST`.
- LLM은 보내기 전에 차례대로 확인하고, 하나라도 맞지 않으면 게시 요청을 보내지 않는다(`media_publish_sent: false`).
  1. `account_id`가 LLM에 설정된 게시 계정과 같은지 → 아니면 `ACCOUNT_MISMATCH`
  2. 같은 프로세스에서 같은 컨테이너를 게시 중이 아닌지 → 아니면 `PUBLISH_IN_PROGRESS`
  3. 컨테이너 상태 → `PUBLISHED`면 보내지 않고 `already_published`, `EXPIRED`·`ERROR`면 `CONTAINER_EXPIRED`, `FINISHED`가 아니면 `CONTAINER_NOT_READY`

### 3.2 응답 (200)

| 칸 | 규칙 |
|---|---|
| `result` | 아래 셋 중 하나 |
| `account_id`, `container_id`, `plan_hash`, `send_id` | 요청 값과 같음 |
| `media_id` | `result == "published"`일 때만 있음. 숫자 문자열 |

| `result` | 뜻 | Backend 상태 (#74) |
|---|---|---|
| `published` | 올라감. `media_id` 있음 | `published` |
| `already_published` | 보내기 전에 보니 이미 PUBLISHED. 다시 보내지 않았고 게시물 ID는 모름 | `published_id_unknown` |
| `uncertain` | 보냈지만 결과를 모름 (응답 없음·5xx·처음 보는 code·끝 시각에 끊김 등) | `unknown`. `/reconcile`로 확인 |

- `already_published`·`uncertain`에는 `media_id`가 없다. 있으면 맞지 않는다.

### 3.3 게시 오류와 `media_publish_sent`

`media_publish_sent`는 **이번 호출이 게시 요청을 보냈는지**만 뜻한다. 앞선 `sending`·`unknown` 기록을 지우지 않고, 같은 계획이 올라가지 않았다고 확정하지도 않는다.

| `media_publish_sent` | code | 뜻 |
|---|---|---|
| `false` | `INVALID_REQUEST`, `UNAUTHORIZED`, `SERVICE_UNAVAILABLE`, `ACCOUNT_MISMATCH`, `PUBLISH_IN_PROGRESS`, `CONTAINER_EXPIRED`, `CONTAINER_NOT_READY`, `META_REJECTED`, `META_UNAVAILABLE` | 보내기 전에 멈춤. `META_*`는 보내기 전 상태 확인에서 난 오류다 |
| `true` | `PUBLISH_LIMIT_REACHED`, `PUBLISH_REJECTED` | 보냈고, Meta가 확인된 거절 code로 답함. 자동으로 다시 게시하지 않는다 |
| 없음 | `INTERNAL_ERROR` (500) | 보냈는지 판별할 수 없음 → Backend는 결과 불명(`unknown`)으로 본다 |

- 거절로 인정하는 Meta code·subcode (그 밖의 거절은 `uncertain`):

  | code | (code, subcode) |
  |---|---|
  | `PUBLISH_LIMIT_REACHED` | (9, 2207042) 하루 게시 한도 초과 |
  | `PUBLISH_REJECTED` | (4, 2207051) 스팸 판단, (25, 2207050) 계정 제한, (9007, 2207027) 게시할 수 있는 상태 아님, (-2, 2207020) 컨테이너 만료 |

- `media_publish_sent: false`인 응답 가운데 Backend가 "이번 호출 미전송"으로 믿는 것은 **3.4에 열거된 응답**뿐이다(409·424와 Meta 설정 누락 503). 미전송 판정 기준과 code 목록은 #88에서 합의했고, 상태 이름·전이는 Backend가 정한다. Backend가 3.4를 구현하기 전까지는 200이 아닌 `/publish` 응답을 모두 결과 불명으로 본다.

### 3.4 Backend가 믿어도 되는 경우

> 믿는 조건과 code 목록은 #88에서 합의했다. 아래 "상태 이름과 이동" 표는 LLM 제안이며 상태 이름·전이는 Backend가 정한다. Backend가 구현하기 전까지는 3.3 마지막 줄대로 200이 아닌 `/publish` 응답을 모두 결과 불명으로 본다.

**공통 조건.** 아래를 모두 만족할 때만 "이번 호출 미전송" 또는 "게시 거절"로 믿는다. 하나라도 아니면 결과 불명이다.

1. HTTP 상태가 6절 표에서 그 code의 상태와 같다.
2. 본문이 1.3의 LLM 오류 모양 JSON이다. 프록시가 만든 HTML·빈 본문·다른 모양은 결과 불명이다.
3. `media_publish_sent`가 아래 표의 값과 같다.
4. 식별자 4개(`account_id`, `container_id`, `plan_hash`, `send_id`)가 **모두 있고** 요청 값과 같다.

**식별자가 없는 응답은 믿지 않는다.** 1.4 표에서 식별자 없이 `media_publish_sent: false`만 있는 응답(요청 해석 실패 400, 401, 토큰 미설정 503)은 어느 요청의 응답인지 본문으로 증명할 수 없다. 또 요청 한 건이 아니라 설정 문제다.

- Backend는 이 응답을 결과 불명(`unknown`)으로 두고 "설정·인증 오류"로 진단 표시한다.
- `/reconcile`도 같은 서비스 인증(1.2)을 거친다. 그래서 대조는 **인증 설정을 복구한 뒤**, 영속 기록에 있는 `account_id`·`container_id`로 한다.

**이번 호출 미전송 (`media_publish_sent: false`)**

| 묶음 | HTTP·code | 왜 보내지 않았다고 확신하나 |
|---|---|---|
| 게시 설정 | 503 `SERVICE_UNAVAILABLE` (Meta 설정 `IG_*` 없음, 식별자 있음) | 게시 설정 확인에서 멈춘다. Meta 클라이언트를 만들기 전이다 |
| 계정 | 409 `ACCOUNT_MISMATCH` | 게시 계정이 다르면 Meta를 부르지 않는다 |
| 같은 프로세스 잠금 | 409 `PUBLISH_IN_PROGRESS` | 같은 컨테이너를 게시 중인 다른 호출이 있어 이번 호출은 멈췄다. **다른 호출은 보냈을 수 있다** |
| 보내기 전 상태 확인 | 409 `CONTAINER_EXPIRED`, 409 `CONTAINER_NOT_READY` | 컨테이너 상태가 `EXPIRED`·`ERROR` 또는 `FINISHED`가 아니어서 게시 요청 전에 멈췄다 |
| 보내기 전 상태 확인의 Meta 오류 | 424 `META_REJECTED`, 424 `META_UNAVAILABLE` | 상태 조회가 실패했거나, 상태 확인 뒤 남은 시간이 없어 게시 요청 전에 멈췄다. `error.meta`가 있으면 상태 조회의 값이다 |

**게시 거절 (`media_publish_sent: true`)**

| HTTP·code | 믿는 조건 |
|---|---|
| 424 `PUBLISH_LIMIT_REACHED` | `error.meta`가 있고 `http_status`가 400, (`code`, `subcode`)가 (9, 2207042) |
| 424 `PUBLISH_REJECTED` | `error.meta`가 있고 `http_status`가 400, (`code`, `subcode`)가 3.3 표의 4개 중 하나 |

- LLM은 Meta 응답이 HTTP 400이고 일시 장애 표시가 없으며 (code, subcode) 짝이 3.3 표에 있을 때만 이 두 code를 낸다. 그 밖의 거절은 200 `uncertain`이다.
- 3.3 표가 #73의 `rejection_validator`가 기다리는 "생산자가 확인한 거절 분류"다. Backend는 `error.meta`를 이 표와 대조한다. 표에 없는 짝이면 결과 불명이다.

**상태 이름과 이동 (제안, Backend가 정함)**

| 지금 상태 | 이번 응답 | 다음 상태 (제안) | 다음 행동 |
|---|---|---|---|
| `sending` (이 `send_id`로 처음 보냄) | 미전송 (`PUBLISH_IN_PROGRESS` 제외) | `not_sent` | `/publish`를 다시 부르지 않는다(1.5). 새 `send_id`를 발급하거나 `CONTAINER_EXPIRED` 뒤 다시 준비해도 같다. 기록·원인 확인 후 다시 올릴지는 Backend가 정한다(자동 재게시 없음). 이 이동이 구현되기 전에는 지금처럼 `unknown`으로 둔다 |
| `sending` | 식별자 없는 400·401·503 | `unknown` | "설정·인증 오류"로 표시한다. 인증 설정을 복구한 뒤 영속 기록의 `account_id`·`container_id`로 `/reconcile` |
| `sending` | 미전송 `PUBLISH_IN_PROGRESS` | `sending` 유지 | 진행 중인 호출의 결과를 기다린다. 결과가 없으면 `unknown`으로 보고 `/reconcile` |
| `unknown` (앞서 보냈을 수 있음) | 미전송 | `unknown` 유지 | 앞선 호출이 보냈을 수 있으므로 미전송으로 바꾸지 않는다. `/reconcile` |
| `sending` | 게시 거절 | `rejected` (끝) | 자동으로 다시 게시하지 않는다. `PUBLISH_LIMIT_REACHED`면 한도를 확인한 뒤 새 요청으로 |
| `unknown` | 게시 거절 | `unknown` 유지 | 앞선 호출이 올라갔을 수 있다. `/reconcile` |

- `media_publish_sent`는 이번 호출만 뜻한다(3.3). 앞선 `sending`·`unknown` 기록이 있으면 미전송·거절 응답으로 그 기록을 지우지 않는다.

## 4. 대조 (`POST /instagram/reconcile`)

- 요청: `{account_id, container_id}` (둘 다 숫자만 1~32자). 상태를 읽기만 하므로 여러 번 불러도 안전하다.
- 응답 (200):

  | 칸 | 규칙 |
  |---|---|
  | `account_id`, `container_id` | 요청 값과 같음 |
  | `status_code` | Meta 컨테이너 상태 문자열 (`PUBLISHED`, `FINISHED`, `IN_PROGRESS`, `EXPIRED`, `ERROR` 등) |

- **`PUBLISHED`만 "게시됨(게시물 ID 모름)"** 이다. 그 밖의 값으로 "안 올라감"을 확정하지 않는다 → `unknown` 유지, 수동 확인.
- 오류: `ACCOUNT_MISMATCH`(조회하지 않음), `META_REJECTED`, `META_UNAVAILABLE`, 공통 오류.

## 5. 한도 (`GET /instagram/limit`)

- 응답 (200):

  | 칸 | 타입 | 뜻 |
  |---|---|---|
  | `used` | 정수 | 직전 `window_seconds` 동안 쓴 게시 수 (캐러셀도 1건) |
  | `total` | 정수 | 한도 |
  | `window_seconds` | 정수 | 세는 기간 (86400 = 24시간, 계속 움직이는 기간) |
  | `remaining` | 정수 | `max(total - used, 0)` |

- LLM은 Meta가 준 값을 그대로 넘긴다. Backend는 `window_seconds ≤ 0`을 거절한다(#73).
- 게시를 막을지·미룰지는 Backend가 정한다.
- 오류: `META_REJECTED`, `META_UNAVAILABLE`, 공통 오류.

## 6. 오류 code 표

| HTTP | code | 나는 경로 | 언제 | Backend 다음 행동 (#74 제안) |
|---|---|---|---|---|
| 400 | `INVALID_REQUEST` | 모두 | 요청 모양·값이 틀림. `fields`에 칸 이름 | prepare·reconcile: 고쳐서 다시. publish: 식별자가 없으므로 결과 불명(`unknown`)으로 기록하고, 저장된 `account_id`·`container_id`로 `/reconcile` (3.4). `/publish`는 다시 부르지 않음 (1.5) |
| 401 | `UNAUTHORIZED` | 모두 | 서비스 토큰이 없거나 틀림 | 설정 확인. publish: 결과 불명, 인증 복구 뒤 `/reconcile` (3.4) |
| 409 | `DEADLINE_TOO_CLOSE` | prepare | 받았을 때 새 Meta 요청 마감(`deadline_at` 60초 전)이 지남. Meta를 부르지 않음 | 새 마감으로 다시 준비 (자동 1번) |
| 409 | `IMAGE_URL_EXPIRING` | prepare | 시작 때 사진 주소가 20분 미만 남았거나 도중에 만료 | 같은 승인 JPEG에 새 주소로 다시 준비 (자동 1번) |
| 409 | `ACCOUNT_MISMATCH` | publish, reconcile | `account_id`가 LLM 게시 계정과 다름 | 설정 확인 |
| 409 | `CONTAINER_EXPIRED` | publish | 보내기 전 확인에서 컨테이너가 EXPIRED·ERROR | 미전송으로 기록. v1에서는 다시 준비해도 같은 게시 요청에 `/publish`를 다시 부르지 않는다 (1.5) |
| 409 | `CONTAINER_NOT_READY` | prepare, publish | prepare: 정해진 시간 안에 준비되지 않음(늦은 사진 `indexes`). publish: 보내기 전 확인에서 FINISHED가 아님 | prepare: 자동 1번 다시 준비, 그다음 수동 확인 |
| 409 | `PUBLISH_IN_PROGRESS` | publish | 같은 프로세스에서 같은 컨테이너를 게시 중 | 진행 중인 호출 결과를 기다림 |
| 422 | `CAPTION_INVALID` | prepare | 조립한 글이 2,200자·해시태그 5개·@태그 20개를 넘음, 또는 Meta가 글을 거절 | 글을 고친 뒤 다시 준비 |
| 422 | `IMAGES_REJECTED` | prepare | 모든 사진이 빠짐 (`excluded_images` 포함) | 사진 확인 |
| 422 | `IMAGE_FETCH_FAILED` | prepare | Meta가 사진을 가져오지 못함 (9004/2207052 등). 사진을 빼지 않고 멈춤 (`indexes`, `meta`) | 원인 판단. 주소·전달 문제면 새 주소로 다시 준비 (자동 1번) |
| 422 | `IMAGE_CONTAINER_FAILED` | prepare | 사진 컨테이너가 원인 code 없이 ERROR. 사진을 빼지 않고 멈춤 (`indexes`) | 원인 판단, 자동 1번 다시 준비, 그다음 수동 확인 |
| 424 | `META_REJECTED` | prepare, publish, reconcile, limit | 토큰·권한·호출 한도·계정 제한 | 관리자 확인 |
| 424 | `META_UNAVAILABLE` | prepare, publish, reconcile, limit | Meta 일시 장애·연결 실패 | prepare: 자동 1번 다시 준비, 그다음 수동 확인 |
| 424 | `PUBLISH_REJECTED` | publish | 보냈고, 3.3의 거절 code로 거절됨 | 게시 거절. 자동 재게시 없음 |
| 424 | `PUBLISH_LIMIT_REACHED` | publish | 보냈고, 하루 게시 한도 초과로 거절됨 | 게시 거절. 자동 재게시 없음 |
| 500 | `INTERNAL_ERROR` | 모두 | 예상 밖 서버 오류 | publish: 결과 불명. 그 밖: 수동 확인 |
| 503 | `SERVICE_UNAVAILABLE` | 모두 | LLM 서버에 게시 설정(토큰·계정)이 없음 | 운영 확인. publish에서 식별자가 없으면(토큰 미설정) 결과 불명, 인증 복구 뒤 `/reconcile` (3.4) |

- 모르는 code나 이 모양이 아닌 응답(프록시 HTML 등)은 `/publish`에서 결과 불명으로 본다.
- #74 문서와 달라진 점: `UNAUTHORIZED`(401)를 새로 넣었고, `/publish`에 `CONTAINER_NOT_READY`·`PUBLISH_IN_PROGRESS`가 생겼다(둘 다 `media_publish_sent: false`).

## 7. 지켜야 할 것 (보안)

- 응답과 로그에 **사진 주소·토큰·Meta 원문 메시지·`fbtrace_id`를 넣지 않는다**. 사진은 위치로만 가리킨다.
- 오류의 `error.fields`에는 요청 스키마에 정의된 칸 이름과 배열 위치만 쓴다. 요청에 모르는 키가 있으면 그 이름은 쓰지 않고 바로 위 칸까지만 쓴다(예: `stores[0]`). 맨 위의 모르는 키는 칸을 특정할 수 없어 `[]`이다.
- `caption`은 점주가 확인한 글에 가게 줄·해시태그만 붙인 것이다. LLM이 내용을 고치지 않는다.
- 게시 인증정보는 LLM 서버 환경변수에만 둔다. 점주 개인 SNS 계정·토큰은 받지 않는다.

## 8. 남은 것

| # | 내용 | 누구와 |
|---|---|---|
| ① | 2.4의 시계 오차 허용 폭과 서버 시계 맞춤 | Backend·Infra |
| ② | 3.4에 열거된 "이번 호출 미전송" 응답의 판정 기준과 code 목록, 미전송·거절 상태 이름과 전이. **끝남: 판정 기준·code 목록은 3.4 (#88 합의). 상태 이름·전이는 Backend가 정함** | Backend |
| ③ | 계약 버전 표기(제안: v1)와 바꿀 때의 하위 호환 규칙. **끝남: v1, 9절 (#88 합의)** | Backend |
| ④ | 1.5의 프록시 timeout·자동 재전송 설정 실측, 두 서버 시계 편차 | Infra |
| 다음 버전 후보 | 3.4의 "이번 호출 미전송"이 확인된 경우 Backend가 새 `send_id`로 `/publish`를 다시 부르는 예외. 켤 때는 9절의 "1.5를 바꿀 때"를 따른다 | Backend·Infra |

④ 지금 상태 (2026-12-14, Infra [격리 시험](https://github.com/mackievboy/quokka-ai-project/pull/76#issuecomment-7687578427)·[시계 점검](https://github.com/mackievboy/quokka-ai-project/pull/76#issuecomment-7687706851))

- 끝남: 격리 환경에서 프록시 timeout 값과 자동 재전송을 끈 동작을 확인했다(1.5).
- 아직: 공유 개발 HTTPS에 `/instagram/*` 경로가 연결되어 있지 않다(`/health` 200, `/instagram/limit` 404). 실제 설정의 timeout·재전송은 연결한 뒤 확인한다.
- 시계: Backend 개발 VM은 NTP 동기화 상태다(점검 때 오차 상한 추정 약 1.17ms). #76 LLM이 공유 개발 환경에 배포되지 않아 Backend–LLM 서버 간 편차는 아직 재지 않았다.
- #76 개발 배포 뒤 할 일
  1. Backend 호출 주체와 #76 LLM 배포 호스트를 확인한다. 같은 VM이면 호스트 시계 공유를 확인하고, 다른 호스트면 양쪽 NTP 상태·참조 소스·오차를 같은 시간대에 반복해 재서 편차를 적는다.
  2. 잰 값으로 Backend와 허용 폭(①)을 정하고, #73 `clock_policy`가 `deadline_at`과 `execution_finished_at`을 맞게 비교하는지 시험한다: 마감 이내·초과, 시계 동기화가 불확실한 경우, 승인된 정책이 없을 때 준비 응답을 거부하는지.

## 9. 버전과 바꿀 때 규칙

- 이 문서의 버전은 **v1**이다. 기준 코드는 맨 위에 적는다.
- 응답에는 버전 칸을 넣지 않는다. 지금은 LLM과 Backend를 함께 배포하고, 문서 버전과 기준 코드로 맞춘다. 따로 배포하게 되면 다시 정한다.

**v1 그대로 두는 변경** (미리 PR로 알린다)

| 변경 | 그대로여도 되는 이유 |
|---|---|
| 준비 성공 응답(`/prepare` 200)에 선택 칸 추가 | Backend는 이 응답의 모르는 칸을 무시한다(2.1) |
| 새 오류 code 추가 | Backend는 모르는 code를 `/publish`에서 결과 불명으로 본다(6절). 그 밖의 경로에서는 수동 확인으로 보는 것을 제안한다. 안전한 쪽으로 처리된다 |
| 설명·예시·오타 수정 | 동작이 바뀌지 않는다 |

- **다른 응답은 아직 아니다.** 지금 Backend(#73 `bee5838`)는 `/publish` 응답의 허용 칸 밖 칸, `/reconcile`·`/limit` 응답의 정해진 칸과 다른 칸 구성을 모두 거절한다(맞지 않는 응답, `/publish`면 결과 불명). 그래서 이 경로들에 칸을 더하면 v2와 같이 다룬다.
- 이 경로들도 "모르는 칸 무시"로 넓히는 것은 제안이다. Backend 소비자를 고치고, 칸을 더한 응답의 회귀 시험을 하고, 배포까지 끝난 **뒤에** 이 표에 옮긴다. 넓힌 뒤에도 오류의 알려진 필수 칸·식별자·`media_publish_sent` 검사는 그대로다.

**v2로 올리는 변경** (생산자·소비자 합의 → 함께 배포)

- 칸을 빼거나, 이름·타입·뜻을 바꾼다.
- 요청에 필수 칸을 더하거나, 요청 값의 허용 범위를 좁힌다.
- 3.4의 "미전송"·"게시 거절"로 믿는 code나 3.3의 거절 (code, subcode) 표를 바꾼다. 잘못 바꾸면 중복 게시나 놓친 게시로 이어지기 때문이다.
- 1.5의 시간 예산·자동 재전송 규칙을 바꾼다(아래 "1.5를 바꿀 때"도 따른다).

**바꾸는 절차**

1. 바꾸는 쪽이 이 문서를 고치는 PR을 올린다. 목적·영향받는 경로·소비자·전환 방법·검증을 적는다.
2. Backend(소비자)와 LLM(생산자)이 리뷰한다. 시간·프록시가 걸리면 Infra도 리뷰한다.
3. v2는 두 서비스를 함께 배포한다. 함께 배포할 수 없으면 옛 버전과 새 버전을 함께 받는 기간을 PR에서 정한다.

**1.5를 바꿀 때** (시간 예산·재전송 규칙, Infra 리뷰 필수)

- 변경 PR에 다음을 적는다.
  - 적용 순서: Backend·LLM 버전과 프록시 설정 가운데 무엇을 먼저 바꾸는지
  - 옛 버전과 새 버전이 함께 도는 동안 따를 규칙
  - 되돌리는 기준과 방법
- 바꾸는 동안에도 `/prepare`·`/publish`의 HTTP 클라이언트·프록시 자동 재전송은 끈 채로 둔다.
- 개발 경로에서 연결 끊김·읽기 timeout·503을 각각 시험해, 같은 요청이 LLM에 한 번만 전달되는지 확인하고 PR에 적는다.
