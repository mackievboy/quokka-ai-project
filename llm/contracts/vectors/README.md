# 검증 패키지 테스트 벡터

`quokka-llm-contracts`의 함수 3개에 넣을 예시 입력과 기대 결과다 (#91 5절).
LLM 테스트(`llm/tests/test_contracts.py`)와 Backend 테스트가 같은 파일을 돌려 같은 결과가 나오는지 확인한다.

## 파일

| 파일 | 함수 | 사례마다 넣는 칸 |
|---|---|---|
| `validate_request.json` | `validate_request(stage, payload)` | `stage`, `payload` |
| `validate_response.json` | `validate_response(stage, request, response)` | `stage`, `request`, `response` |
| `post_limits.json` | `post_limits(request, response)` | `request`, `response` |

모양

```json
{"contracts_version": "0.1.0", "function": "validate_request", "cases": [
  {"name": "...", "stage": "brief", "payload": {...}, "expected": true, "codes": []}
]}
```

- `expected`: 함수가 돌려줄 `True`/`False`
- `codes`: 같은 인자로 부른 `explain_*` 함수가 돌려줄 code 목록 (순서까지 같다). `expected`가 `true`면 빈 목록
- 사례 하나가 한 줄이다. 파일 전체는 보통 JSON으로 읽으면 된다

## 돌리는 법 (Backend 예)

```python
import json
from quokka_llm_contracts import explain_post_limits, explain_request, explain_response
from quokka_llm_contracts import post_limits, validate_request, validate_response

FUNCTIONS = {
    "validate_request": (validate_request, explain_request, ("stage", "payload")),
    "validate_response": (validate_response, explain_response, ("stage", "request", "response")),
    "post_limits": (post_limits, explain_post_limits, ("request", "response")),
}

doc = json.load(open("validate_request.json", encoding="utf-8"))
check, explain, names = FUNCTIONS[doc["function"]]
for case in doc["cases"]:
    args = [case[n] for n in names]
    assert check(*args) is case["expected"], case["name"]
    assert explain(*args) == case["codes"], case["name"]
```

## 값

- 가게·메뉴·장소는 모두 가상 값이다. 사업자번호·인증정보·실제 사진은 없다 (이미지는 PNG 머리 바이트만 있는 작은 값).
- 정상 응답은 LLM 서버를 가짜 AI 클라이언트로 돌려 얻은 실제 응답이다. 처리 시간(`elapsed_seconds`)만 1.5로 고정했다.

## 다시 만들기

`llm/`에서 `PYTHONPATH=. .venv/Scripts/python contracts/vectors/make_vectors.py contracts/vectors`
(Linux·macOS는 `.venv/bin/python`).
스크립트는 기대 결과를 손으로 적어 두고, 쓰기 전에 패키지 함수로 다시 돌려 하나라도 다르면 쓰지 않고 멈춘다.
버전을 올릴 때 이전 버전 벡터가 새 버전에서도 같은 결과인지(느슨해지는 수정이면 `True`는 계속 `True`) 확인한다.
