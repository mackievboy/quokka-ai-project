"""PR 2 점검: 인스타 게시 HTTP API (/instagram/*).

진짜 InstagramClient에 가짜 Meta(httpx2.MockTransport)와 가짜 감시 타이머를 끼운다. 실제 Meta는 부르지 않는다.
"""

import logging

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.publishing import api
from app.publishing.api import SERVICE_TOKEN_ENV, get_instagram_client_factory
from tests.test_instagram import TOKEN, FakeMeta, FakeTimer, limit_reply, meta_error

SERVICE_TOKEN = "service-token-for-tests-0123456789abcdef"
AUTH = {"Authorization": f"Bearer {SERVICE_TOKEN}"}

http = TestClient(app)


class _ClosingFakeMeta(FakeMeta):
    """만든 클라이언트를 기억해 닫혔는지 확인할 수 있는 가짜 Meta."""

    def __init__(self, *replies: object) -> None:
        super().__init__(*replies)
        self.made = []
        self.closed = 0

    def client(self, **kwargs: object):  # type: ignore[override]
        made = super().client(timer=FakeTimer, **kwargs)
        original_close = made.close

        def close() -> None:
            self.closed += 1
            original_close()

        made.close = close  # type: ignore[method-assign]
        self.made.append(made)
        return made


@pytest.fixture(autouse=True)
def _isolate(monkeypatch: pytest.MonkeyPatch):
    """테스트마다 서비스 토큰을 넣고, 진짜 Meta 클라이언트는 만들 수 없게 막는다."""
    monkeypatch.setenv(SERVICE_TOKEN_ENV, SERVICE_TOKEN)

    def blocked():
        raise AssertionError("진짜 Meta 클라이언트를 만들려고 했습니다")

    monkeypatch.setattr(api, "_new_client", blocked)
    FakeTimer.made.clear()
    yield
    app.dependency_overrides.clear()


def use(meta: _ClosingFakeMeta) -> _ClosingFakeMeta:
    app.dependency_overrides[get_instagram_client_factory] = lambda: meta.client
    return meta


# ---- 서비스 토큰 ----


@pytest.mark.parametrize("configured", [None, "", "   ", "a" * 31])
def test_서비스_토큰이_없거나_짧으면_instagram_경로를_막는다(monkeypatch: pytest.MonkeyPatch, configured) -> None:
    if configured is None:
        monkeypatch.delenv(SERVICE_TOKEN_ENV)
    else:
        monkeypatch.setenv(SERVICE_TOKEN_ENV, configured)
    meta = use(_ClosingFakeMeta(limit_reply()))
    response = http.get("/instagram/limit", headers={"Authorization": f"Bearer {configured or ''}"})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SERVICE_UNAVAILABLE"
    assert meta.made == []  # Meta 클라이언트를 만들지 않았다


def test_서비스_토큰은_32자면_통과한다(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SERVICE_TOKEN_ENV, "b" * 32)
    use(_ClosingFakeMeta(limit_reply()))
    response = http.get("/instagram/limit", headers={"Authorization": "Bearer " + "b" * 32})
    assert response.status_code == 200


@pytest.mark.parametrize(
    "header",
    [
        None,
        "",
        "Bearer",
        "Bearer ",
        f"Basic {SERVICE_TOKEN}",
        f"Bearer {SERVICE_TOKEN}x",
        f"Bearer {SERVICE_TOKEN[:-1]}",
        SERVICE_TOKEN,
    ],
)
def test_서비스_토큰이_없거나_틀리면_401이고_Meta를_부르지_않는다(header: str | None) -> None:
    meta = use(_ClosingFakeMeta(limit_reply()))
    headers = {} if header is None else {"Authorization": header}
    response = http.get("/instagram/limit", headers=headers)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json() == {
        "error": {"code": "UNAUTHORIZED", "message": "서비스 인증이 필요합니다", "fields": []}
    }
    assert meta.made == []


def test_Bearer는_대소문자를_가리지_않는다() -> None:
    use(_ClosingFakeMeta(limit_reply()))
    response = http.get("/instagram/limit", headers={"Authorization": f"bearer {SERVICE_TOKEN}"})
    assert response.status_code == 200


