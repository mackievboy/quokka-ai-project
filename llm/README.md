# LLM 서비스 (`llm/`)

트럭세권의 글을 맡는 FastAPI 서비스다. 사장님 입력으로 **광고 기획서**를 만들고, 완성 이미지를 보고 **게시글**을 쓰고, 서비스 인스타 계정에 **게시**한다.

- 담당: 김현경 (HyeongyeongKim)
- 작업 규칙: [`AGENTS.md`](AGENTS.md) (상위 [`../AGENTS.md`](../AGENTS.md)도 적용)
- 이 문서는 main 기준 코드 설명이다. 계약은 [`../shared/contracts/`](../shared/contracts/)를 따른다.

## 1. 광고 한 건의 흐름

```text
사장님 입력 ──▶ POST /brief ──▶ 기획서(Brief v6z6) ──▶ 이미지 엔진(Image) ──▶ SNS 완성 이미지
                                                                              │
              POST /post ◀── 기획서 + 엔진 결과(큰 글자·콘셉트) + 이미지 ◀──────┘
                 │
                 ▼
     게시글·짧은 게시글·해시태그·랜딩 소개 글 ──▶ (Backend 승인) ──▶ /instagram/prepare → /publish
```

- 순서 관리, 저장, 승인, 재시도 판단은 Backend가 맡는다. LLM은 부른 것만 처리하고 결과를 돌려준다.
- 사업자등록번호, 인증정보, 불필요한 개인정보는 프롬프트, 로그, 응답에 넣지 않는다.

## 2. API

| 경로 | 하는 일 | 모델 호출 | 서비스 토큰 |
|---|---|---|---|
| `GET /health` | 살아 있는지 확인 (`{"status":"ok","contracts_version":"0.1.0"}`, 버전은 검증 패키지 진단용) | 없음 | 없음 |
| `POST /brief` | 광고 기획서 만들기 | 1번 | 필요 |
| `POST /post` | 게시글 만들기 (생성 → 편집 → 심사) | 3번 | 필요 |
| `GET /instagram/limit` | 남은 게시 한도 | Meta 1번 | 필요 |
| `POST /instagram/prepare` | 게시 준비 (컨테이너 만들기) | Meta 여러 번 | 필요 |
| `POST /instagram/publish` | 준비한 컨테이너 게시 | Meta 1~2번 | 필요 |
| `POST /instagram/reconcile` | 컨테이너 상태 한 번 읽기 | Meta 1번 | 필요 |
| `POST /generate` | 이전 한 번에 만들기 흐름 (v5) | 1번 | 필요 |

- 서비스 토큰: 헤더 `Authorization: Bearer <LLM_SERVICE_TOKEN>`. `/health`를 뺀 모든 경로가 요청 본문을 읽기 전에 검사한다(`app/service_auth.py`).
  - 토큰이 없거나 틀리면 401 `UNAUTHORIZED`이고 모델을 부르지 않는다.
  - Authorization 헤더가 두 개 이상이어도 401이다. 앞 경로(root_path, 예: `/llm/brief`)가 붙어도 서버가 생성 경로로 실행하는 요청이면 똑같이 검사한다.
  - 서버에 토큰이 설정되지 않았으면 생성 경로는 500 `INTERNAL_ERROR`, `/instagram/*`은 503 `SERVICE_UNAVAILABLE`이다(인스타 계약 1.4).
- `/generate`는 두 단계 흐름(`/brief`→`/post`) 이전 방식이다. 새 연동에는 쓰지 않는다.
- 요청·응답 칸은 `app/schemas.py`(광고), `app/publishing/api_schemas.py`(인스타)에 있다. 서버를 띄우면 `/docs`에서도 볼 수 있다.
- 오류 모양은 공통으로 `{"error": {"code", "message", "fields"}}`이다. `message`에는 정해진 안내 문장만 넣고 외부 오류 원문이나 사장님 입력은 넣지 않는다.

### 2.1 `POST /brief`

- 입력: 가게(이름·카테고리·한 줄 소개), 전체 메뉴, 광고할 메뉴(이름·가격·묘사), 오늘 영업(장소·시간·프로모션), 분위기.
- 모델에 넣지 않는 것: 장소, 영업 시간, 프로모션, 사진. 이 값은 코드가 기획서에 그대로 붙인다.
- 출력 `brief`의 주요 칸: `brief_version`(지금 `v6z6`), `hero_appeal`, `owner_appeals`, `food_appeals`, `visual_appeals`, `how_to_eat`, `owner_notes`, `menu_board`, `mood`, `fact_rules`, `creative_rules`.
- `issues`가 있으면 Backend는 기획서를 이미지 엔진에 넘기지 않는다(보류).

