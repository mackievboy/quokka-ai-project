# LLM 서비스 (llm/)

푸드트럭 광고 문구와 이미지 프롬프트를 만드는 서비스입니다. 담당: 김현경

매장·오늘 영업 정보를 받으면 OpenAI로 광고 콘텐츠를 만들고, 규칙 검사 결과(issues)와 함께 돌려줍니다.

## 현재 상태

| 구분 | 상태 |
|---|---|
| 입력·출력 스키마, 프롬프트, 생성기, 규칙 검사, `POST /generate` | 구현됨 (baseline 1~7단계) |
| 자동 테스트 (pytest, 가짜 클라이언트) | 256개 |
| 실제 OpenAI 스모크 테스트 (8단계) | 프롬프트·스키마가 확정된 뒤 진행 |
| 이미지 프롬프트 | 장면 생성(사진 참고) 방식으로 실험 중. 지금 코드는 이전 빈 배경 방식 |
| `generators/prompt.py`, `generators/caption.py`, `publishing/` | 아직 설명문·골격만 있음 |
| Backend와의 공통 계약, 서비스 간 인증 | 협의 전. 요청·응답·오류 모양은 LLM 쪽 초안 |

## 폴더 구조

```text
llm/
├── app/
│   ├── main.py              # FastAPI 앱, GET /health, POST /generate, 오류 응답
│   ├── schemas.py           # 입력·출력·응답 스키마와 제한값
│   ├── generators/
│   │   └── ad_copy.py       # 프롬프트 조립, OpenAI 호출, 결과 검증
│   └── validators/
│       ├── rules.py         # 생성 결과 규칙 검사 (글자 수, 가격·프로모션 일치 등)
│       └── text.py          # 글자 수 세기 (화면 기준 grapheme), 이모지 판별
├── prompts/
│   ├── system.txt           # 시스템 프롬프트
│   ├── user.txt             # 사용자 프롬프트 틀
│   └── CHANGELOG.md         # 프롬프트 변경 이력
├── tests/                   # pytest 테스트 (가짜 클라이언트만 사용)
├── requirements.txt         # 서비스 실행용
├── requirements-dev.txt     # 개발·테스트용 (pytest 추가)
└── pytest.ini
```

## 개발 환경 준비

Python 3.12를 기준으로 합니다.

Windows

```powershell
cd llm
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
```

Linux·macOS

```bash
cd llm
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
```

## 환경 변수

실제 생성에는 `llm/.env`에 아래 두 값이 필요합니다. `.env`는 Git에 올라가지 않습니다(루트 `.gitignore`).

```text
OPENAI_API_KEY=   # 팀 공용 키. 로그·예시·채팅에 붙여 넣지 않습니다
OPENAI_MODEL=     # 사용할 모델 이름
```

- 키가 없어도 서버는 뜨고 `GET /health`도 됩니다. 이때 `POST /generate`는 정상 입력에 500 `INTERNAL_ERROR`를 돌려줍니다.
- 실제 호출은 비용이 듭니다. 동작 확인은 아래 테스트(가짜 클라이언트)로 합니다.

## 서버 실행

`llm/`에서 실행합니다.

```powershell
.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8001 --env-file .env
```

- 상태 확인: `GET http://127.0.0.1:8001/health` → `{"status": "ok"}`
- API 명세: `http://127.0.0.1:8001/docs`

## 테스트

```powershell
.venv\Scripts\python -m pytest
```

- 실제 OpenAI를 부르지 않습니다. 테스트가 키·모델 환경변수를 지우고, 진짜 클라이언트가 만들어지면 실패하도록 막아 둡니다.
- 파일별 범위: `test_schemas.py` 입력 검사, `test_prompts.py` 프롬프트 조립, `test_generator.py` 생성기(가짜 HTTP 응답), `test_rules.py` 규칙 검사, `test_api.py` API·오류 응답

## API: POST /generate

광고 콘텐츠를 만들고 규칙 검사 결과와 함께 돌려줍니다. 한 번에 약 15초 걸리고, 서비스 안에서 자동 재시도는 하지 않습니다 (OpenAI 연결 5초, 응답 대기 60초).

