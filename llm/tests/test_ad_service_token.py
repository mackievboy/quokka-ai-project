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
    if configured is not None:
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
    assert http.get("/health").json() == {"status": "ok"}
