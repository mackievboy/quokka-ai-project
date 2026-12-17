"""생성 API 공통 오류 처리와 등록 경로를 확인한다.

가짜 클라이언트만 쓰고, 진짜 OpenAI 클라이언트가 만들어지면 바로 실패하게 막아 둔다.
"""

import copy
import logging

import openai
import pytest
from fastapi.testclient import TestClient

from app.generators.ad_copy import AdGenerationError
from app import main
from app.main import app, get_structured_client, get_structured_client_factory
from tests.fakes import FakeStructuredClient
from tests.helpers import REQUEST_DATA, AUTH, SERVICE_TOKEN
from app.service_auth import SERVICE_TOKEN_ENV

FAKE_SECRET = "sk-test-SHOULD-NEVER-APPEAR"
client = TestClient(app, headers=AUTH)


@pytest.fixture(autouse=True)
def _service_token(monkeypatch: pytest.MonkeyPatch) -> None:
    """생성 경로는 서비스 토큰이 필요하다. 이 파일의 요청은 맞는 토큰(AUTH)을 보낸다."""
    monkeypatch.setenv(SERVICE_TOKEN_ENV, SERVICE_TOKEN)


class _Blocked:
    def __init__(self, *args, **kwargs):
        raise AssertionError("실제 OpenAI 클라이언트가 만들어졌습니다")


@pytest.fixture(autouse=True)
def _isolate(monkeypatch: pytest.MonkeyPatch):
    """테스트마다 진짜 클라이언트를 막고, 끝나면 가짜 클라이언트 설정을 지운다."""
    monkeypatch.setattr(openai, "OpenAI", _Blocked)
    get_structured_client.cache_clear()
    yield
    app.dependency_overrides.clear()
    get_structured_client.cache_clear()


def use(fake: FakeStructuredClient) -> FakeStructuredClient:
    # 의존성은 "클라이언트를 만드는 함수"를 넘긴다. 가짜 클라이언트를 돌려주는 함수로 바꿔 끼운다.
    app.dependency_overrides[get_structured_client_factory] = lambda: lambda: fake
    return fake


def post(body: dict):
    return client.post("/brief", json=body)


def test_generate_removed():
    assert "/generate" not in app.openapi()["paths"]
    assert client.post("/generate", json=REQUEST_DATA).status_code == 404
    assert TestClient(app).post("/generate", json=REQUEST_DATA).status_code == 404


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    # contracts_version: 검증 패키지 버전 (#91 10번, Backend가 설치한 버전과 같은지 보는 진단용)
    assert response.json() == {"status": "ok", "contracts_version": "0.1.0"}


def _with(path: list, value: object) -> dict:
    data = copy.deepcopy(REQUEST_DATA)
    cur = data
    for key in path[:-1]:
        cur = cur[key]
    cur[path[-1]] = value
    return data


@pytest.mark.parametrize(("body", "fields"), [
    pytest.param(_with(["store", "name"], "가" * 31), ["store.name"], id="가게 이름 31자"),
    pytest.param({"store": REQUEST_DATA["store"]}, ["today"], id="today 빠짐"),
    pytest.param({**REQUEST_DATA, "extra": 1}, ["extra"], id="모르는 칸"),
    pytest.param(_with(["store", "menus", 1, "price"], -1), ["store.menus[1].price"], id="메뉴 가격 음수"),
])
def test_잘못된_입력은_400_INVALID_REQUEST(body, fields):
    fake = use(FakeStructuredClient())
    response = post(body)
    error = response.json()["error"]
    assert response.status_code == 400
    assert error["code"] == "INVALID_REQUEST"
    assert error["fields"] == fields
    assert set(error) == {"code", "message", "fields"}
    assert fake.calls == []  # 생성하지 않음 (OpenAI 비용 없음)


def test_400_응답에_입력값이_없음():
    use(FakeStructuredClient())
    response = post(_with(["store", "name"], "가" * 31))
    assert "가" * 31 not in response.text


def test_JSON이_깨진_요청은_400_fields_빈_목록():
    fake = use(FakeStructuredClient())
    response = client.post("/brief", content="{not json", headers={"content-type": "application/json"})
    error = response.json()["error"]
    assert response.status_code == 400
    assert error["code"] == "INVALID_REQUEST"
    assert error["fields"] == []
    assert fake.calls == []