### 2.2 `POST /post`

- 입력: 지금 매장·영업 정보, `/brief` 기획서, 이미지 엔진 결과, SNS 완성 이미지.
- 흐름 (`app/generators/post.py`)
  1. 생성 (이미지 봄): 긴 게시글 후보 3개, 짧은 게시글, 랜딩 소개 글, 해시태그 5개
  2. 코드 검사 (`validators/post_spots.py`): 고칠 만한 곳을 찾는다. 글을 버리지는 않는다
  3. 편집 (이미지 안 봄): 다섯 글을 한 번에 보내 고칠 곳만 고친다
  4. 심사 (이미지 안 봄): 후보마다 점수를 받아 하나를 고르고, 함께 올릴 글은 사실만 확인한다
- 출력: `post`, `short_post`, `hashtags`, `landing_intro`, `issues`, `meta`.
  - `meta`에는 호출마다 `model`, `elapsed_seconds`, 토큰 수가 들어 있다(생성·편집·심사 3개).
  - 가게 줄, 메뉴, 해시태그는 게시할 때 붙인다.

### 2.3 시간

- 모델 호출 한 번의 상한은 읽기 60초, 연결 5초다. 재시도는 하지 않는다(`ad_copy.py` `MAX_RETRIES = 0`).
- 권장 Backend 타임아웃은 `/brief` 90초, `/post` 200초이고, 둘 다 자동 재전송은 끈다. `/post`는 보통 1~2분 걸린다. 첫 연동 시험에서 실측한 뒤 다시 정한다(#85).

### 2.4 인스타 게시 `/instagram/*`

- 계약: [`../shared/contracts/instagram-publish.md`](../shared/contracts/instagram-publish.md) (오류 code, 미전송·거절 기준, 시간, v1 규칙)
- 배경과 결정 이유: [`docs/instagram-publish-proposal.md`](docs/instagram-publish-proposal.md) (#74)
- 서비스 제공자의 인스타 비즈니스 계정 하나로 게시한다. 사장님 개인 SNS 정보는 받지 않는다.
- v1에서는 같은 게시 요청에 `/publish`를 다시 부르지 않는다. 결과를 모르면 `/reconcile`로 확인한다.

## 3. 폴더

```text
llm/
├── app/
│   ├── main.py              # 앱 조립, /health·/generate·/brief·/post
│   ├── schemas.py           # LLM 출력 모양 + 검증 패키지의 계약 모델을 다시 내보냄
│   ├── generators/
│   │   ├── ad_copy.py       # OpenAI 호출(시간·재시도), /generate
│   │   ├── prompt.py        # /brief 기획서
│   │   ├── post.py          # /post 생성·편집·심사·고르기
│   │   └── caption.py       # 인스타에 올릴 글 조립 (게시글 + 가게 정보, 길이·태그 검사)
│   ├── validators/          # 기획서·게시글 코드 검사 (brief, post, post_spots, rules, text)
│   └── publishing/          # 인스타 게시 (api, api_schemas, instagram, checks)
├── contracts/               # 검증 패키지 quokka-llm-contracts (#91): /brief·/post 계약 모델, BRIEF_VERSION,
│   │                        #   Backend가 쓰는 validate_request·validate_response·post_limits
│   ├── quokka_llm_contracts/
│   │   └── vectors/         # 테스트 벡터 (wheel에 들어가 Backend 테스트도 같은 파일을 돌린다)
│   └── make_vectors.py      # 벡터 다시 만들기 (LLM 서버 코드 필요, wheel에 안 들어감)
├── prompts/                 # 프롬프트 원문과 CHANGELOG.md
├── docs/                    # LLM 쪽 협의안
├── tests/                   # pytest (실제 OpenAI·Meta를 부르지 않는 가짜 클라이언트 사용)
├── vendor/                  # Docker용 공식 wheel과 해시가 담긴 install.txt
├── requirements-runtime.txt # Docker와 로컬 공통 의존성
├── requirements.txt         # 로컬 실행용 (공통 의존성 + ./contracts)
├── requirements-dev.txt     # + pytest
└── Dockerfile               # python:3.12-slim, 포트 8001
```

## 4. 환경변수 (`llm/.env`)

값은 `llm/.env`에만 둔다. 출력, 로그, 예시, Git에 넣지 않는다.

| 이름 | 쓰는 곳 | 필수 |
|---|---|---|
| `OPENAI_API_KEY` | `/brief`·`/post`·`/generate` | 필수 (없으면 503) |
| `OPENAI_MODEL` | 같음 | 필수 |
| `LLM_SERVICE_TOKEN` | 서비스 인증 (32자 이상) | 필수 (없으면 `/health` 밖 모든 경로를 막음) |
| `IG_USER_ID`, `IG_API_HOST`, `IG_ACCESS_TOKEN` | 인스타 게시 계정 | 인스타 경로에 필수 |
| `IG_API_VERSION` | Graph API 버전 (`v27.0` 꼴) | 선택 |

## 5. 실행과 테스트

Python 3.12 기준이다. 명령은 `llm/`에서 실행한다.

```bash
# 가상환경과 의존성
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt   # Linux·macOS: .venv/bin/python
.venv/Scripts/python -m pip install -e ./contracts             # 검증 패키지를 고치면서 쓸 때 (편집 모드)

# 로컬 서버
.venv/Scripts/python -m uvicorn app.main:app --host 127.0.0.1 --port 8001 --env-file .env

# 테스트 (실제 API를 부르지 않는다)
.venv/Scripts/python -m pytest
```

- requirements.txt는 검증 패키지를 `./contracts`로 설치한다. 이렇게 설치하면 그때의 복사본이 들어가서,
  `contracts/`를 고쳐도 다시 설치하기 전까지 반영되지 않는다. 패키지를 고칠 때는 위의 편집 모드(`-e`)로 설치한다.
- 테스트 벡터를 다시 만들 때: `PYTHONPATH=. .venv/Scripts/python contracts/make_vectors.py`
- 실제 OpenAI·Meta 호출은 비용이 들고 실제 게시가 될 수 있다. 담당자가 요청한 호출만 한다. 운영 계정으로 게시 시험을 하지 않는다.
- 개발 서버 주소와 토큰은 비공개 채널로만 주고받는다.

### Docker 이미지

`llm/`에서 BuildKit으로 `docker build -t quokka-llm .`을 실행한 뒤
`docker run --env-file .env -p 8001:8001 quokka-llm`으로 시작한다.

Docker는 공통 의존성을 먼저 설치하고, 빌드 중에만 `vendor/`를 마운트해
[공식 wheel 0.1.0](https://github.com/mackievboy/quokka-ai-project/releases/tag/quokka-llm-contracts-v0.1.0)을
`install.txt`의 SHA-256으로 검증해 설치한다. 해시가 다르거나 `pip check`가 실패하면 빌드가 중단된다.
`contracts/`의 로컬 수정은 이미지에 반영되지 않는다.

버전을 올릴 때는 Backend와 같은 릴리스에서 wheel과 `install.txt`를 받아 `vendor/`의 두 파일을 함께 교체한다.
클린 빌드 후 `GET /health`의 `contracts_version`과 릴리스 버전이 일치하는지 확인한다.

## 6. 프롬프트를 바꿀 때

- 프롬프트는 `prompts/`에 있다.
  - 기획서: `brief_system.txt`, `brief_user.txt`, `brief_fact_rules.txt`, `brief_creative_rules.txt`
  - 게시글: 생성 `post_system.txt`·`post_user.txt`, 편집 `post_edit_system.txt`, 심사 `post_judge_system.txt`
  - `/generate`: `system.txt`, `user.txt`
- 바꾸면 [`prompts/CHANGELOG.md`](prompts/CHANGELOG.md)에 바꾼 것, 이유, 확인 결과(모델, 호출 수, 비용)를 적는다.
- 기획서 프롬프트나 규칙 줄을 바꾸면 `schemas.py`의 `BRIEF_VERSION`을 올린다. 기획서 모양은 Backend·Image와의 계약이라 함께 협의한다.

## 7. 관련 문서

| 문서 | 내용 |
|---|---|
| [`../shared/contracts/instagram-publish.md`](../shared/contracts/instagram-publish.md) | 인스타 게시 계약 (#88) |
| [`../shared/contracts/owner-ad-jobs.md`](../shared/contracts/owner-ad-jobs.md) | 점주 권한·광고 작업 접수 계약 후보 (Backend) |
| [`docs/instagram-publish-proposal.md`](docs/instagram-publish-proposal.md) | 인스타 게시 협의안 (#74) |
| [#84](https://github.com/mackievboy/quokka-ai-project/pull/84), [#91](https://github.com/mackievboy/quokka-ai-project/pull/91) | Backend LLM 어댑터, 검증 패키지 협의안 |
| [#85](https://github.com/mackievboy/quokka-ai-project/issues/85) | LLM 개발 서버 배포 |
