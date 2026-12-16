"""생성 경로(/brief·/post·/generate)의 서비스 토큰 확인.

토큰이 맞지 않으면 본문을 읽거나 모델을 부르기 전에 멈추는지 본다. 가짜 클라이언트만 쓴다.
"""

import json
import logging

import pytest
from fastapi.testclient import TestClient

from app.main import app, get_ad_client_factory, get_structured_client_factory
from app.service_auth import SERVICE_TOKEN_ENV
from tests.fakes import SAMPLE_AD_CONTENT, SAMPLE_BRIEF_DRAFT, FakeAdClient, FakeStructuredClient
from tests.helpers import AUTH, REQUEST_DATA, SERVICE_TOKEN

http = TestClient(app)
PATHS = ("/brief", "/post", "/generate")


@pytest.fixture
def made() -> list[str]:
    """모델 클라이언트를 만들려 한 횟수. 토큰이 틀리면 비어 있어야 한다."""
    calls: list[str] = []

    def structured():
        calls.append("structured")
        return FakeStructuredClient(json.dumps(SAMPLE_BRIEF_DRAFT, ensure_ascii=False))

    def ad():
        calls.append("ad")
        return FakeAdClient(json.dumps(SAMPLE_AD_CONTENT, ensure_ascii=False))

    app.dependency_overrides[get_structured_client_factory] = lambda: structured
    app.dependency_overrides[get_ad_client_factory] = lambda: ad
    yield calls
    app.dependency_overrides.clear()


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize(
    "header",
    [None, "", "Bearer", "Bearer wrong-token-0123456789abcdef0123", f"Basic {SERVICE_TOKEN}", SERVICE_TOKEN],
)
def test_토큰이_없거나_틀리면_401이고_모델을_부르지_않는다(monkeypatch, made, path, header):
    monkeypatch.setenv(SERVICE_TOKEN_ENV, SERVICE_TOKEN)
    headers = {} if header is None else {"Authorization": header}
    response = http.post(path, json=REQUEST_DATA, headers=headers)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json() == {"error": {"code": "UNAUTHORIZED", "message": "서비스 인증이 필요합니다", "fields": []}}
    assert made == []


@pytest.mark.parametrize("path", PATHS)
def test_본문을_읽기_전에_확인한다(monkeypatch, made, path):
    # 깨진 본문이라도 토큰이 틀리면 400이 아니라 401이다 (본문 검사보다 먼저).
    monkeypatch.setenv(SERVICE_TOKEN_ENV, SERVICE_TOKEN)
    response = http.post(path, content=b"{not json", headers={"Content-Type": "application/json"})
    assert response.status_code == 401
    assert made == []


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("configured", [None, "", "short-token"])
def test_서버에_토큰이_없으면_500이고_열어_두지_않는다(monkeypatch, made, caplog, path, configured):
    # 이 컴퓨터의 실제 환경 변수에 기대지 않도록, 없음(None)은 확실히 지운다
    if configured is None:
        monkeypatch.delenv(SERVICE_TOKEN_ENV, raising=False)
    else:
        monkeypatch.setenv(SERVICE_TOKEN_ENV, configured)
    caplog.set_level(logging.WARNING)
    response = http.post(path, json=REQUEST_DATA, headers={"Authorization": f"Bearer {configured or ''}"})
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"
    assert made == []
    assert "short-token" not in caplog.text


def test_소문자_bearer도_받는다(monkeypatch, made):
    monkeypatch.setenv(SERVICE_TOKEN_ENV, SERVICE_TOKEN)
    response = http.post("/brief", json=REQUEST_DATA, headers={"Authorization": f"bearer {SERVICE_TOKEN}"})
    assert response.status_code == 200
    assert made == ["structured"]


def test_맞는_토큰이면_생성한다(monkeypatch, made):
    monkeypatch.setenv(SERVICE_TOKEN_ENV, SERVICE_TOKEN)
    assert http.post("/brief", json=REQUEST_DATA, headers=AUTH).status_code == 200
    assert http.post("/generate", json=REQUEST_DATA, headers=AUTH).status_code == 200
    assert made == ["structured", "ad"]


