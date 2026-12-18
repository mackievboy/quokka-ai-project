"""PR 2 점검: 인스타 게시 HTTP API (/instagram/*).

진짜 InstagramClient에 가짜 Meta(httpx2.MockTransport)와 가짜 감시 타이머를 끼운다. 실제 Meta는 부르지 않는다.
"""

import base64
import copy
from hashlib import sha256
from io import BytesIO
import logging
from datetime import datetime, timedelta, timezone

import httpx2
from PIL import Image
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.publishing import api
from app.publishing import instagram as api_instagram
from app.publishing.api import SERVICE_TOKEN_ENV, get_instagram_client_factory
from app.publishing.checks import check_image
from tests.test_instagram import (
    TOKEN,
    USER,
    FakeMeta,
    FakeTimer,
    _BrokenStream,
    limit_reply,
    meta_error,
    ok_id,
    status,
)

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
        "SOURCE_HASH_MISMATCH": 422,
        "SOURCE_PNG_INVALID": 422,
        "SOURCE_TOO_LARGE": 422,
        "SOURCE_ALPHA_UNSUPPORTED": 422,
        "PUBLISH_IMAGE_UNSUPPORTED": 422,
        "JPEG_NOT_ELIGIBLE": 422,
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


# ---- POST /instagram/prepare ----

START = datetime(2026, 12, 16, 8, 0, tzinfo=timezone.utc)  # 가짜 실제 시각의 시작 (가짜 시계 0초)
CALL_ID = "0b6f3c2e-1d4a-4c5b-9e8f-7a6b5c4d3e2f"
IMAGE_URLS = [f"https://img.example.com/secret-signed-{i}.jpg?X-Sig=SIGNATURE{i}" for i in range(3)]


def store(i: int) -> dict:
    return {
        "name": f"가게{i}",
        "place": f"장소{i}",
        "start_at": "2026-12-16T17:00:00+09:00",
        "end_at": "2026-12-16T22:00:00+09:00",
        "post": f"가게{i} 게시글 본문",
        "short_post": f"가게{i} 짧은 글",
        "hashtags": [f"#가게{i}", "#푸드트럭"],
    }


def prepare_body(n: int = 1, **changes: object) -> dict:
    body = {
        "request_id": "prep-0001",
        "prepare_call_id": CALL_ID,
        "deadline_at": (START + timedelta(seconds=960)).isoformat(),
        "images": IMAGE_URLS[:n],
        "url_expires_at": (START + timedelta(minutes=30)).isoformat(),
        "region": "마포구",
        "stores": [store(i) for i in range(n)],
    }
    body.update(changes)
    return body


def use_preparer(meta: _ClosingFakeMeta) -> _ClosingFakeMeta:
    """가짜 시계(meta.now 초)에 맞춰 흐르는 가짜 실제 시각을 끼운다."""
    app.dependency_overrides[get_instagram_client_factory] = lambda: lambda: meta.client(
        now=lambda: START + timedelta(seconds=meta.now)
    )
    return meta


def post_prepare(body: dict, headers: dict | None = None):
    return http.post("/instagram/prepare", json=body, headers=AUTH if headers is None else headers)


def publish_requests(meta: FakeMeta) -> list:
    return [r for r in meta.requests if r.url.path.endswith("/media_publish")]


def ids_of(body: dict) -> tuple:
    return body["request_id"], body["prepare_call_id"]


def test_caption_preview_matches_single_image_prepare_without_contacting_meta(monkeypatch):
    for key in ("IG_USER_ID", "IG_API_HOST", "IG_ACCESS_TOKEN"):
        monkeypatch.delenv(key, raising=False)

    def blocked_factory():
        pytest.fail("Caption preview must not resolve the Meta client dependency")

    app.dependency_overrides[get_instagram_client_factory] = blocked_factory
    item = {**store(0), "name": "쿼카 닭강정", "post": "바삭한 닭강정"}
    preview = http.post("/instagram/preview", json={"store": item}, headers=AUTH)
    assert preview.status_code == 200
    assert preview.headers["cache-control"] == "no-store"
    caption = preview.json()["caption"]
    assert set(preview.json()) == {"caption"}
    assert "바삭한 닭강정" in caption and "쿼카 닭강정" in caption

    meta = use_preparer(_ClosingFakeMeta(ok_id("400"), status("FINISHED")))
    prepared = post_prepare(prepare_body(1, stores=[item]))
    assert prepared.status_code == 200
    assert prepared.json()["caption"] == caption
    assert publish_requests(meta) == []