### 요청

```json
{
  "store": {
    "name": "꿀떡트럭",
    "category": "분식",
    "menus": [
      {"name": "치즈 듬뿍 불닭 떡볶이", "price": 6000},
      {"name": "어묵", "price": 0}
    ]
  },
  "today": {
    "featured": {"name": "치즈 듬뿍 불닭 떡볶이", "price": 6000, "description": "국내산 쌀떡"},
    "place": "망원한강공원 주차장 입구",
    "start_at": "2026-11-27T17:00:00+09:00",
    "end_at": "2026-11-27T22:00:00+09:00",
    "mood": "아늑한",
    "promotion": "6시 전 방문 시 음료 1잔 무료"
  }
}
```

- `store`: 매장 정보, `today`: 오늘 영업 정보와 오늘 광고할 메뉴(`featured`)
- 선택 칸(`price`, `description`, `mood`, `promotion`)은 비우려면 `null`로 보내거나 빼면 됩니다.
- `featured.name`은 전체 메뉴에 없는 이름도 됩니다 (예: 팥붕어빵·슈붕어빵을 묶어 "붕어빵").
- 가격은 정수만 받습니다 (`"6000"`, `true` 거부). `0`은 무료, `null`은 가격 정보 없음입니다.
- 시각은 시간대가 붙은 값만 받습니다. 영업 시간은 0보다 길고 24시간 이하여야 하며, 자정을 넘겨도 됩니다.
- 모르는 칸이 있으면 거부합니다.

### 입력 제한

글자 수는 공백을 포함해 화면에 보이는 글자 기준으로 셉니다 (이모지 1개 = 1자).

| 칸 | 제한 | 이모지 |
|---|---|---|
| `store.name` 가게 이름 | 30자 (사업자 등록 상호 기준) | 불가 |
| `store.category` 업종 | 10자 | 가능 |
| `store.menus` 메뉴 | 1~10개 | |
| 메뉴 이름 (`menus[].name`, `featured.name`) | 20자 | 불가 |
| 메뉴 가격 | 0 ~ 1,000,000원 또는 `null` | |
| `featured.description` 광고 메뉴 묘사 | 100자 | 가능 |
| `today.place` 장소 | 40자 | 불가 |
| `today.mood` 분위기 | 20자 | 가능 |
| `today.promotion` 프로모션 | 100자 | 가능 |

- 비정상적으로 긴 원문을 막기 위해, 원문 코드포인트 수는 화면 글자 제한의 10배 이하, 화면 글자 하나는 10코드포인트 이하로 제한합니다.
- 제한값의 이유는 `app/schemas.py` 주석에 있습니다.

### 성공 응답 (200)

```json
{
  "content": {
    "analysis": "...",
    "concept": "...",
    "ad_title": "포스터 제목",
    "promo_copy": "한 줄 홍보 문구",
    "instagram_caption": "인스타그램 본문",
    "hashtags": ["#꿀떡트럭", "..."],
    "landing_intro": "랜딩페이지 소개 문구",
    "image_prompt": {"positive": "...", "negative": "..."}
  },
  "issues": [
    {"field": "ad_title", "code": "TOO_LONG", "message": "광고 제목이 너무 깁니다 ..."}
  ],
  "meta": {"model": "...", "elapsed_seconds": 15.2, "input_tokens": 2300, "output_tokens": 700}
}
```

- `analysis`, `concept`, `image_prompt`는 내부용입니다. 점주·소비자 화면에 보여 주지 않는 것을 전제로 합니다.
- `meta`는 비용·속도 기록용입니다.
- `issues`: 규칙 검사에 걸린 항목입니다. **걸린 항목이 있어도 200으로 결과를 돌려줍니다.** 결과를 버리지 않고 미리보기에서 고치거나 다시 생성할 수 있게 하기 위해서입니다. `code`는 대문자입니다.

### 규칙 검사 (issues)

`app/validators/rules.py`가 생성 결과를 검사합니다. 주요 항목은 아래와 같고, 전체 code는 이 파일에 있습니다.

