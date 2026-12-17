"""두 단계 흐름 2단계 API (POST /post) 확인. 가짜 클라이언트만 쓰고 진짜 OpenAI 클라이언트는 막는다."""

import openai
import pytest
from fastapi.testclient import TestClient

from app.main import app, get_structured_client, get_structured_client_factory
from tests.fakes import FakeStructuredClient, ScriptedStructuredClient
from tests.helpers import AUTH, SERVICE_TOKEN
from app.service_auth import SERVICE_TOKEN_ENV
from tests.post_samples import (
    GOOD_CAPTION, HASHTAGS, LANDING, POST_DATA, SHORT_POST, draft_text, edit_text, extra, judge_text, post_data, score,
)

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


def test_깨진_생성_결과는_503(caplog):
    use(FakeStructuredClient("{not json"))
    response = api.post("/post", json=POST_DATA)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SERVICE_UNAVAILABLE"
    assert caplog.messages == ["post_failed stage=generate kind=invalid_output reason=schema request_id=-"]
    assert "request_id" not in response.text and "stage" not in response.text


def test_키가_없으면_500():
    response = api.post("/post", json=POST_DATA)
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"



def test_편집한_짧은_글_랜딩의_없는_주장은_보류_issue():
    # #80 Backend 리뷰 재현: 긴 글은 사실 통과, 편집이 짧은 글·랜딩에 입력에 없는 인증을 넣음
    short = "모든 재료가 유기농 인증을 받았어요."
    landing = "모든 재료가 유기농 인증을 받았어요. 안심하고 드셔 보세요."
    use(ScriptedStructuredClient([
        draft_text([GOOD_CAPTION]),
        edit_text({"short": short, "landing": landing}),
        judge_text([score("A")], extras=[extra("short", fact_pass=False, issues=[short]),
                                         extra("landing", fact_pass=False, issues=[landing])]),
    ]))
    response = api.post("/post", json=POST_DATA)
    assert response.status_code == 200
    issues = [(i["field"], i["code"]) for i in response.json()["issues"]]
    assert ("short_post", "FACT_CHECK_FAILED") in issues and ("landing_intro", "FACT_CHECK_FAILED") in issues
    assert "유기농" not in str(response.json()["issues"])


def test_통과_표시와_사실_문제가_함께_오면_보류_issue():
    organic = GOOD_CAPTION.replace("말랑하고 쫄깃한 쌀떡", "유기농 인증을 받은 쌀떡")
    use(ScriptedStructuredClient([
        draft_text([organic]), edit_text({}),
        judge_text([score("A", issues=["유기농 인증을 받았다는 근거가 입력에 없습니다."])]),
    ]))
    response = api.post("/post", json=POST_DATA)
    assert response.status_code == 200
    assert ("post", "FACT_CHECK_FAILED") in [(i["field"], i["code"]) for i in response.json()["issues"]]


def test_같은_후보의_통과_탈락_중복으로_사실_탈락이_사라지지_않음():
    # #80 Backend 리뷰 2차 재현: A 탈락 + A 통과 + B 탈락 + C 탈락
    organic = GOOD_CAPTION.replace("말랑하고 쫄깃한 쌀떡", "유기농 인증을 받은 쌀떡")
    fail = ["입력에 없는 유기농 인증"]
    for a_rows in ([score("A", fact_pass=False, issues=fail), score("A")], [score("A"), score("A", fact_pass=False, issues=fail)]):
        use(ScriptedStructuredClient([
            draft_text([organic] * 3), edit_text({}),
            judge_text([*a_rows, score("B", fact_pass=False, issues=fail), score("C", fact_pass=False, issues=fail)]),
        ]))
        response = api.post("/post", json=POST_DATA)
        assert response.status_code == 200
        assert ("post", "FACT_CHECK_FAILED") in [(i["field"], i["code"]) for i in response.json()["issues"]]
