# quokka-llm-contracts (LLM 검증 패키지)

Backend가 LLM 결과를 저장·게시하기 전에 확인하는 함수와, `/brief`·`/post` 요청·응답 모델을 담은 패키지다.
LLM 서버(`llm/app`)도 같은 패키지를 써서 두 쪽의 판정이 같다. 협의안: `llm/docs/validation-package-proposal.md` (#91).

```python
from quokka_llm_contracts import validate_request, validate_response, post_limits
from quokka_llm_contracts import explain_request, explain_response, explain_post_limits  # 실패 이유 code
```

- 함수 규칙과 code 목록: `quokka_llm_contracts/api.py`, `codes.py`
- 테스트 벡터와 돌리는 법: `quokka_llm_contracts/vectors/README.md` (wheel에 들어 있다)
- 라이브러리는 `pydantic`·`regex`뿐이다. 모델 호출·파일·네트워크·환경 변수를 쓰지 않는다.

## 개발할 때

`llm/`에서 `.venv/Scripts/python -m pip install -e ./contracts` (편집 모드).
`requirements.txt`의 `./contracts`는 설치할 때의 복사본을 넣으므로, 고친 내용이 바로 반영되지 않는다.

## wheel 만들기 (버전을 낼 때)

PR이 병합된 commit에서 만든다. 커밋 전 코드로 만든 wheel은 내지 않는다.

```bash
# llm/ 에서, 깨끗한 Python 3.12 환경으로
py -3.12 -m venv /tmp/qlc-build                                    # Linux·macOS: python3.12 -m venv
export SOURCE_DATE_EPOCH=$(git log -1 --format=%ct)                # 만든 시각을 commit 시각으로 고정
/tmp/qlc-build/Scripts/python -m pip wheel --no-deps ./contracts -w /tmp/qlc-dist
sha256sum /tmp/qlc-dist/quokka_llm_contracts-*.whl
```

- wheel에는 파일을 만든 시각이 들어간다. 그래서 그냥 다시 만들면 SHA-256이 매번 달라진다.
  `SOURCE_DATE_EPOCH`를 commit 시각으로 고정하면 같은 commit·같은 빌드 도구에서 같은 SHA-256이 나온다.
- 빌드 도구(setuptools) 버전이 달라도 SHA-256이 달라질 수 있다. 쓴 버전은 wheel 안 `*.dist-info/WHEEL`의 `Generator` 줄에 있다.
- **Backend에 넘긴 파일 하나가 그 버전의 원본이다.** 같은 버전을 다시 만들어 바꾸지 않는다. 고칠 것이 생기면 새 버전을 낸다.
- 알릴 것: 버전, `BRIEF_VERSION`, 만든 commit, wheel SHA-256, setuptools 버전, 의존성 범위(pydantic·regex).

## 설치 시험 (Backend 절차와 같게, #91 4절)

1. 새 환경에 `pydantic`·`regex`를 먼저 설치한다.
2. `<wheel 경로> --hash=sha256:<SHA-256>` 한 줄짜리 파일을 만들고 `pip install --require-hashes --no-deps -r <그 파일>`로 설치한다.
3. `pip check`로 의존성을 확인한다.
4. LLM 서버 코드가 없는 곳에서 설치된 패키지 안의 벡터(`files("quokka_llm_contracts") / "vectors"`)를 돌려
   모든 사례가 기대 결과와 같은지 본다.

## 버전 올리기 (#91 4절)

- `quokka_llm_contracts/__init__.py`의 `VERSION`을 바꾼다. `/health`의 `contracts_version`도 이 값을 쓴다.
- 0.x 동안: 검사가 엄격해지거나 칸·code가 바뀌거나 빠지면, 또는 기획서 판이 바뀌면 두 번째 자리(0.1 → 0.2). Backend에 미리 알린다.
- 검사가 느슨해지는 수정(오탐 고치기, issue code 추가)은 세 번째 자리(0.1.0 → 0.1.1).
- 벡터를 다시 만들고(`python contracts/make_vectors.py`), 이전 버전 벡터의 `True`가 계속 `True`인지 확인한다.