@pytest.mark.parametrize(("kind", "status", "code"), [
    ("api_error", 503, "SERVICE_UNAVAILABLE"),
    ("incomplete", 503, "SERVICE_UNAVAILABLE"),
    ("refusal", 500, "GENERATION_REFUSED"),
    ("unknown_kind", 500, "INTERNAL_ERROR"),
])
def test_생성_실패_종류별_상태_코드(kind, status, code):
    use(FakeStructuredClient(error=AdGenerationError(kind, f"{kind} 외부 원문 SHOULD-NOT-LEAK")))
    response = post(REQUEST_DATA)
    error = response.json()["error"]
    assert response.status_code == status
    assert error["code"] == code
    assert error["fields"] == []
    assert set(error) == {"code", "message", "fields"}  # retryable·kind 칸 없음
    assert "SHOULD-NOT-LEAK" not in response.text  # 내부 메시지 원문을 보여 주지 않음


def test_설정이_없어도_잘못된_입력은_400이고_클라이언트를_만들지_않음(monkeypatch: pytest.MonkeyPatch):
    # 가짜 클라이언트 없이 진짜 의존성 경로. 클라이언트를 만들려고 하면 기록한다.
    made = []

    def spy():
        made.append(1)
        return get_structured_client()

    monkeypatch.setattr(main, "get_structured_client", spy)
    response = post({})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_REQUEST"
    assert set(response.json()["error"]["fields"]) == {"store", "today"}
    assert made == []  # 입력이 틀리면 클라이언트를 만들지 않음
    assert post(REQUEST_DATA).status_code == 500  # 정상 입력이면 그때 만들다가 설정 없음 → 500
    assert made == [1]


def test_예상_밖_오류도_500_INTERNAL_ERROR_JSON(caplog: pytest.LogCaptureFixture):
    use(FakeStructuredClient(error=RuntimeError("SENSITIVE_FAKE_ONLY")))
    with caplog.at_level(logging.DEBUG):
        response = post(REQUEST_DATA)  # 예외가 테스트 밖으로 던져지지 않아야 함
    assert response.status_code == 500
    assert response.headers["content-type"].startswith("application/json")
    assert response.json() == {
        "error": {"code": "INTERNAL_ERROR", "message": "서버 오류로 광고를 생성할 수 없습니다", "fields": []},
    }
    assert "SENSITIVE" not in response.text
    assert "꿀떡트럭" not in response.text  # 요청 본문도 넣지 않음
    assert "SENSITIVE" not in caplog.text  # 로그에도 원문 없음
    assert "꿀떡트럭" not in caplog.text
    assert "RuntimeError" in caplog.text  # 종류 이름만 남김


def test_본문을_읽지_못하면_400_INVALID_REQUEST():
    fake = use(FakeStructuredClient())
    response = client.post("/brief", content=b"\xff", headers={"content-type": "application/json"})
    assert response.status_code == 400
    assert response.json()["error"] == {"code": "INVALID_REQUEST", "message": "요청 내용을 확인해 주세요", "fields": []}
    assert fake.calls == []


def test_다른_HTTP_오류는_FastAPI_기본_모양():
    assert client.get("/no-such-path").status_code == 404
    assert client.get("/no-such-path").json() == {"detail": "Not Found"}
    assert client.get("/brief").status_code == 405


def test_어떤_응답에도_키가_새지_않음(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("OPENAI_API_KEY", FAKE_SECRET)
    responses = []
    use(FakeStructuredClient())
    responses.append(post(REQUEST_DATA))
    responses.append(post({**REQUEST_DATA, "extra": 1}))
    use(FakeStructuredClient(error=AdGenerationError("api_error", "OpenAI 연결 실패")))
    responses.append(post(REQUEST_DATA))
    for response in responses:
        assert FAKE_SECRET not in response.text
        assert "sk-" not in response.text


@pytest.mark.parametrize("path", ["/brief", "/post"])
def test_문서_명세(path):
    paths = client.get("/openapi.json").json()["paths"]
    responses = paths[path]["post"]["responses"]
    assert {"400", "500", "503"} <= set(responses)
    assert "502" not in responses
    assert responses["422"]["description"].startswith("사용하지 않음")  # FastAPI가 자동으로 넣는 422