def test_서비스_토큰은_generate와_health에는_걸지_않는다(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(SERVICE_TOKEN_ENV)
    assert http.get("/health").status_code == 200


def test_없는_instagram_경로는_404다() -> None:
    assert http.get("/instagram/nothing", headers=AUTH).status_code == 404


# ---- GET /instagram/limit ----


def test_한도_조회_성공() -> None:
    meta = use(_ClosingFakeMeta(limit_reply(used=48, total=50)))
    response = http.get("/instagram/limit", headers=AUTH)
    assert response.status_code == 200
    assert response.json() == {"used": 48, "total": 50, "window_seconds": 86400, "remaining": 2}
    assert len(meta.requests) == 1
    assert meta.closed == 1  # 호출마다 새 클라이언트를 만들고 닫는다


def test_한도_조회는_호출마다_새_클라이언트를_쓴다() -> None:
    meta = use(_ClosingFakeMeta(limit_reply(), limit_reply()))
    http.get("/instagram/limit", headers=AUTH)
    http.get("/instagram/limit", headers=AUTH)
    assert len(meta.made) == 2
    assert meta.made[0] is not meta.made[1]
    assert meta.closed == 2


@pytest.mark.parametrize(
    ("reply", "code", "meta_info"),
    [
        (meta_error(400, 190, 463), "META_REJECTED", {"http_status": 400, "code": 190, "subcode": 463}),
        (meta_error(403, 10, 0), "META_REJECTED", {"http_status": 403, "code": 10, "subcode": 0}),
        (meta_error(400, 4, 0, transient=True), "META_UNAVAILABLE", {"http_status": 400, "code": 4, "subcode": 0}),
        (meta_error(500, 1, 99), "META_UNAVAILABLE", {"http_status": 500, "code": 1, "subcode": 99}),
        ((200, {"data": []}), "META_UNAVAILABLE", {"http_status": 200}),
        (httpx2.Response(502, text="<html>bad gateway</html>"), "META_UNAVAILABLE", {"http_status": 502}),
    ],
)
def test_한도_조회_Meta_오류(reply: object, code: str, meta_info: dict) -> None:
    meta = use(_ClosingFakeMeta(reply))
    response = http.get("/instagram/limit", headers=AUTH)
    assert response.status_code == 424
    assert response.json()["error"] == {
        "code": code,
        "message": api._ERRORS[code][1],
        "fields": [],
        "meta": meta_info,
    }
    assert meta.closed == 1


def test_한도_조회_연결_실패는_META_UNAVAILABLE이고_meta_칸이_없다() -> None:
    use(_ClosingFakeMeta(httpx2.ConnectError("refused")))
    response = http.get("/instagram/limit", headers=AUTH)
    assert response.status_code == 424
    assert response.json()["error"] == {
        "code": "META_UNAVAILABLE",
        "message": api._ERRORS["META_UNAVAILABLE"][1],
        "fields": [],
    }


def test_한도_조회_도중_150초가_되면_META_UNAVAILABLE() -> None:
    def timer_rings() -> Exception:
        FakeTimer.made[0].fire()
        return httpx2.ReadError("connection closed")

    use(_ClosingFakeMeta(timer_rings))
    response = http.get("/instagram/limit", headers=AUTH)
    assert response.status_code == 424
    assert response.json()["error"]["code"] == "META_UNAVAILABLE"


def test_Meta_설정이_없으면_SERVICE_UNAVAILABLE(monkeypatch: pytest.MonkeyPatch) -> None:
    # 진짜 클라이언트 만들기로 되돌린다. conftest가 IG_* 환경변수를 지웠으므로 설정 오류가 난다.
    monkeypatch.setattr(api, "_new_client", lambda: api.InstagramClient(api.InstagramConfig.from_env()))
    response = http.get("/instagram/limit", headers=AUTH)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SERVICE_UNAVAILABLE"


def test_닫기_실패는_한도_결과를_덮지_않는다() -> None:
    meta = use(_ClosingFakeMeta(limit_reply(used=1)))
    original = meta.client

    def client_with_broken_close(**kwargs: object):
        made = original(**kwargs)

        def broken() -> None:
            raise api.InstagramCloseError()

        made.close = broken  # type: ignore[method-assign]
        return made

    app.dependency_overrides[get_instagram_client_factory] = lambda: client_with_broken_close
    response = http.get("/instagram/limit", headers=AUTH)
    assert response.status_code == 200
    assert response.json()["used"] == 1


def test_예상_밖_오류는_500_INTERNAL_ERROR이고_원문을_남기지_않는다(caplog: pytest.LogCaptureFixture) -> None:
    def broken_factory():
        raise RuntimeError("secret-detail-SHOULD-NOT-APPEAR")

    app.dependency_overrides[get_instagram_client_factory] = lambda: broken_factory
    with caplog.at_level(logging.INFO):
        response = http.get("/instagram/limit", headers=AUTH)
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"
    assert "SHOULD-NOT-APPEAR" not in response.text
    assert "SHOULD-NOT-APPEAR" not in caplog.text
    assert "RuntimeError" in caplog.text


def test_응답과_로그에_토큰과_Meta_원문이_없다(caplog: pytest.LogCaptureFixture) -> None:
    use(_ClosingFakeMeta(meta_error(400, 190, 463)))
    with caplog.at_level(logging.DEBUG):
        response = http.get("/instagram/limit", headers=AUTH)
    for secret in (SERVICE_TOKEN, TOKEN, "원문 오류 메시지", "TRACE1"):
        assert secret not in response.text
        assert secret not in caplog.text


# ---- 오류 code 표 ----


def test_오류_code의_HTTP_상태_번호() -> None:
    statuses = {code: status for code, (status, _) in api._ERRORS.items()}
    assert statuses == {
        "INVALID_REQUEST": 400,
        "UNAUTHORIZED": 401,
        "DEADLINE_TOO_CLOSE": 409,
        "IMAGE_URL_EXPIRING": 409,
        "ACCOUNT_MISMATCH": 409,
        "CONTAINER_EXPIRED": 409,
        "CONTAINER_NOT_READY": 409,
        "PUBLISH_IN_PROGRESS": 409,
        "CAPTION_INVALID": 422,
        "IMAGES_REJECTED": 422,
        "IMAGE_FETCH_FAILED": 422,
        "IMAGE_CONTAINER_FAILED": 422,
        "META_REJECTED": 424,
        "META_UNAVAILABLE": 424,
        "PUBLISH_REJECTED": 424,
        "PUBLISH_LIMIT_REACHED": 424,
        "SERVICE_UNAVAILABLE": 503,
        "INTERNAL_ERROR": 500,
    }


def test_정해지지_않은_code로는_오류를_만들_수_없다() -> None:
    with pytest.raises(ValueError):
        api.InstagramFailure("SOMETHING_NEW")
