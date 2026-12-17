"""검증 패키지(llm/contracts, #91) 확인. 가짜 클라이언트만 쓰고 진짜 OpenAI 클라이언트는 막는다.

1. 테스트 벡터(패키지 안 vectors/*.json, wheel에 들어감): Backend 테스트도 같은 파일을 돌려 같은 결과를 확인한다.
2. LLM 서버가 실제로 내는 응답은 validate_response·post_limits를 통과한다.
3. 공통 규칙: 받은 dict를 바꾸지 않는다, 예외를 던지지 않는다, 정해 둔 code만 돌려준다.
"""

import ast
import copy
import json
import math
from importlib.resources import files
from pathlib import Path

import openai
import pytest
from fastapi.testclient import TestClient

import quokka_llm_contracts as contracts
from app.generators import ad_copy
from app.main import app, get_structured_client, get_structured_client_factory
from app.service_auth import SERVICE_TOKEN_ENV
from quokka_llm_contracts import (
    EXPLAIN_CODES,
    KNOWN_ISSUE_CODES,
    VERSION,
    explain_post_limits,
    explain_request,
    explain_response,
    post_limits,
    validate_request,
    validate_response,
)
from quokka_llm_contracts.facts import format_business_hours
from tests.fakes import FakeStructuredClient, ScriptedStructuredClient
from tests.helpers import AUTH, REQUEST_DATA, SERVICE_TOKEN
from tests.post_samples import POST_DATA, draft_text, edit_text, judge_text, score

LLM_DIR = Path(__file__).resolve().parents[1]
# Backend와 같은 방법으로 찾는다: 설치된 패키지 안의 vectors/
VECTORS = Path(str(files("quokka_llm_contracts") / "vectors"))

FUNCTIONS = {
    "validate_request": (validate_request, explain_request, ("stage", "payload")),
    "validate_response": (validate_response, explain_response, ("stage", "request", "response")),
    "post_limits": (post_limits, explain_post_limits, ("request", "response")),
}


