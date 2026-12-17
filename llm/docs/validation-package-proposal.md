# LLM 검증 패키지 협의안 (Backend가 LLM 결과를 확인하는 함수 3개)

작성일: 2026-12-14. 작성: LLM(HyeongyeongKim). 상태: **합의됨 (#91, 2026-12-15 병합)**, 구현은 #96(`quokka-llm-contracts` 0.1.0). 같은 날 Backend·Infra 리뷰 답을 반영했다(0절 '답 현황').

- 출발점: #84 찬혁님 답글. Backend는 LLM 서버 코드(`llm/app`)를 runtime에 import하지 않는다. 그러니 LLM이 검증만 따로 떼어 고정 버전으로 공급하고, 그 초안을 LLM이 먼저 쓰기로 했다.
- 이 문서는 #91에서 합의한 제안이다. 구현은 `llm/contracts/`(#96)에 있고, 이 문서에 세부가 없어 구현에서 정한 것(응답의 모르는 칸 거절, explain code 목록 등)은 #96 본문과 `llm/contracts/README.md`에 적었다. 합의한 계약은 Backend와 함께 `shared/contracts/`로 옮긴다.
- 이 문서는 `llm/`만 다룬다. Backend 코드, `shared/`, 배포 설정은 바꾸지 않는다.
- 근거 코드: main `3a1ff68`의 `llm/app/schemas.py`, `llm/app/validators/post.py`, `llm/app/generators/prompt.py`(`build_brief`), `llm/app/main.py`.

## 0. 정해 주실 것

| 번호 | 정할 것 | 제안 (요약) | 주 검토 | 답 (12-14) |
|---|---|---|---|---|
| 1 | 패키지 위치 | `llm/contracts/`에 별도 패키지를 두고, LLM 서버도 이 패키지를 쓴다 (A안, 2절) | Backend, Infra | 동의(Backend, Infra) |
| 2 | 함수 3개의 이름·인자·반환 | Backend #84의 callback 모양 그대로. 실패도 예외 없이 `False` (3절) | Backend | 동의(Backend) |
| 3 | `validate_request` 범위 | LLM 서버가 `400 INVALID_REQUEST`로 거절하는 조건과 같게. 받은 dict는 바꾸지 않음 (3.1) | Backend | 동의(Backend) |
| 4 | `validate_response` 범위 | 응답 모양 + 기획서 판 + Brief의 요청 사실 일치. issue code는 거절 조건이 아님 (3.2) | Backend | 보완 요청(Backend) → 반영: `featured`는 `build_brief`의 이름 일치 규칙대로, 모르는 code는 `False`로 하지 않음 (3.2) |
| 5 | `post_limits` 범위 | 빈 글·짧은 게시글 80자/이모지 1개/태그 없음·랜딩 120자·해시태그 형식/중복/5개 이하. 긴 게시글 상한 없음 (3.3) | Backend, Frontend | 동의(Backend) |
| 6 | 실패 이유 알려 주기 | 세 함수는 `True`/`False`만. 로그용으로 미리 정한 code 목록만 돌려주는 함수를 따로 둔다 (3.4) | Backend | 동의(Backend). 입력 key·원문·pydantic 오류 내용을 넣지 않는 조건을 반영 (3.4) |
| 7 | 버전 규칙 | 패키지 버전·기획서 판·소스 commit·wheel SHA-256 네 가지로 고정. 같은 버전의 파일은 바꾸지 않음 (4절) | Backend, Infra | 동의(Backend, Infra). 같은 버전 교체 금지, code 추가 때 호환 벡터 확인을 반영 (4·5절) |
| 8 | 공급 방법 | wheel을 `backend/vendor/`에 넣고, 의존성을 먼저 고정한 뒤 wheel만 별도 단계에서 해시로 설치 (4절) | Backend, Infra | 방향 동의(Backend, Infra). 한 줄 `--hash` 추가는 설치 전체 해시 검사로 실패 → Infra 제안 절차로 고침 (4절) |
| 9 | 테스트 벡터 | 패키지에 예시 입력과 기대 결과(JSON)를 함께 넣어 양쪽에서 같은 결과를 확인 (5절) | Backend | 동의(Backend). 넣을 사례 목록을 반영 (5절) |
| 10 | LLM 서버가 계약 버전을 알리기 | `/health` 응답에 패키지 버전을 더한다. 진단용 (5절) | Backend, Infra | 동의(Backend, Infra). 인증·무결성 증명이 아님, 없거나 다르면 Backend가 #84 새 경로를 켜지 않음 (5절) |

답은 PR 댓글에 번호로 남겨 주세요. 예: "5: 동의", "8: 다른 방법으로".

답 현황 (2026-12-14)

- Backend: 1·2·3·5·6·9 동의, 4·8 보완 요청, 7·10 조건을 붙여 동의. 승인 대신 의견으로 남김. [리뷰](https://github.com/mackievboy/quokka-ai-project/pull/91#pullrequestreview-6325870819)
  - 반영: `featured` 조건(3.2), 모르는 issue code를 거절하지 않음(3.2), explain code 조건(3.4), 같은 버전 교체 금지(4절), 해시 설치 절차(4절), 벡터 사례(5절), `/health`는 진단용(5절)
- Infra: 1·7·8·10 동의, Backend 보완 의견에도 동의. 8번 설치 절차와 10번 버전 불일치 때의 동작을 제안. [댓글](https://github.com/mackievboy/quokka-ai-project/pull/91#issuecomment-7690406691)
  - 반영: 의존성 먼저 고정 → vendor 파일 복사 → wheel만 `--require-hashes --no-deps`(4절), 버전이 없거나 다르면 #84 새 경로를 켜지 않음(5절)

## 1. 왜 필요한가

- Backend는 LLM 결과를 저장하고 다음 단계로 넘기기 전에 세 가지를 직접 확인한다(#84 `LLMAdContracts`).
  - 보낼 요청이 LLM이 받는 모양인가
  - 받은 응답이 약속한 모양이고, 요청한 사실(매장·메뉴·가격·시간)과 같은가
  - 게시에 꼭 지켜야 하는 제한(글자 수·이모지·해시태그)을 지켰는가
- 이 규칙의 원본은 LLM 코드에 있다. Backend가 같은 규칙을 따로 다시 쓰면 둘이 어긋난다. 예를 들어 글자 수를 화면에 보이는 글자로 세는지, 코드 포인트로 세는지가 달라진다.
- 그래서 규칙을 한 곳에 두고, LLM 서버와 Backend가 같은 버전을 쓴다.

## 2. 패키지 위치와 모양 (A안)

### 위치

```text
llm/
├── contracts/                    # 새 패키지 (이번 협의 대상)
│   ├── pyproject.toml            # 이름 quokka-llm-contracts, Python 3.12
│   ├── quokka_llm_contracts/
│   │   ├── __init__.py           # VERSION, BRIEF_VERSION, 함수 3개 내보내기
│   │   ├── schemas.py            # /brief·/post 요청·응답 모델과 제한 숫자 (app/schemas.py에서 옮김)
│   │   ├── text.py               # 글자 수·이모지 세는 법 (app/validators/text.py에서 옮김)
│   │   ├── limits.py             # post_limits
│   │   ├── facts.py              # Brief 응답의 요청 사실 일치
│   │   ├── codes.py              # 아는 issue code 목록
│   │   └── api.py                # validate_request, validate_response, post_limits, explain_*
│   └── vectors/                  # 테스트 벡터 (5절)
└── app/                          # LLM 서버. 위 패키지를 import해서 쓴다
```

### 무엇을 옮기고 무엇을 남기나

| 옮김 (패키지) | 남김 (LLM 서버 `app/`) |
|---|---|
| `/brief`·`/post` 요청 모델: `BriefRequest`, `PostRequest`와 그 안의 칸 (`StoreInfo`, `TodayBusiness`, `ImageInput`, `PostBriefInput`, `EngineResult` …) | 프롬프트, 생성·편집·심사 코드 |
| 응답 모델: `BriefResponse`, `Brief`와 그 안의 칸, `PostResponse`, `IssueItem`, `GenerationMeta`, `CallMeta` | 모델 출력 전용 모델: `BriefDraft`, `PostDraft`, `PostEditBatch`, `PostJudgement` 등 (Backend가 보지 않음) |
| 제한 숫자: `SHORT_POST_MAX`, `SHORT_POST_EMOJI_MAX`, `LANDING_POST_MAX`, `POST_HASHTAGS`, `HASHTAG_MAX` 등 | 글 모양 경고 규칙: 긴 게시글 길이·문단·이모지 2~3개, 금지 말, 맞춤법 등 (`validators/post.py`의 나머지) |
| 글자 수 세는 법: `char_count`, `emoji_count`, `has_emoji` | 편집에 넘길 '찾은 곳' (`validators/post_spots.py`) |
| `build_brief`가 요청에서 그대로 옮겨 적는 칸의 규칙 (3.2) | 옛 `/generate` 모델 (`AdRequest`, `AdContent` …). 패키지에 넣지 않는다 |

- 패키지가 쓰는 라이브러리는 `pydantic`과 `regex` 둘뿐이다. OpenAI, FastAPI, httpx는 쓰지 않는다.
- 모델 호출, 파일·네트워크 접근, 환경 변수 읽기를 하지 않는다. 같은 입력이면 늘 같은 결과다.
- LLM 서버도 이 패키지를 import한다. 그래서 LLM 서버가 받는 요청과 Backend가 미리 확인하는 요청이 같은 코드로 검사된다.

### 다른 안과 비교

| 안 | 장점 | 단점 |
|---|---|---|
| A. `llm/contracts/` (제안) | 규칙이 한 곳에만 있다. LLM 담당 영역이라 고치고 버전을 올리기 쉽다 | `app/schemas.py`를 둘로 나누는 작업이 필요하다 |
| B. `shared/` | 공통 계약 폴더라는 이름에 맞다 | 공동 관리 영역이라 작은 수정에도 여러 사람의 승인이 필요하다. LLM 서버가 `shared/`를 설치해야 한다 |
| C. 별도 저장소 | 완전히 나뉜다 | 저장소·권한·배포를 따로 관리해야 한다 |

합의한 뒤 계약 문서(이 문서의 3절)는 `shared/contracts/`로 옮기고, 코드는 A 위치에 둔다.

## 3. 함수 3개

Backend #84의 callback 모양을 그대로 따른다.

```python
from quokka_llm_contracts import validate_request, validate_response, post_limits

validate_request(stage, payload) -> bool                # stage: "brief" | "post"
validate_response(stage, request, response) -> bool
post_limits(request, response) -> bool                  # /post 결과에만
```

공통 규칙

- 동기 함수이고 부작용이 없다. 받은 dict를 고치지 않는다.
- 결과는 `True` 또는 `False`만 돌려준다. 입력이 이상해도 예외를 던지지 않고 `False`를 돌려준다. 예: 모르는 stage, dict가 아닌 값, 모양이 틀린 JSON.
- `payload`·`request`·`response`는 HTTP 본문과 같은 JSON 모양의 dict다. 날짜는 ISO 8601 문자열이다.

### 3.1 `validate_request(stage, payload)`

- `"brief"`: `BriefRequest`로 검사한다. `"post"`: `PostRequest`로 검사한다.
- LLM 서버가 `400 INVALID_REQUEST`로 거절하는 조건과 같다. 칸 모양, 모르는 칸 거절, 글자 수·개수·가격·날짜, 엔진 문구 길이, 이미지 base64·크기·파일 머리 바이트가 해당한다.
- `True`면 LLM 서버도 이 요청을 받는다. 같은 패키지 버전일 때만 그렇다.
- LLM 서버가 하는 입력 정리(앞뒤 공백 지우기 등)와 Schema 판정을 그대로 다시 쓴다. 정리는 함수 안의 복사본에만 하고, 받은 dict는 바꾸지 않는다.
- 이미지는 base64·크기(5MB)·머리 바이트만 본다. 실제 디코딩·픽셀·출처 검증은 Image 쪽 `verify_image`가 한다.
- `/post`의 `store`에는 `intro` 칸이 없다. `intro`가 있으면 `False`다. `intro`는 `/brief`만 받는다.

### 3.2 `validate_response(stage, request, response)`

먼저 `validate_request(stage, request)`가 `True`인지 본다. 아니면 `False`다.

`"brief"`

- `BriefResponse` 모양이다. `brief`, `issues`, `meta`가 있다.
- `brief.brief_version`이 패키지의 `BRIEF_VERSION`과 같다. 지금은 `"v6z6"`이다.
- 요청에서 그대로 옮겨 적는 칸이 요청과 같다. LLM 서버의 `build_brief`가 코드로 옮겨 적는 칸들이다.

| 응답 칸 | 요청과 같아야 하는 값 |
|---|---|
| `brief.store.name`, `category`, `intro` | `store.name`, `category`, `intro` |
| `brief.featured_menu.name`, `price` | `today.featured.name`, `price` |
| `brief.today.place`, `start_at`, `end_at`, `promotion` | `today.place`, `start_at`, `end_at`, `promotion` |
| `brief.today.hours_text` | `start_at`·`end_at`로 만든 영업 시간 글 |
| `brief.menu_board` | `store.menus`의 이름·가격과 순서. 각 행의 `featured`는 `build_brief`와 같은 규칙: 그 메뉴 이름이 `today.featured.name`과 같으면 `true`, 아니면 `false` |
| `brief.mood.input` | `today.mood`. 분위기 입력이 없으면 `mood`의 세 칸 모두 `null` |

- `featured`가 `true`인 행의 개수는 보지 않는다. 광고 이름이 "붕어빵"이고 메뉴판이 [팥붕어빵, 슈붕어빵]이면 0개, 같은 이름의 메뉴가 둘이면 2개다. 둘 다 지금 받는 정상 입력이다. 정확히 하나를 요구하려면 입력·서버 계약을 따로 바꿔야 한다.
- `issues`는 칸 모양(`field`·`code`·`message`가 문자열)만 본다. **모르는 code가 있어도 `False`로 하지 않는다.** #84는 모양이 맞는 모르는 field·code를 원래 issues·meta와 함께 보존하고 보류한다. 여기서 `False`를 내면 Backend가 분류하기 전에 결과를 버리게 된다. 아는 code 목록(`codes.py`)은 분류와 진단에만 쓴다.
- 모델이 만든 글은 이 함수에서 보지 않는다. 예: `hero_appeal`, `food_appeals`. 그 내용의 문제는 `issues`로 알린다.

`"post"`

- `PostResponse` 모양이다. `post`, `short_post`, `hashtags`, `landing_intro`, `issues`, `meta`가 있다.
- `meta`는 생성 → 편집 → 심사 순서의 3개다(`step`: `generate`, `edit`, `judge`).
- `issues`는 칸 모양만 본다. 모르는 code가 있어도 `False`로 하지 않는다(위 Brief와 같다).
- `/post` 응답은 매장·메뉴·가격·시간을 다시 돌려주지 않는다. 그래서 사실 일치는 보지 않는다. 가게 줄·메뉴·시간은 게시할 때 Backend가 넘긴 원래 값으로 붙인다(#74 9번).

### 3.3 `post_limits(request, response)`

issues와 따로, 게시에 꼭 지켜야 하는 제한만 본다. `False`면 Backend는 결과를 보존하고 보류한다(#84).

| 칸 | 지켜야 하는 것 | 근거 |
|---|---|---|
| `post` | 비어 있지 않음. **글자 수 상한은 두지 않는다** | #84 1번 합의: 인스타 2,200자는 게시 단계에서 최종 글로 검사 |
| `short_post` | 비어 있지 않음, 80자 이하, 이모지 1개 이하, `#`·`@` 없음 | #74 6번 |
| `landing_intro` | 비어 있지 않음, 120자 이하 | schemas `LANDING_POST_MAX` |
| `hashtags` | 5개 이하, 서로 다름, 각각 `#`으로 시작·띄어쓰기 없음·`#` 포함 20자 이하·이모지 없음 | #74 8번, schemas `HASHTAG_MAX` |

- 글자 수는 화면에 보이는 글자로 센다. 이모지 1개, 결합 문자 1묶음이 1자다(`text.char_count`).
- 글 모양 목표는 여기서 보지 않고, issues 경고로 남는다. 예: 긴 게시글 200~300자, 랜딩 2~3문장, 해시태그 5개보다 적음.
- 내용 경고도 여기서 보지 않는다. 예: 과장 표현, 가격, 근거 없는 할인, 사실 심사. 보류할지는 Backend 분류(`llm_issue_policy.py`)가 issues로 정한다.

### 3.4 실패 이유 알려 주기 (정할 것 6)

- 세 함수는 Backend 계약대로 `True`/`False`만 돌려준다.
- 운영에서 왜 `False`인지 알아야 하니, 같은 검사를 하고 code 목록을 돌려주는 함수를 따로 둔다.
  - `explain_request(stage, payload) -> list[str]`
  - `explain_response(stage, request, response) -> list[str]`
  - `explain_post_limits(request, response) -> list[str]`
- **패키지에 미리 정해 둔 code 목록에서만** 돌려준다. 예: `"short_post.too_long"`, `"brief.store.name.mismatch"`, `"request.schema"`.
- 아래는 넣지 않는다. 로그에 사장님 입력이 남지 않게 하기 위해서다.
  - 입력 글 원문, 모델이 쓴 문장
  - 입력에 들어 있던 임의의 key 이름
  - pydantic 오류의 `input`·`ctx`·메시지
- Schema 오류는 칸 위치를 자세히 나누지 않고 `"request.schema"`, `"response.schema"`처럼 정해 둔 code 하나로 알린다. 몇 번째 칸인지 같은 위치를 더 알려 줄지는 구현 PR에서 목록으로 정한다.
- `validate_*`는 `explain_*`가 빈 목록인지로 정한다. 그래서 두 함수가 서로 다른 답을 낼 수 없다.

## 4. 버전과 공급

### 버전

- 네 가지로 고정한다.
  - 패키지 버전(`VERSION`, 예: `0.1.0`)
  - 기획서 판(`BRIEF_VERSION`, 예: `v6z6`)
  - 만든 소스 commit
  - wheel 파일 SHA-256
- 버전을 올리는 규칙
  - **0.x 동안 두 번째 자리**(0.1 → 0.2): 검사가 더 엄격해짐, 칸이나 code가 바뀌거나 빠짐, 기획서 판이 바뀜. Backend에 미리 알리고 함께 올린다.
  - **세 번째 자리**(0.1.0 → 0.1.1): 검사가 느슨해지는 수정. 예: 오탐 고치기, issue code 추가. 이전 버전이 `True`로 본 것은 계속 `True`다.
    - issue code를 추가해도 이전 버전을 쓰는 Backend는 그 code를 모르는 code로 보고 결과를 보존·보류한다(3.2). 이 호환을 테스트 벡터로 확인한다(5절).
- 한 번 낸 버전의 wheel은 바꾸지 않는다. 고칠 것이 생기면 새 버전을 낸다.
- 정식 계약으로 옮기면 1.0.0부터 일반 semver를 따른다.

### 공급 (정할 것 8)

저장소가 비공개라서, GitHub Release에 올린 파일을 Backend 이미지 빌드에서 내려받으려면 토큰이 필요하다. 그래서 wheel을 `backend/vendor/`에 넣는다.

기존 `requirements.txt`에 wheel 한 줄만 `--hash`로 더하면 안 된다. pip는 `--hash`가 하나라도 있으면 그 설치 전체에 해시 검사를 켠다. 그러면 해시가 없는 다른 항목과 전이 의존성 때문에 설치가 실패한다(Backend가 합성 wheel로 재현). 그래서 Infra 제안대로 설치를 두 단계로 나눈다.

1. LLM이 `llm/contracts/`에서 깨끗한 환경으로 wheel을 만든다(`python -m build`, Python 3.12). 만든 commit, wheel SHA-256, 필요한 의존성 버전(pydantic·regex)을 PR에 적는다.
2. wheel 파일을 Backend PR로 `backend/vendor/`에 넣는다. Backend 담당 승인으로 들어간다.
3. Backend가 pydantic·regex와 그 전이 의존성을 기존 requirements에서 먼저 버전 고정한다.
4. Backend Dockerfile에서 vendor 파일을 이미지에 복사한다. 복사는 설치보다 먼저 한다.
5. 검증 wheel만 담은 별도 requirements 파일(경로 + `--hash=sha256:...`)을 만들어 `pip install --require-hashes --no-deps -r <그 파일>`로 따로 설치한다. 잘못된 해시는 거부된다(Infra가 합성 wheel로 확인).
6. 설치 뒤 `pip check`로 의존성이 맞는지 본다. 실제 패키지가 나오면 Backend·Infra가 Python 3.12 깨끗한 빌드와 `pip check`를 확인한다.
7. 버전을 올릴 때도 1~6을 반복한다. 이전 wheel은 지운다.

- 3~6은 Backend·Infra의 후속 변경이다. 이 문서는 절차만 제안하고 의존성·Docker 파일은 바꾸지 않는다.

- CI가 없어서 처음에는 손으로 빌드한다. 빌드를 자동화할지와 어디서 할지는 Infra와 정한다.
- 다른 방법: Backend Dockerfile에서 같은 저장소의 `llm/contracts/`를 정해진 commit으로 설치한다. 빌드 context가 `backend/` 밖으로 넓어져야 한다.

## 5. 검증과 호환성

- **테스트 벡터 (정할 것 9)**: 패키지에 `vectors/`를 둔다.
  - 예시 요청·응답 JSON과 기대 결과(`True`/`False`, `explain_*` code)를 함께 넣는다.
  - LLM 테스트와 Backend 테스트가 같은 벡터를 돌려 같은 결과를 확인한다.
  - 벡터의 가게·메뉴·장소는 모두 가상 값이다. 사업자번호·인증정보는 넣지 않는다.
  - 꼭 넣을 사례
    - 묶음 광고처럼 메뉴판에 `featured`가 `true`인 행이 0개, 같은 이름 메뉴로 2개인 Brief (둘 다 `True`)
    - 모양이 맞는 모르는 issue code가 든 응답 (`True`, Backend가 보존·보류)
    - 글자 수 경계: 이모지, 결합 문자, 짧은 게시글 80자·81자, 랜딩 120자·121자, 해시태그 20자·21자·`#` 없음·띄어쓰기·중복·6개
    - 함수가 받은 dict를 바꾸지 않는지
    - 깨끗한 환경·오프라인에서 wheel 설치
- **LLM 서버 회귀**: 옮긴 뒤에도 LLM 테스트가 그대로 통과해야 한다. 지금 797개다.
- **LLM 서버가 버전을 알리기 (정할 것 10)**: `/health` 응답에 `contracts_version`을 더한다.
  - 진단용이다. 이 값으로 인증이나 배포 파일이 맞는지 증명하지 않는다.
  - `/health`는 지금처럼 기동 확인에도 계속 쓴다.
  - 버전이 없거나 Backend가 설치한 버전과 다르면 Backend는 #84 새 경로를 켜지 않는다(Infra 제안).
  - 버전 일치·불일치와 되돌린 뒤 복구는 Backend·Infra 후속 PR에서 확인한다.
- 이미지 검증(`verify_image`)은 이 패키지에 넣지 않는다. Image 쪽에서 따로 공급한다(#84에서 세희님께 확인 요청됨).

## 6. 진행 순서

1. 이 협의안 (이 PR): 문서만. 코드 변경 없음
2. 패키지 구현 PR (LLM)
   - `llm/contracts/`를 만들고, `app/schemas.py`에서 계약 모델을 옮긴다. LLM 서버는 패키지를 import한다
   - 서버 동작은 바꾸지 않는다. 기존 테스트 통과와 테스트 벡터를 함께 확인한다
   - `/health` 버전 추가는 10번 합의가 있을 때만 한다
3. 0.1.0 wheel을 만들어 commit·SHA-256을 알린다
4. Backend 연결 (Backend): `backend/vendor/`에 넣고 #84의 callback에 연결한다

## 7. 이 문서가 하지 않는 것

- 이미지 디코딩·픽셀·출처 검증
- Backend 코드, `shared/`, Dockerfile, CI 변경
- 실제 OpenAI·Image·Meta 호출
- `OTHER_MENU` 오탐 수정. 이 경고는 issues 쪽이라 패키지 계약과 따로 LLM에서 고친다(#84)