def test_토큰은_응답과_로그에_남지_않는다(monkeypatch, made, caplog):
    monkeypatch.setenv(SERVICE_TOKEN_ENV, SERVICE_TOKEN)
    caplog.set_level(logging.DEBUG)
    wrong = "Bearer wrong-token-SHOULD-NOT-APPEAR-0123456789"
    response = http.post("/post", json=REQUEST_DATA, headers={"Authorization": wrong})
    assert response.status_code == 401
    for text in (response.text, caplog.text):
        assert SERVICE_TOKEN not in text
        assert "SHOULD-NOT-APPEAR" not in text


def test_health는_토큰_없이_열려_있다(monkeypatch):
    monkeypatch.delenv(SERVICE_TOKEN_ENV, raising=False)
    assert http.get("/health").json() == {"status": "ok", "contracts_version": "0.1.0"}


# ---------------------------------------------------------------------------
# 경로 경계 (#95 리뷰): 라우터가 생성 경로로 실행하는 요청은 주소 모양과 상관없이 토큰을 확인한다
# ---------------------------------------------------------------------------

behind_proxy = TestClient(app, root_path="/llm")  # 앞 경로(root_path)를 붙여 배포한 경우


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("prefix", ["/llm", ""])
def test_앞_경로가_붙은_배포에서도_토큰_없으면_401(monkeypatch, made, path, prefix):
    # 고치기 전에는 /llm/brief가 토큰 검사를 건너뛰고 200으로 모델을 불렀다
    monkeypatch.setenv(SERVICE_TOKEN_ENV, SERVICE_TOKEN)
    response = behind_proxy.post(prefix + path, json=REQUEST_DATA)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"
    assert made == []


def test_앞_경로가_붙은_배포에서_맞는_토큰이면_생성한다(monkeypatch, made):
    monkeypatch.setenv(SERVICE_TOKEN_ENV, SERVICE_TOKEN)
    assert behind_proxy.post("/llm/brief", json=REQUEST_DATA, headers=AUTH).status_code == 200
    assert behind_proxy.post("/llm/generate", json=REQUEST_DATA, headers=AUTH).status_code == 200
    assert made == ["structured", "ad"]


@pytest.mark.parametrize("client", [http, behind_proxy], ids=["root", "llm"])
@pytest.mark.parametrize("path", PATHS)
def test_끝에_슬래시가_붙으면_실행하지_않고_돌려보낸다(monkeypatch, made, client, path):
    # 라우터가 307로 /brief에 다시 보내라고만 답한다. 다시 보낸 요청은 위 시험처럼 토큰을 확인한다
    monkeypatch.setenv(SERVICE_TOKEN_ENV, SERVICE_TOKEN)
    prefix = "/llm" if client is behind_proxy else ""
    response = client.post(prefix + path + "/", json=REQUEST_DATA, follow_redirects=False)
    assert response.status_code == 307
    assert made == []
    followed = client.post(prefix + path + "/", json=REQUEST_DATA)
    assert followed.status_code == 401
    assert made == []


@pytest.mark.parametrize("path", PATHS)
def test_다른_메서드도_토큰을_먼저_확인한다(monkeypatch, made, path):
    monkeypatch.setenv(SERVICE_TOKEN_ENV, SERVICE_TOKEN)
    assert http.get(path).status_code == 401
    assert http.get(path, headers=AUTH).status_code == 405
    assert made == []


@pytest.mark.parametrize("order", ["맞는_것_먼저", "틀린_것_먼저"])
@pytest.mark.parametrize("path", PATHS)
def test_Authorization_헤더가_두_개면_401(monkeypatch, made, path, order):
    # 고치기 전에는 첫 번째 헤더만 봐서 순서에 따라 결과가 달랐다
    monkeypatch.setenv(SERVICE_TOKEN_ENV, SERVICE_TOKEN)
    good, bad = ("authorization", f"Bearer {SERVICE_TOKEN}"), ("authorization", "Bearer wrong-token-0123456789abcdef0123")
    headers = [good, bad] if order == "맞는_것_먼저" else [bad, good]
    response = http.post(path, json=REQUEST_DATA, headers=headers)
    assert response.status_code == 401
    assert made == []


def test_토큰이_필요_없는_경로는_그대로(monkeypatch):
    monkeypatch.setenv(SERVICE_TOKEN_ENV, SERVICE_TOKEN)
    assert http.get("/health").status_code == 200
    assert behind_proxy.get("/llm/health").status_code == 200
    assert http.post("/없는-경로", json={}).status_code == 404