def test_caption_preview_checks_service_auth_before_reading_body():
    response = http.post("/instagram/preview", content=b"{not json",
                         headers={"Content-Type": "application/json"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


def test_carousel_preview_matches_prepare_without_meta_dependency():
    app.dependency_overrides[get_instagram_client_factory] = lambda: pytest.fail("preview resolved Meta")
    items = [store(i) for i in range(3)]
    preview = http.post("/instagram/preview", json={"region": "마포구", "stores": items}, headers=AUTH)
    assert preview.status_code == 200
    assert preview.headers["cache-control"] == "no-store"
    assert set(preview.json()) == {"caption"}
    meta = use_preparer(_ClosingFakeMeta(
        ok_id("201"), ok_id("202"), ok_id("203"),
        status("FINISHED"), status("FINISHED"), status("FINISHED"),
        ok_id("400"), status("FINISHED")
    ))
    prepared = post_prepare(prepare_body(3, stores=items))
    assert prepared.status_code == 200
    assert preview.json()["caption"] == prepared.json()["caption"]
    assert publish_requests(meta) == []


@pytest.mark.parametrize("body, code, fields", [
    ({"stores": [store(0)] , "region": "마포구"}, "INVALID_REQUEST", ["stores"]),
    ({"stores": [store(i) for i in range(11)], "region": "마포구"}, "INVALID_REQUEST", ["stores"]),
    ({"stores": [store(0), store(1)]}, "INVALID_REQUEST", []),
    ({"stores": [{**store(0), "short_post": None}, store(1)], "region": "마포구"}, "INVALID_REQUEST", ["stores[0].short_post"]),
    ({"stores": [store(0), store(1)], "region": "!!!"}, "INVALID_REQUEST", ["region"]),
    ({"store": store(0), "stores": [store(0), store(1)], "region": "마포구"}, "INVALID_REQUEST", []),
])
def test_carousel_preview_rejects_invalid_shape(body, code, fields):
    response = http.post("/instagram/preview", json=body, headers=AUTH)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == code
    assert response.json()["error"]["fields"] == fields


@pytest.mark.parametrize("item_changes, extra, status_code, error_code, fields", [
    ({"end_at": "2026-12-16T16:00:00+09:00"}, {}, 400, "INVALID_REQUEST", ["store.end_at"]),
    ({"post": "닭" * 2201}, {}, 422, "CAPTION_INVALID", []),
    ({}, {"images": ["https://example.invalid/private.jpg"]}, 400, "INVALID_REQUEST", ["images"]),
])
def test_caption_preview_rejects_invalid_input_without_meta(item_changes, extra, status_code, error_code, fields):
    response = http.post("/instagram/preview", json={"store": {**store(0), **item_changes}, **extra}, headers=AUTH)
    assert response.status_code == status_code
    assert response.json()["error"]["code"] == error_code
    assert response.json()["error"]["fields"] == fields
    assert "example.invalid" not in response.text


def _make_image_bytes(size: tuple[int, int] = (108, 135), *, mode: str = "RGB", color: object = "orange", image_format: str = "PNG") -> bytes:
    with Image.new(mode, size, color) as image:
        output = BytesIO()
        image.save(output, image_format)
        return output.getvalue()


def test_convert_jpeg_converts_webp_derived_png_and_preserves_dimensions(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("IG_USER_ID", "IG_API_HOST", "IG_ACCESS_TOKEN"):
        monkeypatch.delenv(key, raising=False)

    def blocked_factory():
        pytest.fail("JPEG conversion must not resolve the Meta client dependency")

    app.dependency_overrides[get_instagram_client_factory] = blocked_factory
    webp_bytes = _make_image_bytes((108, 135), image_format="WEBP")
    with Image.open(BytesIO(webp_bytes), formats=("WEBP",)) as webp_image:
        png_buffer = BytesIO()
        webp_image.convert("RGB").save(png_buffer, "PNG")
    png_bytes = png_buffer.getvalue()
    png_sha256 = sha256(png_bytes).hexdigest()

    response = http.post(
        "/instagram/convert-jpeg",
        json={
            "png_base64": base64.b64encode(png_bytes).decode("ascii"),
            "expected_png_sha256": png_sha256,
        },
        headers=AUTH,
    )
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert set(body) == {"jpeg_base64", "jpeg_sha256", "width", "height", "byte_length", "source_png_sha256"}
    jpeg_bytes = base64.b64decode(body["jpeg_base64"], validate=True)
    assert body["source_png_sha256"] == png_sha256
    assert body["jpeg_sha256"] == sha256(jpeg_bytes).hexdigest()
    assert body["byte_length"] == len(jpeg_bytes)
    assert (body["width"], body["height"]) == (108, 135)
    assert check_image(jpeg_bytes) == []
    with Image.open(BytesIO(jpeg_bytes), formats=("JPEG",)) as jpeg_image:
        assert (jpeg_image.format, jpeg_image.size) == ("JPEG", (108, 135))


def test_convert_jpeg_checks_service_auth_before_reading_body(monkeypatch: pytest.MonkeyPatch) -> None:
    response = http.post("/instagram/convert-jpeg", content=b"{not json", headers={"Content-Type": "application/json"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"

    monkeypatch.delenv(SERVICE_TOKEN_ENV)
    unavailable = http.post("/instagram/convert-jpeg", content=b"{not json", headers=AUTH)
    assert unavailable.status_code == 503
    assert unavailable.json()["error"]["code"] == "SERVICE_UNAVAILABLE"


def test_convert_jpeg_rejects_hash_mismatch_with_422() -> None:
    png_bytes = _make_image_bytes((80, 100))
    wrong_sha = "0" * 64
    assert sha256(png_bytes).hexdigest() != wrong_sha
    response = http.post(
        "/instagram/convert-jpeg",
        json={
            "png_base64": base64.b64encode(png_bytes).decode("ascii"),
            "expected_png_sha256": wrong_sha,
        },
        headers=AUTH,
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "SOURCE_HASH_MISMATCH"
    assert response.json()["error"]["fields"] == []


@pytest.mark.parametrize(
    "damage",
    [
        pytest.param(lambda png: png[:-12], id="missing-iend"),
        pytest.param(lambda png: png[:-1] + bytes([png[-1] ^ 1]), id="bad-iend-crc"),
        pytest.param(lambda png: png[:-13] + bytes([png[-13] ^ 1]) + png[-12:], id="bad-idat-crc"),
        pytest.param(lambda png: png + b"extra", id="data-after-iend"),
    ],
)
def test_convert_jpeg_rejects_damaged_png_with_422(damage) -> None:
    png_bytes = damage(_make_image_bytes((80, 100)))
    response = http.post(
        "/instagram/convert-jpeg",
        json={
            "png_base64": base64.b64encode(png_bytes).decode("ascii"),
            "expected_png_sha256": sha256(png_bytes).hexdigest(),
        },
        headers=AUTH,
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "SOURCE_PNG_INVALID"


def test_convert_jpeg_rejects_webp_and_transparent_png_with_422() -> None:
    webp_bytes = _make_image_bytes((80, 100), image_format="WEBP")
    webp_response = http.post(
        "/instagram/convert-jpeg",
        json={
            "png_base64": base64.b64encode(webp_bytes).decode("ascii"),
            "expected_png_sha256": sha256(webp_bytes).hexdigest(),
        },
        headers=AUTH,
    )
    assert webp_response.status_code == 422
    assert webp_response.json()["error"]["code"] == "SOURCE_PNG_INVALID"

    rgba_bytes = _make_image_bytes((80, 100), mode="RGBA", color=(0, 0, 0, 128), image_format="PNG")
    rgba_response = http.post(
        "/instagram/convert-jpeg",
        json={
            "png_base64": base64.b64encode(rgba_bytes).decode("ascii"),
            "expected_png_sha256": sha256(rgba_bytes).hexdigest(),
        },
        headers=AUTH,
    )
    assert rgba_response.status_code == 422
    assert rgba_response.json()["error"]["code"] == "SOURCE_ALPHA_UNSUPPORTED"


@pytest.mark.parametrize(
    ("body", "fields"),
    [
        ({"png_base64": "not-base64!", "expected_png_sha256": "a" * 64}, ["png_base64"]),
        ({"png_base64": "AAAA\n", "expected_png_sha256": "a" * 64}, ["png_base64"]),
        ({"png_base64": "AAAA", "expected_png_sha256": "A" * 64}, ["expected_png_sha256"]),
        ({"png_base64": "AAAA", "expected_png_sha256": "a" * 64, "extra_secret": "x"}, []),
    ],
)
def test_convert_jpeg_rejects_malformed_request_with_400(body: dict, fields: list[str]) -> None:
    response = http.post("/instagram/convert-jpeg", json=body, headers=AUTH)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_REQUEST"
    assert response.json()["error"]["fields"] == fields
    assert "extra_secret" not in response.text


@pytest.mark.parametrize(
    ("source_size", "expected_size"),
    [
        ((80, 100), (80, 100)),
        ((100, 100), (100, 100)),
        ((191, 100), (191, 100)),
        ((79, 100), None),
        ((192, 100), None),
    ],
)
def test_convert_jpeg_ratio_boundaries(source_size: tuple[int, int], expected_size: tuple[int, int] | None) -> None:
    png_bytes = _make_image_bytes(source_size)
    response = http.post(
        "/instagram/convert-jpeg",
        json={
            "png_base64": base64.b64encode(png_bytes).decode("ascii"),
            "expected_png_sha256": sha256(png_bytes).hexdigest(),
        },
        headers=AUTH,
    )
    if expected_size is None:
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "PUBLISH_IMAGE_UNSUPPORTED"
        return
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["width"], body["height"]) == expected_size
    jpeg_bytes = base64.b64decode(body["jpeg_base64"], validate=True)
    assert check_image(jpeg_bytes) == []


def test_사진_1장_준비_성공() -> None:
    meta = use_preparer(_ClosingFakeMeta(ok_id("400"), status("FINISHED")))
    meta.tick = 1
    response = post_prepare(prepare_body(1))
    assert response.status_code == 200
    body = response.json()
    assert body["result"] == "prepared"
    assert ids_of(body) == ("prep-0001", CALL_ID)
    assert body["account_id"] == USER
    assert body["container_id"] == "400"
    assert body["included_indexes"] == [0]
    assert body["excluded_images"] == []
    assert body["single_image_fallback"] is False
    assert body["caption"].startswith("가게0 게시글 본문\n\n🚚 가게0\n📍 장소0\n⏰ ")
    assert body["caption"].endswith("#가게0 #푸드트럭")
    prepared_at = datetime.fromisoformat(body["prepared_at"])
    assert datetime.fromisoformat(body["expires_at"]) == prepared_at + timedelta(hours=24)
    assert datetime.fromisoformat(body["execution_finished_at"]) >= prepared_at
    assert publish_requests(meta) == []  # 준비는 게시 요청을 보내지 않는다
    assert meta.closed == 1
    assert "secret-signed" not in response.text  # 사진 주소는 응답에 넣지 않는다


def test_캐러셀_준비에서_사진_내용_code로_거절된_사진만_뺀다() -> None:
    meta = use_preparer(
        _ClosingFakeMeta(
            ok_id("10"),
            meta_error(400, 36003, 2207009),
            ok_id("12"),
            status("FINISHED"),
            status("FINISHED"),
            ok_id("500"),
            status("FINISHED"),
        )
    )
    response = post_prepare(prepare_body(3))
    assert response.status_code == 200
    body = response.json()
    assert body["container_id"] == "500"
    assert body["included_indexes"] == [0, 2]
    assert body["excluded_images"] == [
        {"index": 1, "reason": "image_rejected", "http_status": 400, "meta_code": 36003, "meta_subcode": 2207009}
    ]
    assert body["single_image_fallback"] is False
    assert "가게0 짧은 글" in body["caption"] and "가게2 짧은 글" in body["caption"]
    assert "가게1" not in body["caption"]  # 빠진 사진의 가게 글은 남지 않는다
    assert body["caption"].endswith("#마포구 #마포구푸드트럭 #푸드트럭 #마포구맛집")
    assert publish_requests(meta) == []


def test_캐러셀에서_1장만_남으면_가게_1곳_글로_바꾼다() -> None:
    meta = use_preparer(
        _ClosingFakeMeta(
            meta_error(400, 36001, 2207005),
            ok_id("11"),
            status("FINISHED"),
            ok_id("600"),
            status("FINISHED"),
        )
    )
    body = post_prepare(prepare_body(2)).json()
    assert body["container_id"] == "600"
    assert body["included_indexes"] == [1]
    assert body["single_image_fallback"] is True
    assert body["caption"].startswith("가게1 게시글 본문")
    assert body["caption"].endswith("#가게1 #푸드트럭")


def assert_prepare_error(response, status_code: int, code: str) -> dict:
    assert response.status_code == status_code, response.text
    body = response.json()
    assert body["error"]["code"] == code
    assert body["error"]["message"] == api._ERRORS[code][1]
    assert ids_of(body) == ("prep-0001", CALL_ID)
    datetime.fromisoformat(body["execution_finished_at"])
    assert "media_publish_sent" not in body
    assert "secret-signed" not in response.text and "SIGNATURE" not in response.text
    return body


def test_마감이_가까우면_Meta를_부르지_않고_DEADLINE_TOO_CLOSE() -> None:
    meta = use_preparer(_ClosingFakeMeta())
    response = post_prepare(prepare_body(1, deadline_at=(START + timedelta(seconds=60)).isoformat()))
    assert_prepare_error(response, 409, "DEADLINE_TOO_CLOSE")
    assert meta.requests == []


def test_사진_주소가_20분_미만이면_IMAGE_URL_EXPIRING() -> None:
    meta = use_preparer(_ClosingFakeMeta())
    response = post_prepare(prepare_body(1, url_expires_at=(START + timedelta(minutes=19)).isoformat()))
    assert_prepare_error(response, 409, "IMAGE_URL_EXPIRING")
    assert meta.requests == []


def test_사진을_못_가져오면_IMAGE_FETCH_FAILED와_위치_meta() -> None:
    use_preparer(_ClosingFakeMeta(ok_id("10"), meta_error(400, 9004, 2207052)))
    body = assert_prepare_error(post_prepare(prepare_body(2)), 422, "IMAGE_FETCH_FAILED")
    assert body["error"]["indexes"] == [1]
    assert body["error"]["meta"] == {"http_status": 400, "code": 9004, "subcode": 2207052}


def test_사진_컨테이너가_ERROR면_IMAGE_CONTAINER_FAILED() -> None:
    use_preparer(_ClosingFakeMeta(ok_id("400"), status("ERROR")))
    body = assert_prepare_error(post_prepare(prepare_body(1)), 422, "IMAGE_CONTAINER_FAILED")
    assert body["error"]["indexes"] == [0]
    assert "meta" not in body["error"]


def test_모든_사진이_빠지면_IMAGES_REJECTED와_뺀_사진() -> None:
    use_preparer(_ClosingFakeMeta(meta_error(400, 36000, 2207004), meta_error(400, 100, 2207023)))
    body = assert_prepare_error(post_prepare(prepare_body(2)), 422, "IMAGES_REJECTED")
    assert [item["index"] for item in body["error"]["excluded_images"]] == [0, 1]
    assert body["error"]["excluded_images"][1]["meta_code"] == 100


def test_끝_시각에_감시_타이머가_끊으면_CONTAINER_NOT_READY() -> None:
    def timer_rings() -> Exception:
        FakeTimer.made[0].fire()
        return httpx2.ReadError("connection closed")

    meta = use_preparer(_ClosingFakeMeta(timer_rings))
    assert_prepare_error(post_prepare(prepare_body(1)), 409, "CONTAINER_NOT_READY")
    assert len(meta.requests) == 1


def test_글이_처음부터_한도를_넘으면_Meta를_부르지_않고_CAPTION_INVALID() -> None:
    meta = use_preparer(_ClosingFakeMeta())
    stores = [dict(store(0), post="가" * 2300)]
    body = assert_prepare_error(post_prepare(prepare_body(1, stores=stores)), 422, "CAPTION_INVALID")
    assert "가가가" not in str(body)
    assert meta.requests == []


def test_Meta가_글_길이로_거절하면_CAPTION_INVALID() -> None:
    use_preparer(
        _ClosingFakeMeta(
            ok_id("10"), ok_id("11"), status("FINISHED"), status("FINISHED"), meta_error(400, 36004, 2207010)
        )
    )
    body = assert_prepare_error(post_prepare(prepare_body(2)), 422, "CAPTION_INVALID")
    assert body["error"]["meta"] == {"http_status": 400, "code": 36004, "subcode": 2207010}


def test_토큰_권한_오류는_META_REJECTED() -> None:
    use_preparer(_ClosingFakeMeta(meta_error(400, 190, 463)))
    body = assert_prepare_error(post_prepare(prepare_body(1)), 424, "META_REJECTED")
    assert body["error"]["meta"] == {"http_status": 400, "code": 190, "subcode": 463}


def test_연결_실패는_META_UNAVAILABLE() -> None:
    use_preparer(_ClosingFakeMeta(httpx2.ConnectError("refused")))
    assert_prepare_error(post_prepare(prepare_body(1)), 424, "META_UNAVAILABLE")


def test_준비에서_Meta_설정이_없으면_식별자와_함께_SERVICE_UNAVAILABLE(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api, "_new_client", lambda: api.InstagramClient(api.InstagramConfig.from_env()))
    assert_prepare_error(post_prepare(prepare_body(1)), 503, "SERVICE_UNAVAILABLE")


def test_준비_오류_로그에_사진_주소와_글이_없다(caplog: pytest.LogCaptureFixture) -> None:
    use_preparer(_ClosingFakeMeta(meta_error(400, 9004, 2207052)))
    with caplog.at_level(logging.DEBUG):
        post_prepare(prepare_body(1))
    for secret in ("secret-signed", "SIGNATURE", "게시글 본문", TOKEN, SERVICE_TOKEN, "원문 오류 메시지"):
        assert secret not in caplog.text


# 요청 형식 오류: 요청을 해석하지 못했으므로 식별자를 돌려주지 않는다


def _without(key: str) -> dict:
    body = prepare_body(2)
    del body[key]
    return body


def _store_change(index: int, **changes: object) -> dict:
    body = prepare_body(2)
    body["stores"][index].update(changes)
    return body


@pytest.mark.parametrize(
    ("body", "fields"),
    [
        (_without("request_id"), ["request_id"]),
        (_without("prepare_call_id"), ["prepare_call_id"]),
        (_without("deadline_at"), ["deadline_at"]),
        (prepare_body(1, request_id="공백 있는 id"), ["request_id"]),
        (prepare_body(1, prepare_call_id="not-a-uuid"), ["prepare_call_id"]),
        (prepare_body(1, deadline_at="2026-12-16T08:16:00"), ["deadline_at"]),  # 시간대 없음
        (prepare_body(1, images=[]), ["images"]),
        (prepare_body(1, images=IMAGE_URLS[:1] * 11, stores=[store(0)] * 11), ["images", "stores"]),
        (prepare_body(1, extra="x"), []),  # 모르는 키 이름은 돌려주지 않는다(맨 위라 칸을 특정할 수 없음)
        (_store_change(0, hashtags=["꿀떡"]), ["stores[0].hashtags[0]"]),
        (_store_change(0, hashtags=["#a b"]), ["stores[0].hashtags[0]"]),
        (_store_change(1, hashtags=[f"#t{i}" for i in range(6)]), ["stores[1].hashtags"]),
        (_store_change(0, name="   "), ["stores[0].name"]),
        (_store_change(0, start_at="2026-12-16T17:00:00"), ["stores[0].start_at"]),
    ],
)
def test_요청_형식_오류는_400이고_식별자를_돌려주지_않는다(body: dict, fields: list[str]) -> None:
    meta = use_preparer(_ClosingFakeMeta())
    response = post_prepare(body)
    assert response.status_code == 400
    result = response.json()
    assert result["error"]["code"] == "INVALID_REQUEST"
    assert result["error"]["fields"] == fields
    assert result["outcome"] == "PRECHECK_FAILED"
    assert result["meta_attempted"] is False
    assert result["prepare_request_id"]
    assert result["meta_request_id"] is None and result["container_id"] is None
    assert result["error_code"] == "INVALID_REQUEST"
    assert "request_id" not in result and "prepare_call_id" not in result
    assert meta.made == []
    assert "secret-signed" not in response.text


@pytest.mark.parametrize(
    ("body", "fields"),
    [
        (prepare_body(2, stores=[store(0)]), ["stores"]),
        (prepare_body(2, images=["http://img.example.com/a.jpg", IMAGE_URLS[1]]), ["images[0]"]),
        (prepare_body(2, images=[IMAGE_URLS[0], "https://user:pw@img.example.com/b.jpg"]), ["images[1]"]),
        (_store_change(1, end_at="2026-12-16T16:00:00+09:00"), ["stores[1].end_at"]),
        (prepare_body(2, region=None), ["region"]),
        (prepare_body(2, region="!!"), ["region"]),
        (_store_change(0, short_post=None), ["stores[0].short_post"]),
    ],
)
def test_칸끼리_맞지_않으면_400이고_Meta를_부르지_않는다(body: dict, fields: list[str]) -> None:
    meta = use_preparer(_ClosingFakeMeta())
    response = post_prepare(body)
    assert response.status_code == 400
    result = response.json()
    assert result["error"]["fields"] == fields
    assert ids_of(result) == ("prep-0001", CALL_ID)  # 요청은 해석했으므로 식별자를 돌려준다
    assert meta.made == []
    assert "user:pw" not in response.text


def test_사진_1장이면_region과_short_post가_없어도_된다() -> None:
    body = prepare_body(1, region=None)
    body["stores"][0]["short_post"] = None
    use_preparer(_ClosingFakeMeta(ok_id("400"), status("FINISHED")))
    assert post_prepare(body).status_code == 200


def test_해시태그는_0개도_된다() -> None:
    use_preparer(_ClosingFakeMeta(ok_id("400"), status("FINISHED")))
    response = post_prepare(prepare_body(1, stores=[dict(store(0), hashtags=[])]))
    assert response.status_code == 200
    assert "#" not in response.json()["caption"]


def test_인증은_본문을_읽기_전에_한다() -> None:
    response = http.post(
        "/instagram/prepare", content=b"{not json", headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 401
    body = response.json()
    assert body["error"]["code"] == "UNAUTHORIZED"
    assert body["outcome"] == "PRECHECK_FAILED"
    assert body["meta_attempted"] is False
    assert body["prepare_request_id"]
    assert body["meta_request_id"] is None and body["container_id"] is None
    assert body["error_code"] == "UNAUTHORIZED"
    assert "request_id" not in body and "prepare_call_id" not in body


def test_깨진_JSON은_400_INVALID_REQUEST() -> None:
    response = http.post(
        "/instagram/prepare", content=b"{not json", headers={**AUTH, "Content-Type": "application/json"}
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_REQUEST"


# ---- POST /instagram/publish ----

PUBLISH_BODY = {"account_id": USER, "container_id": "300", "plan_hash": "sha256:abc123", "send_id": "send-0001"}
ECHO = PUBLISH_BODY


def post_publish(body: dict | None = None, headers: dict | None = None):
    return http.post("/instagram/publish", json=PUBLISH_BODY if body is None else body, headers=AUTH if headers is None else headers)


def test_FINISHED면_한_번_게시하고_식별자를_돌려준다() -> None:
    meta = use(_ClosingFakeMeta(status("FINISHED"), ok_id("900")))
    response = post_publish()
    assert response.status_code == 200
    assert response.json() == {"result": "published", "media_id": "900", **ECHO}
    assert len(publish_requests(meta)) == 1
    assert meta.closed == 1


def test_이미_PUBLISHED면_보내지_않고_already_published() -> None:
    meta = use(_ClosingFakeMeta(status("PUBLISHED")))
    response = post_publish()
    assert response.status_code == 200
    assert response.json() == {"result": "already_published", **ECHO}  # 게시물 ID는 모른다
    assert publish_requests(meta) == []


@pytest.mark.parametrize(
    "reply",
    [
        httpx2.ReadError("connection closed"),
        (500, {"error": {"code": 1, "error_subcode": 99}}),
        meta_error(400, 1, 2207001),  # 목록에 없는 code
        httpx2.Response(502, text="<html>proxy</html>"),
        (200, {"unexpected": True}),  # 게시물 ID 없음
    ],
)
def test_보낸_뒤_결과를_모르면_200_uncertain(reply: object) -> None:
    meta = use(_ClosingFakeMeta(status("FINISHED"), reply))
    response = post_publish()
    assert response.status_code == 200
    assert response.json() == {"result": "uncertain", **ECHO}
    assert len(publish_requests(meta)) == 1


def test_게시_요청_도중_끝_시각에_끊기면_uncertain() -> None:
    def timer_rings() -> Exception:
        FakeTimer.made[0].fire()
        return httpx2.ReadError("connection closed")

    use(_ClosingFakeMeta(status("FINISHED"), timer_rings))
    assert post_publish().json()["result"] == "uncertain"


@pytest.mark.parametrize("error", [httpx2.StreamClosed, RuntimeError], ids=["StreamClosed", "일반 RuntimeError"])
def test_게시_응답을_읽다가_끝_시각에_RuntimeError가_나도_200_uncertain(error: type[RuntimeError]) -> None:
    """#76 Backend 리뷰: POST를 보낸 뒤 응답을 읽는 중 타이머가 울리고 일반 RuntimeError가 나도 424·false가 아니다."""
    meta = use(_ClosingFakeMeta(status("FINISHED"), httpx2.Response(200, stream=_BrokenStream(True, error))))
    response = post_publish()
    assert response.status_code == 200
    assert response.json() == {"result": "uncertain", **ECHO}
    assert len(publish_requests(meta)) == 1


def test_게시_요청을_받은_쪽에서_타이머가_울리고_RuntimeError가_나도_200_uncertain() -> None:
    def received_then_timer_rings() -> RuntimeError:
        FakeTimer.made[0].fire()
        return RuntimeError("연결이 닫힘")

    meta = use(_ClosingFakeMeta(status("FINISHED"), received_then_timer_rings))
    response = post_publish()
    assert response.status_code == 200
    assert response.json() == {"result": "uncertain", **ECHO}
    assert len(publish_requests(meta)) == 1


def assert_publish_error(response, status_code: int, code: str, *, sent: bool, echo: bool = True) -> dict:
    assert response.status_code == status_code, response.text
    body = response.json()
    assert body["error"]["code"] == code
    assert body["media_publish_sent"] is sent
    if echo:
        assert {k: body[k] for k in ECHO} == ECHO
    else:
        assert not set(ECHO) & set(body)
    return body


@pytest.mark.parametrize(
    ("reply", "code", "meta_info"),
    [
        (meta_error(400, 9, 2207042), "PUBLISH_LIMIT_REACHED", {"http_status": 400, "code": 9, "subcode": 2207042}),
        (meta_error(400, 4, 2207051), "PUBLISH_REJECTED", {"http_status": 400, "code": 4, "subcode": 2207051}),
        (meta_error(400, 9007, 2207027), "PUBLISH_REJECTED", {"http_status": 400, "code": 9007, "subcode": 2207027}),
    ],
)
def test_확인된_게시_거절은_424와_media_publish_sent_true(reply: object, code: str, meta_info: dict) -> None:
    meta = use(_ClosingFakeMeta(status("FINISHED"), reply))
    body = assert_publish_error(post_publish(), 424, code, sent=True)
    assert body["error"]["meta"] == meta_info
    assert len(publish_requests(meta)) == 1


@pytest.mark.parametrize(
    ("reply", "status_code", "code"),
    [
        (status("EXPIRED"), 409, "CONTAINER_EXPIRED"),
        (status("ERROR"), 409, "CONTAINER_EXPIRED"),
        (status("IN_PROGRESS"), 409, "CONTAINER_NOT_READY"),
        (status("SOMETHING_NEW"), 409, "CONTAINER_NOT_READY"),
        (meta_error(400, 190, 463), 424, "META_REJECTED"),
        (meta_error(500, 1, 99), 424, "META_UNAVAILABLE"),
        (httpx2.ConnectError("refused"), 424, "META_UNAVAILABLE"),
    ],
)
def test_보내기_전에_멈추면_media_publish_sent_false(reply: object, status_code: int, code: str) -> None:
    meta = use(_ClosingFakeMeta(reply))
    assert_publish_error(post_publish(), status_code, code, sent=False)
    assert publish_requests(meta) == []


def test_보내기_전_확인의_Meta_오류는_meta_칸을_담는다() -> None:
    use(_ClosingFakeMeta(meta_error(400, 190, 463)))
    body = post_publish().json()
    assert body["error"]["meta"] == {"http_status": 400, "code": 190, "subcode": 463}


def test_계정이_다르면_Meta를_부르지_않고_ACCOUNT_MISMATCH() -> None:
    meta = use(_ClosingFakeMeta())
    body = dict(PUBLISH_BODY, account_id="1")
    response = post_publish(body)
    assert response.status_code == 409
    result = response.json()
    assert result["error"]["code"] == "ACCOUNT_MISMATCH" and result["media_publish_sent"] is False
    assert {k: result[k] for k in ECHO} == body  # 받은 값을 그대로 돌려준다
    assert meta.requests == []


def test_같은_컨테이너_게시가_진행_중이면_PUBLISH_IN_PROGRESS() -> None:
    meta = use(_ClosingFakeMeta())
    lock = api_instagram._container_lock("300")
    lock.acquire()
    try:
        assert_publish_error(post_publish(), 409, "PUBLISH_IN_PROGRESS", sent=False)
    finally:
        lock.release()
    assert meta.requests == []


def test_게시_설정이_없으면_SERVICE_UNAVAILABLE과_false(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api, "_new_client", lambda: api.InstagramClient(api.InstagramConfig.from_env()))
    assert_publish_error(post_publish(), 503, "SERVICE_UNAVAILABLE", sent=False)


@pytest.mark.parametrize(
    "body",
    [
        {k: v for k, v in PUBLISH_BODY.items() if k != "send_id"},
        dict(PUBLISH_BODY, container_id="abc"),
        dict(PUBLISH_BODY, account_id="17840000000000001/media"),
        dict(PUBLISH_BODY, plan_hash=""),
        dict(PUBLISH_BODY, extra=1),
    ],
)
def test_게시_요청_형식_오류는_400과_false이고_식별자를_넣지_않는다(body: dict) -> None:
    meta = use(_ClosingFakeMeta())
    assert_publish_error(post_publish(body), 400, "INVALID_REQUEST", sent=False, echo=False)
    assert meta.made == []


@pytest.mark.parametrize(("token", "status_code", "code"), [("wrong", 401, "UNAUTHORIZED"), (None, 503, "SERVICE_UNAVAILABLE")])
def test_게시_인증_실패도_media_publish_sent_false(
    monkeypatch: pytest.MonkeyPatch, token: str | None, status_code: int, code: str
) -> None:
    if token is None:
        monkeypatch.delenv(SERVICE_TOKEN_ENV)
    meta = use(_ClosingFakeMeta())
    response = post_publish(headers={"Authorization": f"Bearer {token}"})
    assert_publish_error(response, status_code, code, sent=False, echo=False)
    assert meta.made == []


def test_게시_예상_밖_오류는_500이고_media_publish_sent를_넣지_않는다() -> None:
    def broken_factory():
        raise RuntimeError("boom")

    app.dependency_overrides[get_instagram_client_factory] = lambda: broken_factory
    response = post_publish()
    assert response.status_code == 500
    assert "media_publish_sent" not in response.json()  # 판별할 수 없으면 Backend는 결과 불명으로 본다


def test_게시_로그에_토큰과_Meta_원문이_없다(caplog: pytest.LogCaptureFixture) -> None:
    use(_ClosingFakeMeta(status("FINISHED"), meta_error(400, 1, 2207001)))
    with caplog.at_level(logging.DEBUG):
        post_publish()
    for secret in (TOKEN, SERVICE_TOKEN, "원문 오류 메시지", "TRACE1"):
        assert secret not in caplog.text


# ---- POST /instagram/reconcile ----

RECONCILE_BODY = {"account_id": USER, "container_id": "300"}


def post_reconcile(body: dict | None = None):
    return http.post("/instagram/reconcile", json=RECONCILE_BODY if body is None else body, headers=AUTH)


@pytest.mark.parametrize("state", ["PUBLISHED", "FINISHED", "IN_PROGRESS", "ERROR", "EXPIRED"])
def test_대조는_상태만_읽어_그대로_돌려준다(state: str) -> None:
    meta = use(_ClosingFakeMeta(status(state)))
    response = post_reconcile()
    assert response.status_code == 200
    assert response.json() == {**RECONCILE_BODY, "status_code": state}
    assert [r.method for r in meta.requests] == ["GET"]
    assert publish_requests(meta) == []


def test_대조_계정이_다르면_조회하지_않는다() -> None:
    meta = use(_ClosingFakeMeta())
    response = post_reconcile(dict(RECONCILE_BODY, account_id="1"))
    assert response.status_code == 409
    body = response.json()
    assert body["error"]["code"] == "ACCOUNT_MISMATCH"
    assert body["container_id"] == "300"
    assert "media_publish_sent" not in body
    assert meta.requests == []


@pytest.mark.parametrize(
    ("reply", "code"),
    [
        (meta_error(400, 190, 463), "META_REJECTED"),
        (meta_error(400, 4, 0, transient=True), "META_UNAVAILABLE"),
        (httpx2.ConnectError("refused"), "META_UNAVAILABLE"),
        ((200, {"id": "300"}), "META_UNAVAILABLE"),  # status_code 없음
    ],
)
def test_대조_Meta_오류(reply: object, code: str) -> None:
    use(_ClosingFakeMeta(reply))
    response = post_reconcile()
    assert response.status_code == 424
    body = response.json()
    assert body["error"]["code"] == code
    assert {k: body[k] for k in RECONCILE_BODY} == RECONCILE_BODY
    assert "media_publish_sent" not in body


def test_대조_도중_150초가_되면_META_UNAVAILABLE() -> None:
    def timer_rings() -> Exception:
        FakeTimer.made[0].fire()
        return httpx2.ReadError("connection closed")

    use(_ClosingFakeMeta(timer_rings))
    assert post_reconcile().json()["error"]["code"] == "META_UNAVAILABLE"


def test_대조_형식_오류는_400() -> None:
    response = post_reconcile({"account_id": USER, "container_id": "../me"})
    assert response.status_code == 400
    assert response.json()["error"]["fields"] == ["container_id"]
    assert "media_publish_sent" not in response.json()


# ---- #76 Backend 리뷰: 마감 경계, 오류 fields에 요청 키 이름 반사 ----


def test_준비_마감_비교와_끝난_시각이_같은_값이라_deadline_at을_넘지_않는다() -> None:
    """마감 비교 때는 deadline_at 정각, 바로 다음 시계 읽기는 그 뒤인 경우에도 응답 시각은 deadline_at 이하다."""
    meta = _ClosingFakeMeta(ok_id("400"))

    def finished_on_time() -> tuple[int, dict]:
        meta.now = 960
        return status("FINISHED")

    meta.replies.append(finished_on_time)

    def wall() -> datetime:
        value = START + timedelta(seconds=meta.now)
        if meta.now == 960:
            meta.now = 960.000001  # 마감 정각을 읽은 바로 다음 읽기는 1마이크로초 뒤
        return value

    app.dependency_overrides[get_instagram_client_factory] = lambda: lambda: meta.client(now=wall)
    body = prepare_body(1)
    response = post_prepare(body)
    assert response.status_code == 200, response.text
    finished = datetime.fromisoformat(response.json()["execution_finished_at"])
    assert finished <= datetime.fromisoformat(body["deadline_at"])


SECRET_KEY = "https://img.example.com/secret-signed-key.jpg?X-Sig=LEAKED"


@pytest.mark.parametrize(
    ("path", "body", "fields"),
    [
        ("/instagram/prepare", prepare_body(1, **{SECRET_KEY: 1}), []),
        ("/instagram/prepare", prepare_body(1, **{TOKEN: 1}), []),
        ("/instagram/prepare", {**prepare_body(1), "stores": [{**store(0), SECRET_KEY: 1}]}, ["stores[0]"]),
        ("/instagram/publish", {**PUBLISH_BODY, SECRET_KEY: 1}, []),
        ("/instagram/reconcile", {**RECONCILE_BODY, SECRET_KEY: 1}, []),
    ],
    ids=["준비 맨 위 주소 키", "준비 맨 위 토큰 키", "준비 stores 안 주소 키", "게시 맨 위 주소 키", "대조 맨 위 주소 키"],
)
def test_모르는_키_이름은_오류_fields에_넣지_않는다(path: str, body: dict, fields: list[str]) -> None:
    meta = use(_ClosingFakeMeta())
    response = http.post(path, json=body, headers=AUTH)
    assert response.status_code == 400
    assert response.json()["error"]["fields"] == fields
    assert "secret-signed" not in response.text and "LEAKED" not in response.text
    assert TOKEN not in response.text
    assert meta.made == []


def test_fields에는_스키마에_있는_칸_이름만_쓴다() -> None:
    assert api._field_path(("body", "stores", 0, "name")) == "stores[0].name"
    assert api._field_path(("body", "stores", 1, "hashtags", 0)) == "stores[1].hashtags[0]"
    assert api._field_path(("body", "region", "str")) == "region"  # 내부 타입 표시는 쓰지 않는다
    assert api._field_path(("body", "모르는키")) == ""
    assert api._field_path(("body", 0)) == ""


def test_prepare_contract_precheck_and_stable_key():
    meta = use_preparer(_ClosingFakeMeta())
    headers = {**AUTH, "Idempotency-Key": "contract-precheck-key"}
    payload = prepare_body(1, deadline_at=(START + timedelta(seconds=60)).isoformat())
    first = post_prepare(payload, headers).json()
    second = post_prepare(payload, headers).json()
    assert first["prepare_request_id"] == second["prepare_request_id"]
    assert first["outcome"] == "PRECHECK_FAILED"
    assert first["meta_attempted"] is False
    assert first["meta_request_id"] is None and first["container_id"] is None
    assert first["error_code"] == "DEADLINE_TOO_CLOSE"
    assert not meta.requests


def test_prepare_contract_unknown_preserves_final_id():
    created = httpx2.Response(200, json={"id": "400"}, headers={"x-fb-request-id": "created-id"})
    meta = use_preparer(_ClosingFakeMeta(created, httpx2.ReadError("lost")))
    body = assert_prepare_error(post_prepare(prepare_body()), 424, "META_UNAVAILABLE")
    assert body["outcome"] == "META_UNKNOWN"
    assert body["meta_attempted"] is True
    assert body["container_id"] == "400"
    assert body["meta_request_id"] == "created-id"
    assert len(meta.requests) == 2
    assert publish_requests(meta) == []


def test_prepare_contract_explicit_rejection():
    use_preparer(_ClosingFakeMeta(meta_error(400, 190, 463)))
    body = assert_prepare_error(post_prepare(prepare_body()), 424, "META_REJECTED")
    assert body["outcome"] == "META_REJECTED"
    assert body["meta_attempted"] is True
    assert body["container_id"] is None


def test_prepare_contract_success_request_header():
    use_preparer(_ClosingFakeMeta(httpx2.Response(200, json={"id": "400"}, headers={"x-fb-request-id": "actual-id"}), status("FINISHED")))
    response = post_prepare(prepare_body())
    assert response.status_code == 200
    body = response.json()
    assert body["outcome"] == "PREPARED"
    assert body["meta_attempted"] is True
    assert body["meta_request_id"] == "actual-id"
    assert body["container_id"] == "400"


# ---- Stage 2: Backend fail-closed contract regressions ----

@pytest.mark.parametrize("failure", [httpx2.ReadTimeout("timeout"), httpx2.ReadError("lost")])
def test_prepare_unknown_does_not_retry_creation(failure):
    meta = use_preparer(_ClosingFakeMeta(failure))
    body = assert_prepare_error(post_prepare(prepare_body()), 424, "META_UNAVAILABLE")
    assert body["outcome"] == "META_UNKNOWN"
    assert body["container_id"] is None
    assert len(meta.requests) == 1
    assert publish_requests(meta) == []


@pytest.mark.parametrize(
    ("method", "phase", "expected"),
    [
        pytest.param(b"CONNECT", "complete", None, id="proxy-only"),
        pytest.param(b"POST", "failed", None, id="write-failed"),
        pytest.param(b"POST", "complete", True, id="headers-written"),
    ],
)
def test_prepare_tracks_completed_meta_header_write(method, phase, expected):
    from types import SimpleNamespace

    def lose_response():
        trace = meta.requests[0].extensions.get("trace")
        if trace:
            trace("http11.send_request_headers.started", {"request": SimpleNamespace(method=method)})
            trace(f"http11.send_request_headers.{phase}", {})
        return httpx2.ReadError("response lost")

    meta = use_preparer(_ClosingFakeMeta(lose_response))
    body = assert_prepare_error(post_prepare(prepare_body()), 424, "META_UNAVAILABLE")
    assert body["outcome"] == "META_UNKNOWN"
    assert body["meta_attempted"] is expected
    assert body["meta_request_id"] is None
    assert body["container_id"] is None
    assert len(meta.requests) == 1


def test_prepare_partial_carousel_unknown_never_returns_child_as_final():
    meta = use_preparer(_ClosingFakeMeta(ok_id("101"), httpx2.ReadError("lost")))
    body = assert_prepare_error(post_prepare(prepare_body(2)), 424, "META_UNAVAILABLE")
    assert body["outcome"] == "META_UNKNOWN"
    assert body["container_id"] is None
    assert len(meta.requests) == 2
    assert publish_requests(meta) == []


def test_prepare_distinct_keys_do_not_leak_meta_evidence():
    meta = use_preparer(_ClosingFakeMeta(
        httpx2.Response(200, json={"id": "400"}, headers={"x-fb-request-id": "first-only"}),
        status("FINISHED"),
    ))
    first = post_prepare(prepare_body(), {**AUTH, "Idempotency-Key": "first"}).json()
    second = post_prepare(prepare_body(deadline_at=(START + timedelta(seconds=60)).isoformat()),
                          {**AUTH, "Idempotency-Key": "second"}).json()
    assert first["outcome"] == "PREPARED"
    assert second["outcome"] == "PRECHECK_FAILED"
    assert first["prepare_request_id"] != second["prepare_request_id"]
    assert second["meta_attempted"] is False
    assert second["meta_request_id"] is None
    assert second["container_id"] is None
    assert len(meta.requests) == 2


def test_prepare_concurrent_prechecks_keep_request_context_separate():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    meta = use_preparer(_ClosingFakeMeta())
    gate = Barrier(2, timeout=10)
    payload = prepare_body(deadline_at=(START + timedelta(seconds=60)).isoformat())

    def call(key):
        gate.wait()
        response = post_prepare(payload, {**AUTH, "Idempotency-Key": key})
        assert response.status_code == 409
        return response.json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = list(pool.map(call, ("parallel-a", "parallel-b")))
    for result in (first, second):
        assert result["outcome"] == "PRECHECK_FAILED"
        assert result["meta_attempted"] is False
        assert result["container_id"] is None
    assert first["prepare_request_id"] != second["prepare_request_id"]
    assert not meta.requests


def test_prepare_concurrent_meta_calls_keep_response_evidence_separate():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    gate = Barrier(2, timeout=10)

    def create(container_id):
        gate.wait()
        return httpx2.Response(
            200, json={"id": container_id}, headers={"x-fb-request-id": f"meta-{container_id}"}
        )

    metas = iter((
        _ClosingFakeMeta(lambda: create("400"), status("FINISHED")),
        _ClosingFakeMeta(lambda: create("500"), httpx2.ReadError("response lost")),
    ))

    def factory():
        meta = next(metas)
        return meta.client(now=lambda: START + timedelta(seconds=meta.now))

    app.dependency_overrides[get_instagram_client_factory] = lambda: factory

    def call(key):
        return post_prepare(prepare_body(), {**AUTH, "Idempotency-Key": key})

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = sorted(pool.map(call, ("first", "second")), key=lambda r: r.status_code)
    success, failure = responses
    assert (success.status_code, failure.status_code) == (200, 424)
    first, second = success.json(), failure.json()
    assert (first["container_id"], first["meta_request_id"], first["meta_attempted"]) == ("400", "meta-400", True)
    assert (second["container_id"], second["meta_request_id"], second["meta_attempted"]) == ("500", "meta-500", True)
    assert first["prepare_request_id"] != second["prepare_request_id"]

@pytest.mark.parametrize("chunk_type", [b"zTXt", b"iCCP"], ids=["text", "icc"])
def test_convert_jpeg_rejects_expanded_metadata_with_422(chunk_type):
    from struct import pack
    from zlib import compress, crc32
    from PIL import PngImagePlugin

    png = _make_image_bytes((80, 100))
    payload = b"test\x00\x00" + compress(b"x" * (PngImagePlugin.MAX_TEXT_CHUNK + 1))
    chunk = pack(">I", len(payload)) + chunk_type + payload + pack(">I", crc32(chunk_type + payload))
    png = png[:33] + chunk + png[33:]
    response = http.post("/instagram/convert-jpeg", json={
        "png_base64": base64.b64encode(png).decode("ascii"),
        "expected_png_sha256": sha256(png).hexdigest(),
    }, headers=AUTH)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "SOURCE_PNG_INVALID"


@pytest.mark.parametrize("color_type,channels", [(4, 2), (6, 4)])
def test_convert_jpeg_rejects_16bit_alpha_before_downconversion(color_type, channels):
    from struct import pack
    from zlib import compress, crc32

    def chunk(kind, payload):
        return pack(">I", len(payload)) + kind + payload + pack(">I", crc32(kind + payload))

    pixel = b"\xff\xff" * (channels - 1) + b"\xff\xfe"
    rows = (b"\x00" + pixel * 80) * 100
    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", pack(">IIBBBBB", 80, 100, 16, color_type, 0, 0, 0))
           + chunk(b"IDAT", compress(rows)) + chunk(b"IEND", b""))
    response = http.post("/instagram/convert-jpeg", json={
        "png_base64": base64.b64encode(png).decode("ascii"),
        "expected_png_sha256": sha256(png).hexdigest(),
    }, headers=AUTH)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "SOURCE_ALPHA_UNSUPPORTED"


@pytest.mark.parametrize("protocol", ["http11", "http2"])
def test_prepare_keeps_header_request_id_when_body_is_lost(protocol):
    from types import SimpleNamespace

    def lose_body():
        trace = meta.requests[-1].extensions["trace"]
        trace(f"{protocol}.send_request_headers.started", {"request": SimpleNamespace(method=b"POST")})
        headers = [(b"X-FB-Request-ID", b"received-before-body-loss")]
        result = (b"HTTP/1.1", 200, b"OK", headers) if protocol == "http11" else (200, headers)
        trace(f"{protocol}.receive_response_headers.complete", {"return_value": result})
        raise httpx2.ReadError("body lost")

    meta = use_preparer(_ClosingFakeMeta(lose_body))
    body = assert_prepare_error(post_prepare(prepare_body()), 424, "META_UNAVAILABLE")
    assert body["meta_request_id"] == "received-before-body-loss"
    assert body["meta_attempted"] is True
    assert body["container_id"] is None
    assert len(meta.requests) == 1


@pytest.mark.parametrize("kind,payload", [
    (b"eXIf", b"II\x2a\x00\x08\x00\x00\x00\x01\x00\x12\x01\x03\x00\x01\x00\x00\x00\x06\x00\x00\x00\x00\x00\x00\x00"),
    (b"gAMA", b"\x00\x01\x86\xa0"),
], ids=["orientation-six", "linear-gamma"])
def test_convert_jpeg_rejects_unsupported_metadata_with_422(kind, payload):
    from tests.test_sns_jpeg import metadata_png
    png = metadata_png((kind, payload))
    response = http.post("/instagram/convert-jpeg", json={
        "png_base64": base64.b64encode(png).decode("ascii"),
        "expected_png_sha256": sha256(png).hexdigest(),
    }, headers=AUTH)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "SOURCE_PNG_INVALID"


@pytest.mark.parametrize("remaining,expected", [(1800, 200), (1200, 200), (1199, 409)])
def test_prepare_signed_url_expiry_and_query_preservation(remaining, expected):
    url = "https://assets.example.test/approved.jpg?X-Amz-Signature=fake%2Fvalue&X-Amz-Expires=1800&key=a+b"
    meta = use_preparer(_ClosingFakeMeta(ok_id("400"), status("FINISHED")))
    response = post_prepare(prepare_body(images=[url], url_expires_at=(START + timedelta(seconds=remaining)).isoformat()))
    assert response.status_code == expected
    if expected == 200:
        assert meta.form(0)["image_url"] == url
    else:
        assert response.json()["error"]["code"] == "IMAGE_URL_EXPIRING"
        assert response.json()["meta_attempted"] is False
        assert not meta.requests
    assert not publish_requests(meta)


@pytest.mark.parametrize("color_type,transparent,duplicate_header,expected_status,expected_code", [
    (0, False, False, 422, "SOURCE_PNG_INVALID"),
    (0, True, False, 422, "SOURCE_ALPHA_UNSUPPORTED"),
    (2, True, False, 422, "SOURCE_ALPHA_UNSUPPORTED"),
    (6, False, True, 422, "SOURCE_PNG_INVALID"),
    (2, False, True, 422, "SOURCE_PNG_INVALID"),
    (2, False, False, 200, None),
])
def test_convert_jpeg_high_bit_depth_and_duplicate_header(
    color_type, transparent, duplicate_header, expected_status, expected_code,
):
    from tests.test_sns_jpeg import high_bit_png

    def blocked_factory():
        pytest.fail("JPEG validation must not create a Meta client")

    app.dependency_overrides[get_instagram_client_factory] = blocked_factory
    png = high_bit_png(color_type, transparent=transparent, duplicate_header=duplicate_header)
    response = http.post("/instagram/convert-jpeg", json={
        "png_base64": base64.b64encode(png).decode("ascii"),
        "expected_png_sha256": sha256(png).hexdigest(),
    }, headers=AUTH)
    assert response.status_code == expected_status
    if expected_code:
        assert response.json()["error"]["code"] == expected_code
        assert "jpeg_base64" not in response.json()
    else:
        body = response.json()
        assert (body["width"], body["height"]) == (80, 100)
        assert body["source_png_sha256"] == sha256(png).hexdigest()
        with Image.open(BytesIO(base64.b64decode(body["jpeg_base64"]))) as image:
            assert all(abs(actual - expected) <= 2 for actual, expected in zip(image.getpixel((40, 50)), (18, 86, 153)))
