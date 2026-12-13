"""두 단계 흐름 2단계 API (POST /post) 확인. 가짜 클라이언트만 쓰고 진짜 OpenAI 클라이언트는 막는다."""

import openai
import pytest
from fastapi.testclient import TestClient

from app.main import app, get_structured_client, get_structured_client_factory
from tests.fakes import FakeStructuredClient, ScriptedStructuredClient
from tests.post_samples import (
    GOOD_CAPTION, HASHTAGS, LANDING, POST_DATA, SHORT_POST, draft_text, edit_text, judge_text, post_data, score,
)

api = TestClient(app)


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


def use(fake):
    app.dependency_overrides[get_structured_client_factory] = lambda: lambda: fake
    return fake


def test_필요한_칸만_돌려줌():
    use(ScriptedStructuredClient([draft_text([GOOD_CAPTION]), edit_text({}), judge_text([score("A")])]))
    response = api.post("/post", json=POST_DATA)
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"post", "short_post", "hashtags", "landing_intro", "issues", "meta"}
    assert (body["post"], body["short_post"], body["hashtags"], body["landing_intro"]) == (
        GOOD_CAPTION.strip(), SHORT_POST, HASHTAGS, LANDING)
    assert body["issues"] == []
    assert [m["step"] for m in body["meta"]] == ["generate", "edit", "judge"]
    assert body["meta"][0] == {"step": "generate", "model": "fake", "elapsed_seconds": body["meta"][0]["elapsed_seconds"],
                               "input_tokens": 10, "output_tokens": 5}
    # 우리만 쓰는 칸은 내보내지 않는다
    for hidden in ("input_read", "candidates", "approach", "scores", "weak_points"):
        assert hidden not in response.text


def test_사실_문제는_issues로_알리고_모델_원문은_내보내지_않음():
    secret = "간판에 없는 할인 문구를 엔진이 넣음"
    judge_secret = "없는 재료를 말함"
    use(ScriptedStructuredClient([
        draft_text([GOOD_CAPTION], input_read={"lettering": [], "appeals": [], "fact_check": [secret]}),
        edit_text({}),
        judge_text([score("A", fact_pass=False, issues=[judge_secret])]),
    ]))
    response = api.post("/post", json=POST_DATA)
    assert response.status_code == 200
    issues = response.json()["issues"]
    assert {(i["field"], i["code"]) for i in issues} == {("image", "IMAGE_UNSUPPORTED_CLAIM"), ("post", "FACT_CHECK_FAILED")}
    assert secret not in response.text and judge_secret not in response.text


def test_잘못된_이미지는_400이고_생성하지_않음():
    fake = use(FakeStructuredClient())
    response = api.post("/post", json=post_data(image={"media_type": "image/jpeg", "data": POST_DATA["image"]["data"]}))
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_REQUEST"
    assert response.json()["error"]["fields"] == ["image"]
    assert fake.calls == []
    assert POST_DATA["image"]["data"] not in response.text  # 입력값을 되돌려 보내지 않음


def test_깨진_생성_결과는_503():
    use(FakeStructuredClient("{not json"))
    response = api.post("/post", json=POST_DATA)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SERVICE_UNAVAILABLE"


def test_키가_없으면_500():
    response = api.post("/post", json=POST_DATA)
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"
