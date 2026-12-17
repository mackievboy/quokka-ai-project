"""두 단계 흐름 1단계 API (POST /brief) 확인. 가짜 클라이언트만 쓰고 진짜 OpenAI 클라이언트는 막는다."""

import json

import openai
import pytest
from fastapi.testclient import TestClient

from app import main
from app.generators.prompt import build_brief
from app.main import app, get_structured_client, get_structured_client_factory
from app.schemas import BriefDraft, BriefRequest
from tests.fakes import SAMPLE_BRIEF_DRAFT, FakeStructuredClient
from tests.helpers import REQUEST_DATA, edited, AUTH, SERVICE_TOKEN
from app.service_auth import SERVICE_TOKEN_ENV

REQUEST = BriefRequest.model_validate(REQUEST_DATA)
DRAFT = BriefDraft.model_validate(SAMPLE_BRIEF_DRAFT)

api = TestClient(app, headers=AUTH)


@pytest.fixture(autouse=True)
def _service_token(monkeypatch: pytest.MonkeyPatch) -> None:
    """생성 경로는 서비스 토큰이 필요하다. 이 파일의 요청은 맞는 토큰(AUTH)을 보낸다."""
    monkeypatch.setenv(SERVICE_TOKEN_ENV, SERVICE_TOKEN)


class _Blocked:
    def __init__(self, *args, **kwargs):
        raise AssertionError("실제 OpenAI 클라이언트가 만들어졌습니다")


@pytest.fixture(autouse=True)
def _isolate(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(openai, "OpenAI", _Blocked)
    get_structured_client.cache_clear()
    yield
    app.dependency_overrides.clear()
    get_structured_client.cache_clear()


def use(fake: FakeStructuredClient) -> FakeStructuredClient:
    app.dependency_overrides[get_structured_client_factory] = lambda: lambda: fake
    return fake


def test_정상_생성():
    fake = use(FakeStructuredClient())
    response = api.post("/brief", json=REQUEST_DATA)
    assert response.status_code == 200
    body = response.json()
    assert body["brief"] == json.loads(build_brief(REQUEST, DRAFT).model_dump_json())
    assert body["issues"] == []
    assert body["meta"]["model"] == "fake"
    assert len(fake.calls) == 1


def test_규칙_위반이_있어도_200과_대문자_code():
    use(FakeStructuredClient(json.dumps(dict(SAMPLE_BRIEF_DRAFT, hero_appeal="다른 말"), ensure_ascii=False)))
    response = api.post("/brief", json=REQUEST_DATA)
    assert response.status_code == 200
    assert [(i["field"], i["code"]) for i in response.json()["issues"]] == [("hero_appeal", "HERO_NOT_IN_APPEALS")]


def test_잘못된_입력은_400이고_생성하지_않음():
    fake = use(FakeStructuredClient())
    response = api.post("/brief", json=edited(lambda d: d["store"].update(name="")))
    assert response.status_code == 400
    assert response.json()["error"] == {
        "code": "INVALID_REQUEST", "message": "요청 내용을 확인해 주세요", "fields": ["store.name"],
    }
    assert fake.calls == []


def test_깨진_생성_결과는_503():
    use(FakeStructuredClient("{not json"))
    response = api.post("/brief", json=REQUEST_DATA)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SERVICE_UNAVAILABLE"


def test_키가_없으면_500():
    response = api.post("/brief", json=REQUEST_DATA)
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"
    assert "OPENAI" not in response.text


def test_main이_같은_팩토리를_씀():
    assert main.get_structured_client_factory() is main.get_structured_client


# #80 Backend 리뷰: /brief → /post 왕복

def _post(brief: dict, replies: list[str]):
    """/brief가 돌려준 기획서를 그대로 /post에 넣는다. replies: /post가 부를 모델의 차례별 답."""
    from tests.fakes import ScriptedStructuredClient
    from tests.post_samples import POST_DATA

    fake = ScriptedStructuredClient(replies)
    app.dependency_overrides[get_structured_client_factory] = lambda: lambda: fake
    return api.post("/post", json=dict(POST_DATA, brief=brief)), fake


@pytest.mark.parametrize(("changes", "field"), [
    ({"product": "가" * 301}, "product"),
    ({"owner_notes": [{"kind": "숫자", "text": "하루 100인분"}] * 11}, "owner_notes"),
    ({"how_to_eat": {"text": "가" * 151, "basis": "음식 이해"}}, "how_to_eat.text"),
])
def test_post에_못_넣는_기획서는_brief에서_issue로_알림(changes, field):
    use(FakeStructuredClient(json.dumps(dict(SAMPLE_BRIEF_DRAFT, **changes), ensure_ascii=False)))
    body = api.post("/brief", json=REQUEST_DATA).json()
    assert [(i["field"], i["code"]) for i in body["issues"] if i["field"] == field] in (
        [(field, "TOO_LONG")], [(field, "TOO_MANY")]
    )
    response, fake = _post(body["brief"], [])
    assert response.status_code == 400  # 실제로 /post에 넣을 수 없다
    assert fake.calls == []


def test_issue_없는_brief_결과는_그대로_post에서_200():
    from tests.post_samples import GOOD_CAPTION, draft_text, edit_text, judge_text, score

    use(FakeStructuredClient())
    body = api.post("/brief", json=REQUEST_DATA).json()
    assert body["issues"] == []
    response, _ = _post(body["brief"], [draft_text([GOOD_CAPTION]), edit_text({}), judge_text([score("A")])])
    assert response.status_code == 200, response.text