| 대상 | 검사 |
|---|---|
| 광고 제목 | 12자 이하, 한 줄, 이모지·가격·시간 없음 |
| 홍보 문구 | 20자 이하, 한 줄, 이모지 없음 |
| 인스타그램 본문 | 150~500자, 앞 125자 안에 가게 이름·장소·시간, 이모지 3개 이하, 해시태그 없음 |
| 해시태그 | 5~10개, `#` 포함 20자 이하, 공백·중복 없음, 가게 이름·장소·업종 태그 |
| 랜딩 소개 | 2~3문장, 120자 이하 |
| 사실 | 입력에 없는 가격, 입력과 다른 가격, 입력에 없는 프로모션·할인, 프로모션 대상·조건 누락, 과장 표현 |
| 이미지 프롬프트 | 영어, 단어 수 (positive 60, negative 40), 카메라 각도 단어 없음, 필수 negative 항목 (빈 배경 합성 방식 기준) |
| 공통 | 비어 있거나 공백뿐인 문구 |

### 오류 응답

모든 오류는 같은 모양입니다. 안내 문장은 code마다 고정이며, 입력값·외부 오류 원문·키는 넣지 않습니다.

```json
{"error": {"code": "INVALID_REQUEST", "message": "요청 내용을 확인해 주세요", "fields": ["store.name"]}}
```

| 상태 | code | 언제 | 다시 시도 |
|---|---|---|---|
| 400 | `INVALID_REQUEST` | 입력 형식·제한 위반, 본문을 읽을 수 없음. `fields`에 문제 칸 (칸을 특정할 수 없으면 빈 목록) | 입력을 고친 뒤 |
| 500 | `INTERNAL_ERROR` | 서버 설정 없음(키·모델), 예상하지 못한 오류 | 설정·코드 수정 필요 |
| 500 | `GENERATION_REFUSED` | 모델이 생성을 거절함 | 같은 입력이면 또 거절될 가능성이 큼 |
| 503 | `SERVICE_UNAVAILABLE` | OpenAI 연결 실패·시간 초과, 응답이 잘림, 응답 형식이 깨짐 | 다시 시도하면 성공할 수 있음 |

- 입력이 잘못되면 OpenAI를 부르지 않습니다 (비용 없음).
- 오류 모양은 Backend 공개 조회 상세안(PR #20 8.7절)의 후보를 따릅니다. 재시도 횟수·대기 시간은 호출하는 쪽(Backend)과 합의할 사항입니다.
- 서버 로그에는 예상하지 못한 오류의 종류 이름만 남기고 원문은 남기지 않습니다.

## 프롬프트

- `prompts/system.txt`, `prompts/user.txt`를 `app/generators/ad_copy.py`가 읽어 입력과 함께 조립합니다.
- 프롬프트를 바꾸면 `prompts/CHANGELOG.md`에 날짜·바꾼 것·이유·확인 결과를 기록합니다.

## 주의

- 사업자등록번호 등 개인정보는 입력받지 않으며 프롬프트·로그에 넣지 않습니다.
- `Dockerfile`은 `python:3.13-slim`으로 되어 있어 기준(3.12)과 다릅니다. 컨테이너 실행은 아직 검증하지 않았으며 별도 환경 작업에서 맞춥니다.
- Windows에서 파일은 항상 `encoding="utf-8"`로 읽고 씁니다. 자세한 작업 규칙은 `llm/AGENTS.md`를 봅니다.

## 아직 정해지지 않은 것

- Backend와의 공통 계약: 입력 칸·길이 제한 맞추기(매장·메뉴 데이터와 LLM 입력), 업종을 코드와 표시 이름 중 무엇으로 보낼지, 내부용 칸을 누가 걸러 낼지, `GENERATION_REFUSED` 최종 정책, 타임아웃·재시도
- 호출 경로(바로 호출 / 큐), 서비스 간 인증 (지금 `/generate`에는 인증이 없음)
- 이미지 프롬프트 방식(장면 생성)과 그에 따른 출력 스키마 변경
- 실제 OpenAI 스모크 테스트, 사용할 모델
- 인스타그램 게시(`publishing/`), CI 자동 테스트