def _vector_cases() -> list:
    cases = []
    for path in sorted(VECTORS.glob("*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        for case in doc["cases"]:
            cases.append(pytest.param(doc["function"], case, id=f"{path.stem}:{case['name']}"))
    return cases


# ---------------------------------------------------------------------------
# 1. 테스트 벡터
# ---------------------------------------------------------------------------


def test_벡터_파일_세_개와_버전():
    files = sorted(p.name for p in VECTORS.glob("*.json"))
    assert files == ["post_limits.json", "validate_request.json", "validate_response.json"]
    for path in VECTORS.glob("*.json"):
        doc = json.loads(path.read_text(encoding="utf-8"))
        assert doc["contracts_version"] == VERSION
        assert doc["function"] in FUNCTIONS
        assert len({case["name"] for case in doc["cases"]}) == len(doc["cases"])  # 이름이 겹치지 않음


@pytest.mark.parametrize(("function", "case"), _vector_cases())
def test_벡터(function: str, case: dict):
    check, explain, arg_names = FUNCTIONS[function]
    args = [case[name] for name in arg_names]
    before = copy.deepcopy(args)
    assert explain(*args) == case["codes"]
    assert check(*args) is case["expected"]
    assert args == before  # 받은 dict를 바꾸지 않는다


# ---------------------------------------------------------------------------
# 2. LLM 서버 응답이 통과하는지
# ---------------------------------------------------------------------------

api = TestClient(app, headers=AUTH)  # 생성 경로는 서비스 토큰이 필요하다 (#95)


class _Blocked:
    def __init__(self, *args, **kwargs):
        raise AssertionError("실제 OpenAI 클라이언트가 만들어졌습니다")


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(openai, "OpenAI", _Blocked)
    monkeypatch.setenv(SERVICE_TOKEN_ENV, SERVICE_TOKEN)
    get_structured_client.cache_clear()

    def use(fake) -> None:
        app.dependency_overrides[get_structured_client_factory] = lambda: lambda: fake

    yield use
    app.dependency_overrides.clear()
    get_structured_client.cache_clear()


def test_서버의_brief_요청과_응답이_통과(server):
    server(FakeStructuredClient())
    assert validate_request("brief", REQUEST_DATA)
    response = api.post("/brief", json=REQUEST_DATA)
    assert response.status_code == 200
    assert explain_response("brief", REQUEST_DATA, response.json()) == []


def test_서버의_post_요청과_응답이_통과(server):
    server(ScriptedStructuredClient([draft_text(), edit_text({}), judge_text([score("A")])]))
    assert validate_request("post", POST_DATA)
    response = api.post("/post", json=POST_DATA)
    assert response.status_code == 200
    body = response.json()
    assert explain_response("post", POST_DATA, body) == []
    assert explain_post_limits(POST_DATA, body) == []


@pytest.mark.parametrize(
    ("stage", "payload"),
    [
        ("brief", dict(REQUEST_DATA, store=dict(REQUEST_DATA["store"], name=""))),
        ("brief", dict(REQUEST_DATA, extra=1)),
        ("post", dict(POST_DATA, store=dict(POST_DATA["store"], intro="소개"))),
    ],
)
def test_False인_요청은_서버도_400(server, stage: str, payload: dict):
    # 요청 검사는 서버가 400 INVALID_REQUEST로 거절하는 조건과 같다 (#91 3.1)
    server(FakeStructuredClient())
    assert not validate_request(stage, payload)
    assert api.post(f"/{stage}", json=payload).status_code == 400


def test_영업_시간_글은_서버와_같은_함수():
    assert ad_copy.format_business_hours is format_business_hours


# ---------------------------------------------------------------------------
# 3. 공통 규칙
# ---------------------------------------------------------------------------

_loop: dict = {}
_loop["self"] = _loop

WEIRD = [None, 1, "글", [], {}, object(), _loop, {"store": math.nan}, {"store": {1, 2}}]


@pytest.mark.parametrize("weird", WEIRD)
def test_이상한_입력에도_예외_없이_False(weird):
    for stage in ("brief", "post", "image", None):
        assert validate_request(stage, weird) is False
        assert validate_response(stage, weird, weird) is False
        assert validate_response(stage, REQUEST_DATA, weird) is False
    assert post_limits(weird, weird) is False
    assert post_limits(POST_DATA, weird) is False


def test_explain은_정해_둔_code만():
    seen = set()
    for weird in WEIRD:
        seen |= set(explain_request("brief", weird)) | set(explain_response("post", POST_DATA, weird))
        seen |= set(explain_post_limits(weird, weird))
    for path in VECTORS.glob("*.json"):
        for case in json.loads(path.read_text(encoding="utf-8"))["cases"]:
            seen |= set(case["codes"])
    assert seen <= EXPLAIN_CODES


def test_explain에_입력_글이_들어가지_않음():
    secret = "비밀입력글"
    payload = dict(REQUEST_DATA, store=dict(REQUEST_DATA["store"], name=secret * 10, **{secret: 1}))
    assert secret not in json.dumps(explain_request("brief", payload), ensure_ascii=False)


def test_내부_오류는_예외_대신_check_error(monkeypatch: pytest.MonkeyPatch):
    def broken(*args):
        raise RuntimeError("bug")

    monkeypatch.setattr("quokka_llm_contracts.api.post_limit_codes", broken)
    assert explain_post_limits(POST_DATA, {"post": "a"}) == ["response.schema"]  # 모양 검사가 먼저
    body = {"post": "a", "short_post": "b", "hashtags": [], "landing_intro": "c", "issues": [], "meta": []}
    assert explain_post_limits(POST_DATA, body) == ["check.error"]
    assert post_limits(POST_DATA, body) is False


def test_패키지는_정해진_것만_내보냄():
    assert set(contracts.__all__) == {
        "BRIEF_VERSION", "EXPLAIN_CODES", "KNOWN_ISSUE_CODES", "VERSION", "explain_post_limits", "explain_request",
        "explain_response", "post_limits", "validate_request", "validate_response",
    }


# ---------------------------------------------------------------------------
# 아는 issue code 목록이 LLM 검사기와 같은지
# ---------------------------------------------------------------------------


def _issue_codes(*files: str) -> set[str]:
    # 검사기 코드에서 add(field, "code", …)·Issue(field, "code", …)의 code 글을 모은다 (API는 대문자로 바꿔 보낸다)
    codes = set()
    for name in files:
        tree = ast.parse((LLM_DIR / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and len(node.args) >= 2:
                func = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
                if func in ("add", "Issue") and isinstance(node.args[1], ast.Constant):
                    codes.add(node.args[1].value.upper())
    return codes


def test_아는_issue_code가_검사기와_같음():
    assert KNOWN_ISSUE_CODES["brief"] == _issue_codes("app/validators/brief.py")
    assert KNOWN_ISSUE_CODES["post"] == _issue_codes("app/validators/post.py", "app/generators/post.py")
