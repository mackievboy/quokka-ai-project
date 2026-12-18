"""SNS 1단계 점검: Instagram 게시 클라이언트. 실제 Meta 호출 없음.

진짜 클라이언트(InstagramClient)에 가짜 네트워크(httpx2.MockTransport)를 끼워
Meta로 나갈 요청의 순서·내용과 응답 처리를 확인한다. 요청은 밖으로 나가지 않는다.
기다리는 시간(sleep)도 가짜라서 테스트는 바로 끝난다.
"""

import threading
import traceback
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs

import httpx2
import pytest

from app.generators.caption import (
    CaptionError,
    CarouselPost,
    PostStore,
    build_single_caption,
    carousel_caption_builder,
)
from app.publishing.instagram import (
    IMAGE_FETCH_FAILURES,
    IMAGE_REJECTIONS,
    CarouselImageFailure,
    CarouselPreparationError,
    ContainerNotReadyError,
    DeadlineExceededError,
    InstagramApiError,
    InstagramClient,
    InstagramCloseError,
    InstagramConfig,
    InstagramConfigError,
    InstagramNetworkError,
    PreparationRefusedError,
    PreparationStoppedError,
    PreparedPost,
    PublishNotSentError,
    PublishOutcome,
    PublishRejectedError,
    PublishingLimit,
    PublishReconciliation,
    PublishResult,
    PublishUncertainError,
    is_caption_rejection,
    is_meta_unavailable,
    publish_rejection_code,
)
from app.schemas import KST

TOKEN = "FAKE_TOKEN_MUST_NOT_LEAK"
USER = "17840000000000001"
BASE = "https://graph.facebook.com/v27.0"


def config(**changes: str) -> InstagramConfig:
    values = {"user_id": USER, "host": "graph.facebook.com", "access_token": TOKEN}
    values.update(changes)
    return InstagramConfig(**values)


class FakeMeta:
    """정해 둔 응답을 차례로 돌려주고, 받은 요청을 기록한다.

    replies 칸: (HTTP 상태, JSON 본문), httpx2.Response(본문을 직접 정할 때), 예외(네트워크 끊김 흉내),
    또는 인자 없는 함수(요청을 받은 순간 할 일을 한 뒤 위 셋 중 하나를 돌려준다. 예: 감시 타이머 울리기).
    tick: 요청 하나가 걸리는 시간(초). 요청마다 가짜 시계가 그만큼 흐른다.
    """

    def __init__(self, *replies: object, tick: float = 0.0) -> None:
        self.replies = list(replies)
        self.requests: list[httpx2.Request] = []
        self.sent_at: list[float] = []  # 요청을 보낸 시각(가짜 시계)
        self.sleeps: list[float] = []
        self.now = 0.0  # 가짜 시계. sleep하면 그만큼 흐른다.
        self.tick = tick

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        self.sent_at.append(self.now)
        self.now += self.tick
        reply = self.replies.pop(0)
        if callable(reply) and not isinstance(reply, Exception):
            reply = reply()
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, httpx2.Response):
            return reply
        status, body = reply
        return httpx2.Response(status, json=body)

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds

    def client(self, **kwargs: object) -> InstagramClient:
        http = httpx2.Client(transport=httpx2.MockTransport(self.handler))
        return InstagramClient(config(), http_client=http, sleep=self.sleep, clock=lambda: self.now, **kwargs)

    def calls(self) -> list[tuple[str, str]]:
        """(메서드, 경로+쿼리) 목록. 비교하기 쉽게 기본 주소는 뺀다."""
        out = []
        for r in self.requests:
            url = str(r.url)
            assert url.startswith(BASE)
            out.append((r.method, url[len(BASE):]))
        return out

    def form(self, i: int) -> dict[str, str]:
        return {k: v[0] for k, v in parse_qs(self.requests[i].content.decode()).items()}


def ok_id(value: str) -> tuple[int, dict]:
    return (200, {"id": value})


def status(code: str) -> tuple[int, dict]:
    return (200, {"status_code": code, "id": "1"})


def meta_error(
    http: int = 400, code: int = 36003, subcode: int = 2207009, *, transient: bool = False
) -> tuple[int, dict]:
    return (
        http,
        {
            "error": {
                "message": "원문 오류 메시지",
                "type": "OAuthException",
                "code": code,
                "error_subcode": subcode,
                "is_transient": transient,
                "fbtrace_id": "TRACE1",
            }
        },
    )


def by_included(included: tuple[int, ...]) -> str:
    """캐러셀 가짜 게시글 함수: 사진을 뺀 뒤 남은 사진 위치로 글을 만든다 (4단계 caption.carousel_caption_builder 자리)."""
    return "글 " + ",".join(map(str, included))


# ---- 설정 ----


def test_설정_환경변수에서_읽는다() -> None:
    env = {"IG_USER_ID": USER, "IG_API_HOST": "graph.instagram.com", "IG_ACCESS_TOKEN": TOKEN}
    c = InstagramConfig.from_env(env)
    assert c.base_url == "https://graph.instagram.com/v27.0"
    assert TOKEN not in repr(c)


def test_설정_없으면_변수_이름만_알려준다() -> None:
    with pytest.raises(InstagramConfigError) as info:
        InstagramConfig.from_env({"IG_ACCESS_TOKEN": TOKEN})
    assert "IG_USER_ID" in str(info.value) and "IG_API_HOST" in str(info.value)
    assert TOKEN not in str(info.value)


def test_설정_테스트에서는_실제_환경변수가_없다() -> None:
    with pytest.raises(InstagramConfigError):
        InstagramConfig.from_env()


@pytest.mark.parametrize(
    "changes",
    [
        {"host": "evil.example.com"},
        {"user_id": "123/../me"},
        {"access_token": "  "},
        {"api_version": "latest"},
    ],
)
def test_설정_잘못된_값은_막는다(changes: dict) -> None:
    with pytest.raises(InstagramConfigError):
        config(**changes)


# ---- 사진 1장 ----


def test_사진_1장_게시_순서와_내용() -> None:
    meta = FakeMeta(ok_id("111"), status("FINISHED"), ok_id("999"))
    result = meta.client().post_image("https://img.example.com/a.jpg", "오늘 영업합니다")

    assert result == PublishResult(media_id="999", container_id="111")
    assert meta.calls() == [
        ("POST", f"/{USER}/media"),
        ("GET", "/111?fields=status_code"),
        ("POST", f"/{USER}/media_publish"),
    ]
    assert meta.form(0) == {"image_url": "https://img.example.com/a.jpg", "caption": "오늘 영업합니다"}
    assert meta.form(2) == {"creation_id": "111"}
    for r in meta.requests:
        assert r.headers["Authorization"] == f"Bearer {TOKEN}"
        assert TOKEN not in str(r.url)


def test_처리_중이면_기다렸다가_다시_확인한다() -> None:
    meta = FakeMeta(ok_id("111"), status("IN_PROGRESS"), status("IN_PROGRESS"), status("FINISHED"), ok_id("999"))
    meta.client(poll_interval=60, max_wait=300).post_image("https://img.example.com/a.jpg", "글")
    assert meta.sleeps == [60, 60]


def test_기다리는_시간이_지나면_게시하지_않는다() -> None:
    meta = FakeMeta(ok_id("111"), *[status("IN_PROGRESS")] * 3)
    with pytest.raises(ContainerNotReadyError) as info:
        meta.client(poll_interval=60, max_wait=120).post_image("https://img.example.com/a.jpg", "글")
    assert info.value.timed_out and info.value.container_id == "111"
    assert meta.sleeps == [60, 60]
    assert all("media_publish" not in path for _, path in meta.calls())


@pytest.mark.parametrize("code", ["ERROR", "EXPIRED", "PUBLISHED"])
def test_게시할_수_없는_상태면_게시하지_않는다(code: str) -> None:
    meta = FakeMeta(ok_id("111"), status(code))
    with pytest.raises(ContainerNotReadyError) as info:
        meta.client().post_image("https://img.example.com/a.jpg", "글")
    assert info.value.status_code == code and not info.value.timed_out
    assert len(meta.requests) == 2


# ---- 캐러셀 ----


def test_캐러셀_게시_순서와_내용() -> None:
    meta = FakeMeta(
        ok_id("201"), ok_id("202"),  # 사진 컨테이너를 먼저 모두 만든다
        status("FINISHED"), status("FINISHED"),  # 그다음 한꺼번에 확인
        ok_id("300"), status("FINISHED"),
        ok_id("999"),
    )
    urls = ["https://img.example.com/1.jpg", "https://img.example.com/2.jpg"]
    result = meta.client().post_carousel(urls, by_included)

    assert result == PublishResult(media_id="999", container_id="300", included_indexes=(0, 1))
    assert meta.calls() == [
        ("POST", f"/{USER}/media"),
        ("POST", f"/{USER}/media"),
        ("GET", "/201?fields=status_code"),
        ("GET", "/202?fields=status_code"),
        ("POST", f"/{USER}/media"),
        ("GET", "/300?fields=status_code"),
        ("POST", f"/{USER}/media_publish"),
    ]
    assert meta.form(0) == {"image_url": urls[0], "is_carousel_item": "true"}  # 사진에는 게시글 없음
    assert meta.form(1) == {"image_url": urls[1], "is_carousel_item": "true"}
    assert meta.form(4) == {"media_type": "CAROUSEL", "children": "201,202", "caption": "글 0,1"}
    assert meta.form(6) == {"creation_id": "300"}
    assert meta.sleeps == []


def test_캐러셀은_처리_중인_사진만_다시_확인하고_한_번에_기다린다() -> None:
    meta = FakeMeta(
        ok_id("201"), ok_id("202"), ok_id("203"),
        status("FINISHED"), status("IN_PROGRESS"), status("IN_PROGRESS"),  # 1차 확인
        status("FINISHED"), status("FINISHED"),  # 60초 뒤: 202·203만 다시 확인
        ok_id("300"), status("FINISHED"),
        ok_id("999"),
    )
    urls = [f"https://img.example.com/{i}.jpg" for i in range(3)]
    meta.client().post_carousel(urls, by_included)
    gets = [p for m, p in meta.calls() if m == "GET"]
    assert gets[:5] == [f"/{i}?fields=status_code" for i in ("201", "202", "203", "202", "203")]
    assert meta.sleeps == [60]  # 사진 수와 상관없이 한 번만 기다림


def test_전체_마감_시간이_지나면_기다리지_않고_멈춘다() -> None:
    meta = FakeMeta(ok_id("201"), ok_id("202"), *[status("IN_PROGRESS")] * 4)
    urls = ["https://img.example.com/1.jpg", "https://img.example.com/2.jpg"]
    with pytest.raises(ContainerNotReadyError) as info:
        meta.client(poll_interval=60, max_wait=300, total_timeout=100).post_carousel(urls, by_included)
    assert info.value.timed_out
    assert meta.sleeps == [60]  # 60초 뒤 확인, 그다음 120초는 마감 100초를 넘기므로 멈춤
    assert all("media_publish" not in p for _, p in meta.calls())


def test_마감이_게시_직전에_지났으면_게시하지_않는다() -> None:
    meta = FakeMeta(ok_id("111"), status("FINISHED"), tick=6)  # 요청마다 6초: 두 번째 응답 뒤 12초 > 마감 10초
    with pytest.raises(DeadlineExceededError) as info:
        meta.client(total_timeout=10).post_image("https://img.example.com/a.jpg", "글")
    assert info.value.step == "게시" and info.value.container_id == "111"
    assert len(meta.requests) == 2  # 게시 요청 없음


def test_마감_뒤에는_어떤_요청도_보내지_않는다() -> None:
    """찬혁님 재현: 요청마다 1초, 사진 3장, 마감 2.5초. 예전에는 8초까지 GET 4번·묶음 POST가 더 나갔다."""
    meta = FakeMeta(ok_id("201"), ok_id("202"), ok_id("203"), *[status("FINISHED")] * 3, ok_id("300"), tick=1)
    urls = [f"https://img.example.com/{i}.jpg" for i in range(3)]
    with pytest.raises(DeadlineExceededError) as info:
        meta.client(total_timeout=2.5).post_carousel(urls, by_included)
    assert info.value.step == "상태 확인" and info.value.container_id == "201"
    assert meta.calls() == [("POST", f"/{USER}/media")] * 3  # 3초째 상태 확인부터 보내지 않음
    assert all(t < 2.5 for t in meta.sent_at)


def test_모두_FINISHED여도_마감이_지나면_묶음을_만들지_않는다() -> None:
    meta = FakeMeta(ok_id("201"), ok_id("202"), status("FINISHED"), status("FINISHED"), tick=1)
    urls = ["https://img.example.com/1.jpg", "https://img.example.com/2.jpg"]
    with pytest.raises(DeadlineExceededError) as info:
        meta.client(total_timeout=4).post_carousel(urls, by_included)
    assert info.value.step == "캐러셀 묶기"
    assert len(meta.requests) == 4  # 사진 2장 만들기 + 확인 2번, 묶음 POST 없음


def test_요청_타임아웃은_남은_시간을_넘지_않는다() -> None:
    meta = FakeMeta(ok_id("111"), status("FINISHED"), ok_id("999"), tick=1)
    meta.client(total_timeout=2.5).post_image("https://img.example.com/a.jpg", "글")
    read = [r.extensions["timeout"]["read"] for r in meta.requests]
    connect = [r.extensions["timeout"]["connect"] for r in meta.requests]
    assert read == [2.5, 1.5, 0.5]  # 기본 60초 대신 남은 시간
    assert connect == [2.5, 1.5, 0.5]


def test_마감이_없으면_기본_타임아웃을_쓴다() -> None:
    meta = FakeMeta(status("FINISHED"))
    meta.client().get_status("111")
    timeout = meta.requests[0].extensions["timeout"]
    assert (timeout["connect"], timeout["read"]) == (10.0, 60.0)


@pytest.mark.parametrize("count", [0, 1, 11])
def test_캐러셀_사진_수가_맞지_않으면_요청하지_않는다(count: int) -> None:
    meta = FakeMeta()
    with pytest.raises(ValueError):
        meta.client().post_carousel(["https://img.example.com/a.jpg"] * count, by_included)
    assert meta.requests == []


def test_캐러셀에_문자열_글을_넘기면_요청_전에_거부한다() -> None:
    """문자열은 사진이 빠졌을 때 남은 사진에 맞춰 다시 만들 수 없어 캐러셀 게시글로 받지 않는다."""
    meta = FakeMeta(ok_id("201"), ok_id("202"), status("FINISHED"), status("FINISHED"))
    urls = ["https://img.example.com/1.jpg", "https://img.example.com/2.jpg"]
    with pytest.raises(TypeError):
        meta.client().post_carousel(urls, "건대 오늘의 트럭")  # type: ignore[arg-type]
    assert len(meta.requests) == 0


# ---- 오류 ----


def test_Meta_오류는_코드를_담고_원문과_토큰은_메시지에_넣지_않는다() -> None:
    meta = FakeMeta(meta_error())
    with pytest.raises(InstagramApiError) as info:
        meta.client().post_image("https://img.example.com/a.jpg", "글")
    err = info.value
    assert (err.http_status, err.code, err.subcode, err.fbtrace_id) == (400, 36003, 2207009, "TRACE1")
    assert err.meta_message == "원문 오류 메시지"
    text = "".join(traceback.format_exception(err))
    assert "원문 오류 메시지" not in str(err)
    assert TOKEN not in text


def test_게시_전_단계의_네트워크_끊김은_네트워크_오류다() -> None:
    meta = FakeMeta(httpx2.ConnectTimeout("timeout"))
    with pytest.raises(InstagramNetworkError) as info:
        meta.client().post_image("https://img.example.com/a.jpg", "글")
    assert info.value.step == "컨테이너 만들기"


def test_컨테이너_ID가_없는_응답은_오류다() -> None:
    meta = FakeMeta((200, {"ok": True}))
    with pytest.raises(InstagramApiError):
        meta.client().post_image("https://img.example.com/a.jpg", "글")


@pytest.mark.parametrize(
    "reply",
    [
        httpx2.ReadTimeout("timeout"),
        (500, {"error": {"code": 1}}),
        (200, {}),
        httpx2.Response(200, content=b""),
        httpx2.Response(200, text="<html>ok</html>"),
        httpx2.Response(200, stream=httpx2.ByteStream(b"not-a-gzip-stream"), headers={"content-encoding": "gzip"}),
        (200, []),
        (200, {"id": "999", "error": {"code": 1}}),
        httpx2.Response(302, content=b""),
    ],
    ids=["응답 없음", "서버 오류", "게시물 ID 없음", "200 빈 본문", "200 HTML", "손상된 gzip", "200 배열", "200 오류 같이 옴", "302"],
)
def test_게시_결과가_불확실하면_다시_보내지_않고_확인_필요로_돌려준다(reply: object) -> None:
    meta = FakeMeta(ok_id("111"), status("FINISHED"), reply)
    with pytest.raises(PublishUncertainError) as info:
        meta.client().post_image("https://img.example.com/a.jpg", "글")
    assert info.value.container_id == "111"
    assert [p for _, p in meta.calls()].count(f"/{USER}/media_publish") == 1


def test_게시_요청이_거절되면_API_오류다() -> None:
    meta = FakeMeta(ok_id("111"), status("FINISHED"), meta_error(400, 9, 2207042))
    with pytest.raises(InstagramApiError) as info:
        meta.client().post_image("https://img.example.com/a.jpg", "글")
    assert (info.value.step, info.value.code, info.value.subcode) == ("게시", 9, 2207042)


def test_게시_거절이_JSON이_아니어도_4xx면_API_오류다() -> None:
    meta = FakeMeta(ok_id("111"), status("FINISHED"), httpx2.Response(403, text="<html>Forbidden</html>"))
    with pytest.raises(InstagramApiError) as info:
        meta.client().post_image("https://img.example.com/a.jpg", "글")
    assert (info.value.step, info.value.http_status) == ("게시", 403)


# ---- 연결 정리 ----


def test_직접_만든_연결은_with_문이_끝나면_닫힌다() -> None:
    with InstagramClient(config()) as client:
        http = client._http
        assert not http.is_closed
    assert http.is_closed


def test_오류가_나도_직접_만든_연결은_닫힌다() -> None:
    with pytest.raises(RuntimeError):
        with InstagramClient(config()) as client:
            http = client._http
            raise RuntimeError("게시 중 오류")
    assert http.is_closed


def broken_close_client(meta: FakeMeta) -> InstagramClient:
    """직접 만든 연결처럼 다루되, 닫을 때 실패하는 클라이언트."""
    client = meta.client()
    client._owns_http = True

    def fail() -> None:
        raise RuntimeError("close failed: secret detail")

    client._http.close = fail  # type: ignore[method-assign]
    return client


def test_게시_결과_불명에_연결_닫기까지_실패해도_확인_필요를_돌려준다() -> None:
    meta = FakeMeta(ok_id("111"), status("FINISHED"), (503, {"error": {"code": 2}}))
    with pytest.raises(PublishUncertainError) as info:
        with broken_close_client(meta) as client:
            client.post_image("https://img.example.com/a.jpg", "글")
    assert info.value.container_id == "111"
    assert [p for _, p in meta.calls()].count(f"/{USER}/media_publish") == 1


def test_다른_오류가_났으면_연결_닫기_실패가_덮지_않는다() -> None:
    meta = FakeMeta(meta_error(400, 9, 2207042))
    with pytest.raises(InstagramApiError):
        with broken_close_client(meta) as client:
            client.post_image("https://img.example.com/a.jpg", "글")


def test_정상_게시_뒤_연결_닫기만_실패하면_정리_오류다() -> None:
    meta = FakeMeta(ok_id("111"), status("FINISHED"), ok_id("999"))
    results = []
    with pytest.raises(InstagramCloseError) as info:
        with broken_close_client(meta) as client:
            results.append(client.post_image("https://img.example.com/a.jpg", "글"))
    assert results == [PublishResult(media_id="999", container_id="111")]  # 게시 결과는 이미 받았다
    assert "secret detail" not in str(info.value)  # 원래 예외 원문을 넣지 않는다
    assert [p for _, p in meta.calls()].count(f"/{USER}/media_publish") == 1


def test_close를_직접_불러도_닫기_실패는_정리_오류다() -> None:
    with pytest.raises(InstagramCloseError):
        broken_close_client(FakeMeta()).close()


def test_밖에서_넘긴_연결은_닫지_않는다() -> None:
    meta = FakeMeta()
    http = httpx2.Client(transport=httpx2.MockTransport(meta.handler))
    with InstagramClient(config(), http_client=http):
        pass
    InstagramClient(config(), http_client=http).close()
    assert not http.is_closed
    http.close()


def test_경로에_넣는_ID는_숫자만_허용한다() -> None:
    meta = FakeMeta()
    with pytest.raises(ValueError):
        meta.client().get_status("../me")
    assert meta.requests == []


# ---- 2단계: 남은 게시 한도 ----


def limit_reply(used: object = 2, total: object = 50, window: object = 86400) -> tuple[int, dict]:
    return (200, {"data": [{"quota_usage": used, "config": {"quota_total": total, "quota_duration": window}}]})


def test_한도_조회_요청과_결과() -> None:
    meta = FakeMeta(limit_reply(used=48, total=50))
    limit = meta.client().get_publishing_limit()

    assert limit == PublishingLimit(used=48, total=50, window_seconds=86400)
    assert limit.remaining == 2
    assert meta.calls() == [("GET", f"/{USER}/content_publishing_limit?fields=quota_usage%2Cconfig")]
    assert meta.requests[0].headers["Authorization"] == f"Bearer {TOKEN}"


def test_한도를_넘게_쓴_값이_와도_남은_수는_0이다() -> None:
    limit = FakeMeta(limit_reply(used=52, total=50)).client().get_publishing_limit()
    assert limit.remaining == 0


def test_한도가_100으로_오면_그대로_쓴다() -> None:
    limit = FakeMeta(limit_reply(used=0, total=100)).client().get_publishing_limit()
    assert limit.total == 100 and limit.remaining == 100


@pytest.mark.parametrize(
    "reply",
    [
        (200, {"data": []}),
        (200, {}),
        limit_reply(used="2"),
        limit_reply(total=None),
        limit_reply(window=True),
        limit_reply(used=-1),
    ],
    ids=["빈 목록", "data 없음", "문자 숫자", "한도 없음", "참거짓", "음수"],
)
def test_한도_응답_모양이_다르면_오류다(reply: tuple[int, dict]) -> None:
    with pytest.raises(InstagramApiError) as info:
        FakeMeta(reply).client().get_publishing_limit()
    assert info.value.step == "한도 조회"


def test_한도_조회_권한_오류는_API_오류다() -> None:
    with pytest.raises(InstagramApiError) as info:
        FakeMeta(meta_error(400, 10, 0)).client().get_publishing_limit()
    assert info.value.code == 10


# ---- 5단계: 캐러셀 일부 제외와 게시 결과 대조 ----

URLS = [f"https://img.example.com/{i}.jpg" for i in range(3)]


def publish_count(meta: FakeMeta) -> int:
    return [p for _, p in meta.calls()].count(f"/{USER}/media_publish")


# Meta 문서의 "이 사진 때문" 거절 (HTTP 400 + code·subcode 짝)
IMAGE_REJECTION_CASES = pytest.mark.parametrize(
    "code,subcode",
    [(36000, 2207004), (36001, 2207005), (36003, 2207009), (100, 2207023)],
    ids=["너무 큼", "형식", "비율", "종류 모름"],
)


@IMAGE_REJECTION_CASES
def test_이미지_문제로_거절된_사진만_빼고_게시한다(code: int, subcode: int) -> None:
    meta = FakeMeta(
        ok_id("201"), meta_error(400, code, subcode), ok_id("203"),
        status("FINISHED"), status("FINISHED"),
        ok_id("300"), status("FINISHED"), ok_id("999"),
    )
    result = meta.client().post_carousel(URLS, by_included)

    assert result == PublishResult(
        media_id="999",
        container_id="300",
        included_indexes=(0, 2),
        excluded_images=(CarouselImageFailure(1, "image_rejected", http_status=400, meta_code=code, meta_subcode=subcode),),
    )
    assert meta.form(5) == {"media_type": "CAROUSEL", "children": "201,203", "caption": "글 0,2"}


def test_사진_탓으로_보는_거절_코드_목록() -> None:
    assert IMAGE_REJECTIONS == {(36000, 2207004), (36001, 2207005), (36003, 2207009), (100, 2207023)}


def test_사진을_가져오지_못한_것으로_보는_코드_목록() -> None:
    assert IMAGE_FETCH_FAILURES == {(9004, 2207052), (24, 2207006), (-2, 2207003)}


@pytest.mark.parametrize("transient", [False, True], ids=["일시 장애 표시 없음", "일시 장애 표시 있음"])
@pytest.mark.parametrize(
    "code,subcode", [(9004, 2207052), (24, 2207006), (-2, 2207003)], ids=["주소에서 못 받음", "못 찾음", "내려받기 시간 초과"]
)
def test_사진을_가져오지_못하면_빼지_않고_준비_전체를_멈춘다(code: int, subcode: int, transient: bool) -> None:
    meta = FakeMeta(ok_id("201"), meta_error(400, code, subcode, transient=transient))
    with pytest.raises(PreparationStoppedError) as info:
        meta.client().post_carousel(URLS, by_included)
    err = info.value
    assert (err.code, err.indexes) == ("IMAGE_FETCH_FAILED", (1,))
    assert (err.http_status, err.meta_code, err.meta_subcode) == (400, code, subcode)
    assert len(meta.requests) == 2  # 세 번째 사진·상태 확인·묶음·게시 요청 없음


@IMAGE_REJECTION_CASES
def test_일시_장애_표시가_있으면_사진_탓으로_보지_않고_멈춘다(code: int, subcode: int) -> None:
    meta = FakeMeta(ok_id("201"), meta_error(400, code, subcode, transient=True))
    with pytest.raises(InstagramApiError) as info:
        meta.client().post_carousel(URLS, by_included)
    assert info.value.step == "컨테이너 만들기"
    assert (info.value.code, info.value.subcode, info.value.is_transient) == (code, subcode, True)
    assert len(meta.requests) == 2  # 세 번째 사진·상태 확인·묶음·게시 요청 없음


@pytest.mark.parametrize(
    "reply",
    [
        meta_error(400, 190, 463),
        meta_error(403, 200, 0),
        meta_error(400, 4, 0),
        meta_error(400, 4, 2207051),
        meta_error(400, 9, 2207042),
        meta_error(400, 25, 2207050),
        meta_error(500, -1, 2207001),
        meta_error(400, 1, 99),
        meta_error(400, 9004, 2207004),
        meta_error(400, 1, 2207052),
        meta_error(403, 9004, 2207052),
        (200, {"ok": True}),
    ],
    ids=["토큰 만료", "권한 없음", "호출 한도", "활동 제한", "게시 한도", "계정 제한", "Meta 서버 오류",
         "처음 보는 코드", "코드·하위 코드 짝이 다름", "다른 코드에 사진 하위 코드",
         "HTTP 400이 아님", "컨테이너 ID 없음"],
)
def test_사진_탓이_아닌_거절은_남은_사진을_보내지_않고_원래_오류를_낸다(reply: tuple[int, dict]) -> None:
    meta = FakeMeta(ok_id("201"), reply)
    with pytest.raises(InstagramApiError) as info:
        meta.client().post_carousel(URLS, by_included)
    assert info.value.step == "컨테이너 만들기"
    assert len(meta.requests) == 2  # 세 번째 사진·상태 확인·게시 요청 없음


def test_사진_만들기_중_네트워크_끊김은_사진_탓이_아니다() -> None:
    meta = FakeMeta(ok_id("201"), httpx2.ReadTimeout("timeout"))
    with pytest.raises(InstagramNetworkError) as info:
        meta.client().post_carousel(URLS, by_included)
    assert info.value.step == "컨테이너 만들기"
    assert len(meta.requests) == 2


@pytest.mark.parametrize(
    "reply",
    [httpx2.ReadTimeout("timeout"), (500, {"error": {"code": 2}}), meta_error(400, 190, 463)],
    ids=["네트워크 끊김", "Meta 서버 오류", "토큰 만료"],
)
def test_상태_확인_실패는_사진을_빼지_않고_멈춘다(reply: object) -> None:
    meta = FakeMeta(ok_id("201"), ok_id("202"), ok_id("203"), status("FINISHED"), reply)
    with pytest.raises((InstagramNetworkError, InstagramApiError)) as info:
        meta.client().post_carousel(URLS, by_included)
    assert info.value.step == "상태 확인"
    assert len(meta.requests) == 5 and publish_count(meta) == 0


def test_상태가_ERROR인_사진이_있으면_빼지_않고_준비_전체를_멈춘다() -> None:
    meta = FakeMeta(
        ok_id("201"), ok_id("202"), ok_id("203"),
        status("FINISHED"), status("ERROR"),
    )
    with pytest.raises(PreparationStoppedError) as info:
        meta.client().post_carousel(URLS, by_included)
    assert (info.value.code, info.value.indexes) == ("IMAGE_CONTAINER_FAILED", (1,))
    assert info.value.meta_code is None  # 원인 code가 없다
    assert len(meta.requests) == 5 and publish_count(meta) == 0  # 남은 상태 확인·묶음 요청 없음


@pytest.mark.parametrize("code", ["EXPIRED", "PUBLISHED", "SOMETHING_NEW"])
def test_사진_컨테이너에서_나올_수_없는_상태면_게시하지_않는다(code: str) -> None:
    meta = FakeMeta(ok_id("201"), ok_id("202"), status("FINISHED"), status(code))
    with pytest.raises(ContainerNotReadyError) as info:
        meta.client().post_carousel(URLS[:2], by_included)
    assert (info.value.container_id, info.value.status_code, info.value.timed_out) == ("202", code, False)
    assert len(meta.requests) == 4


def test_늦게_끝난_사진도_받은_순서대로_묶는다() -> None:
    meta = FakeMeta(
        ok_id("201"), ok_id("202"),
        status("IN_PROGRESS"), status("FINISHED"),  # 0번이 늦게 끝남
        status("FINISHED"),
        ok_id("300"), status("FINISHED"), ok_id("999"),
    )
    result = meta.client().post_carousel(URLS[:2], by_included)
    assert meta.form(5) == {"media_type": "CAROUSEL", "children": "201,202", "caption": "글 0,1"}
    assert result.included_indexes == (0, 1)


def test_다른_사진은_끝났는데_일부만_오래_걸리면_빼지_않고_준비_전체를_멈춘다() -> None:
    meta = FakeMeta(
        ok_id("201"), ok_id("202"), ok_id("203"),
        status("IN_PROGRESS"), status("FINISHED"), status("IN_PROGRESS"),
        status("IN_PROGRESS"), status("IN_PROGRESS"),  # 60초 뒤 201·203만 다시 확인
    )
    with pytest.raises(PreparationStoppedError) as info:
        meta.client(poll_interval=60, max_wait=100).post_carousel(URLS, by_included)
    assert (info.value.code, info.value.indexes) == ("CONTAINER_NOT_READY", (0, 2))  # 늦은 사진 위치
    assert meta.sleeps == [60]
    assert len(meta.requests) == 8 and publish_count(meta) == 0


def test_준비된_사진_없이_오래_걸리면_사진을_빼지_않고_시간_초과로_멈춘다() -> None:
    meta = FakeMeta(ok_id("201"), ok_id("202"), *[status("IN_PROGRESS")] * 4)
    with pytest.raises(ContainerNotReadyError) as info:
        meta.client(poll_interval=60, max_wait=100).post_carousel(URLS[:2], by_included)
    assert info.value.timed_out and info.value.container_id == "201"
    assert len(meta.requests) == 6 and publish_count(meta) == 0


def test_전체_마감이면_준비된_사진이_있어도_빼지_않고_멈춘다() -> None:
    meta = FakeMeta(ok_id("201"), ok_id("202"), status("FINISHED"), status("IN_PROGRESS"), status("IN_PROGRESS"))
    with pytest.raises(ContainerNotReadyError) as info:
        meta.client(poll_interval=60, max_wait=300, total_timeout=100).post_carousel(URLS[:2], by_included)
    assert info.value.timed_out and info.value.container_id == "202"
    assert len(meta.requests) == 5 and publish_count(meta) == 0


def test_한_장만_남으면_그_사진으로_단일_게시한다() -> None:
    meta = FakeMeta(
        ok_id("201"), meta_error(400, 36003, 2207009),
        status("FINISHED"),
        ok_id("400"), status("FINISHED"), ok_id("999"),
    )
    result = meta.client().post_carousel(URLS[:2], by_included)

    assert result == PublishResult(
        media_id="999",
        container_id="400",
        included_indexes=(0,),
        excluded_images=(
            CarouselImageFailure(1, "image_rejected", http_status=400, meta_code=36003, meta_subcode=2207009),
        ),
        single_image_fallback=True,
    )
    assert meta.form(3) == {"image_url": URLS[0], "caption": "글 0"}  # 캐러셀 사진이 아닌 단일 컨테이너
    assert meta.form(5) == {"creation_id": "400"}


def test_모든_사진이_이미지_문제면_게시하지_않고_뺀_이유를_준다() -> None:
    meta = FakeMeta(meta_error(400, 36003, 2207009), meta_error(400, 36001, 2207005))
    with pytest.raises(CarouselPreparationError) as info:
        meta.client().post_carousel(URLS[:2], by_included)
    assert [(f.index, f.reason, f.meta_subcode) for f in info.value.failures] == [
        (0, "image_rejected", 2207009),
        (1, "image_rejected", 2207005),
    ]
    assert len(meta.requests) == 2


def test_일부를_뺀_뒤_게시_결과가_불명이면_포함과_제외를_함께_넘긴다() -> None:
    meta = FakeMeta(
        ok_id("201"), meta_error(400, 36003, 2207009), ok_id("203"),
        status("FINISHED"), status("FINISHED"),
        ok_id("300"), status("FINISHED"),
        (503, {"error": {"code": 2}}),
    )
    with pytest.raises(PublishUncertainError) as info:
        meta.client().post_carousel(URLS, by_included)
    err = info.value
    assert err.container_id == "300"
    assert err.included_indexes == (0, 2)
    assert err.excluded_images == (
        CarouselImageFailure(1, "image_rejected", http_status=400, meta_code=36003, meta_subcode=2207009),
    )
    assert err.single_image_fallback is False
    assert publish_count(meta) == 1  # 다시 보내지 않음


def test_단일_전환_뒤_게시_결과가_불명이어도_전환_여부를_넘긴다() -> None:
    meta = FakeMeta(
        ok_id("201"), meta_error(400, 36003, 2207009),
        status("FINISHED"),
        ok_id("400"), status("FINISHED"),
        httpx2.ReadTimeout("timeout"),
    )
    with pytest.raises(PublishUncertainError) as info:
        meta.client().post_carousel(URLS[:2], by_included)
    err = info.value
    assert (err.container_id, err.included_indexes, err.single_image_fallback) == ("400", (0,), True)
    assert [f.index for f in err.excluded_images] == [1]
    assert publish_count(meta) == 1


def test_단일_전환도_같은_전체_마감을_지킨다() -> None:
    """요청마다 1초, 마감 3.5초: 단일 컨테이너는 3초에 만들었지만 4초째 상태 확인·게시는 보내지 않는다."""
    meta = FakeMeta(ok_id("201"), meta_error(400, 36003, 2207009), status("FINISHED"), ok_id("400"), tick=1)
    with pytest.raises(DeadlineExceededError) as info:
        meta.client(total_timeout=3.5).post_carousel(URLS[:2], by_included)
    assert (info.value.step, info.value.container_id) == ("상태 확인", "400")
    assert publish_count(meta) == 0
    assert all(t < 3.5 for t in meta.sent_at)


@pytest.mark.parametrize(
    "code,published",
    [("PUBLISHED", True), ("FINISHED", None), ("IN_PROGRESS", None), ("ERROR", None), ("EXPIRED", None)],
)
def test_대조는_상태만_조회하고_PUBLISHED가_아니면_실패로_단정하지_않는다(code: str, published: bool | None) -> None:
    meta = FakeMeta(status(code))
    result = meta.client().reconcile_publish("300")
    assert result == PublishReconciliation(container_id="300", status_code=code)
    assert result.published is published
    assert meta.calls() == [("GET", "/300?fields=status_code")]  # 게시 요청 없음


def api_error(http_status: int, code: int | None, subcode: int | None, *, transient: bool | None = None) -> InstagramApiError:
    return InstagramApiError("게시", http_status, code=code, subcode=subcode, is_transient=transient)


@pytest.mark.parametrize(
    "code,subcode,expected",
    [
        (9, 2207042, "PUBLISH_LIMIT_REACHED"),
        (4, 2207051, "PUBLISH_REJECTED"),
        (25, 2207050, "PUBLISH_REJECTED"),
        (9007, 2207027, "PUBLISH_REJECTED"),
        (-2, 2207020, "PUBLISH_REJECTED"),
    ],
    ids=["게시 한도", "스팸", "계정 제한", "준비 안 됨", "컨테이너 만료"],
)
def test_확인된_게시_거절_code만_거절로_본다(code: int, subcode: int, expected: str) -> None:
    assert publish_rejection_code(api_error(400, code, subcode)) == expected


@pytest.mark.parametrize(
    "error",
    [
        api_error(400, 9, 2207042, transient=True),
        api_error(500, 9, 2207042),
        api_error(403, 4, 2207051),
        api_error(400, 9, 2207051),
        api_error(400, -1, 2207001),
        api_error(400, 24, 2207008),
        api_error(400, 190, 463),
        api_error(400, None, None),
    ],
    ids=["일시 장애 표시", "HTTP 500", "HTTP 403", "짝이 다름", "Meta 서버 오류", "컨테이너 없음(일시)", "토큰", "code 없음"],
)
def test_그_밖의_게시_오류는_결과_불명이다(error: InstagramApiError) -> None:
    assert publish_rejection_code(error) is None


def test_게시글이_너무_길다는_거절을_알아본다() -> None:
    assert is_caption_rejection(api_error(400, 36004, 2207010))
    assert not is_caption_rejection(api_error(400, 36004, 2207009))
    assert not is_caption_rejection(api_error(500, 36004, 2207010))


# ---- 4단계: 사진을 뺀 뒤 그 사진들에 맞춘 게시글 (게시글 함수) ----


def store_post(i: int, tags: int = 3) -> CarouselPost:
    store = PostStore(
        f"가게{i}", f"장소{i}", datetime(2026, 12, 16, 17, tzinfo=KST), datetime(2026, 12, 16, 22, tzinfo=KST)
    )
    return CarouselPost(
        store=store, short_post=f"짧은 글{i}", post=f"가게{i} 게시글", hashtags=tuple(f"#태그{i}{n}" for n in range(tags))
    )


def test_게시글_함수는_사진을_뺀_뒤_남은_사진_위치로_한_번_부른다() -> None:
    calls: list[tuple[int, ...]] = []

    def caption(included: tuple[int, ...]) -> str:
        calls.append(included)
        return f"포함 {included}"

    meta = FakeMeta(
        ok_id("201"), meta_error(400, 36003, 2207009), ok_id("203"),
        status("FINISHED"), status("FINISHED"),
        ok_id("300"), status("FINISHED"), ok_id("999"),
    )
    meta.client().post_carousel(URLS, caption)
    assert calls == [(0, 2)]
    assert meta.form(5) == {"media_type": "CAROUSEL", "children": "201,203", "caption": "포함 (0, 2)"}


def test_빠진_사진의_가게는_Meta로_보내는_게시글에도_없다() -> None:
    """3장 → 2장: 보낸 글이 남은 사진 (0, 2)로 글 함수를 부른 결과와 같고, 빠진 가게는 없다."""
    build = carousel_caption_builder([store_post(i) for i in range(3)], "마포구")
    meta = FakeMeta(
        ok_id("201"), meta_error(400, 36003, 2207009), ok_id("203"),
        status("FINISHED"), status("FINISHED"),
        ok_id("300"), status("FINISHED"), ok_id("999"),
    )
    result = meta.client().post_carousel(URLS, build)
    assert result.included_indexes == (0, 2)
    sent = meta.form(5)["caption"]
    assert sent == build((0, 2))
    assert "가게0" in sent and "가게2" in sent
    assert "가게1" not in sent and "짧은 글1" not in sent


def test_한_장만_남으면_그_가게_1곳_글로_보낸다() -> None:
    """2장 → 1장: 보낸 글이 남은 사진 (1,)로 글 함수를 부른 결과(그 가게 1곳 글)와 같고, 빠진 가게는 없다."""
    posts = [store_post(0), store_post(1)]
    build = carousel_caption_builder(posts, "마포구")
    meta = FakeMeta(
        meta_error(400, 36003, 2207009), ok_id("202"),
        status("FINISHED"),
        ok_id("400"), status("FINISHED"), ok_id("999"),
    )
    result = meta.client().post_carousel(URLS[:2], build)
    assert result.single_image_fallback and result.included_indexes == (1,)
    sent = meta.form(3)
    assert sent == {"image_url": URLS[1], "caption": build((1,))}
    assert sent["caption"] == build_single_caption("가게1 게시글", posts[1].store, posts[1].hashtags)
    assert "가게0" not in sent["caption"]


def test_한_장만_남았는데_그_가게_글이_한도를_넘으면_게시_요청을_보내지_않는다() -> None:
    posts = [store_post(0, tags=6), store_post(1)]  # 0번 가게 해시태그 6개: 혼자 올리면 5개 한도를 넘는다
    build = carousel_caption_builder(posts, "마포구")  # 둘을 묶은 글은 지역 해시태그 4개라 통과
    meta = FakeMeta(ok_id("201"), meta_error(400, 36003, 2207009), status("FINISHED"))
    with pytest.raises(CaptionError) as info:
        meta.client().post_carousel(URLS[:2], build)
    assert [issue.code for issue in info.value.issues] == ["too_many_hashtags"]
    assert len(meta.requests) == 3  # 사진 2장 만들기·상태 확인뿐. 단일 컨테이너·게시 요청 없음
    assert publish_count(meta) == 0


# ---- 6단계 2: 게시 준비 (prepare) — 최종 컨테이너까지만, 게시 요청 없음 (#74 2·4절) ----

START = datetime(2026, 12, 16, 8, 0, tzinfo=timezone.utc)  # 가짜 실제 시각의 시작 (가짜 시계 0초)
DEADLINE = START + timedelta(seconds=960)  # Backend가 정한 반드시 답할 시각
URL_EXPIRES = START + timedelta(minutes=30)  # 사진 주소 만료


class FakeTimer:
    """감시 타이머 흉내. 실제로 기다리지 않고, 테스트가 fire()로 직접 울린다."""

    made: list["FakeTimer"] = []

    def __init__(self, delay: float, action: object) -> None:
        self.delay, self.action = delay, action
        self.started = self.cancelled = self.joined = False
        FakeTimer.made.append(self)

    def start(self) -> None:
        self.started = True

    def cancel(self) -> None:
        self.cancelled = True

    def join(self) -> None:
        self.joined = True

    def fire(self) -> None:
        self.action()


@pytest.fixture(autouse=True)
def _reset_timers() -> None:
    FakeTimer.made.clear()


def preparer(meta: FakeMeta, wall: object = None, **kwargs: object) -> InstagramClient:
    """가짜 시계(meta.now 초)에 맞춰 흐르는 가짜 실제 시각과 가짜 타이머를 끼운 클라이언트."""
    now = wall or (lambda: START + timedelta(seconds=meta.now))
    return meta.client(now=now, timer=FakeTimer, **kwargs)


def prepare(client: InstagramClient, urls: list[str], **kwargs: object) -> PreparedPost:
    kwargs.setdefault("deadline_at", DEADLINE)
    kwargs.setdefault("url_expires_at", URL_EXPIRES)
    return client.prepare(urls, by_included, **kwargs)


def test_사진_1장_준비는_최종_컨테이너까지만_만들고_게시하지_않는다() -> None:
    meta = FakeMeta(ok_id("400"), status("FINISHED"), tick=1)
    result = prepare(preparer(meta), URLS[:1])

    assert result == PreparedPost(
        container_id="400",
        included_indexes=(0,),
        excluded_images=(),
        single_image_fallback=False,
        caption="글 0",
        prepared_at=START + timedelta(seconds=1),  # 컨테이너 만들기 응답을 받은 시각
        expires_at=START + timedelta(seconds=1, hours=24),
        execution_finished_at=START + timedelta(seconds=2),
    )
    assert meta.form(0) == {"image_url": URLS[0], "caption": "글 0"}
    assert publish_count(meta) == 0


def test_캐러셀_준비는_사진을_빼고_묶은_뒤_게시하지_않는다() -> None:
    meta = FakeMeta(
        ok_id("201"), meta_error(400, 36003, 2207009), ok_id("203"),
        status("FINISHED"), status("FINISHED"),
        ok_id("300"), status("FINISHED"),
    )
    result = prepare(preparer(meta), URLS)
    assert (result.container_id, result.included_indexes, result.caption) == ("300", (0, 2), "글 0,2")
    assert result.excluded_images == (
        CarouselImageFailure(1, "image_rejected", http_status=400, meta_code=36003, meta_subcode=2207009),
    )
    assert not result.single_image_fallback
    assert len(meta.requests) == 7 and publish_count(meta) == 0


def test_캐러셀에서_한_장만_남으면_단일_컨테이너로_준비한다() -> None:
    meta = FakeMeta(ok_id("201"), meta_error(400, 36003, 2207009), status("FINISHED"), ok_id("400"), status("FINISHED"))
    result = prepare(preparer(meta), URLS[:2])
    assert (result.container_id, result.included_indexes, result.single_image_fallback) == ("400", (0,), True)
    assert meta.form(3) == {"image_url": URLS[0], "caption": "글 0"}
    assert publish_count(meta) == 0


def test_사진_1장이_사진_내용_문제로_거절되면_모든_사진이_빠진_것으로_멈춘다() -> None:
    meta = FakeMeta(meta_error(400, 36001, 2207005))
    with pytest.raises(CarouselPreparationError) as info:
        prepare(preparer(meta), URLS[:1])
    assert [(f.index, f.reason, f.meta_code) for f in info.value.failures] == [(0, "image_rejected", 36001)]


def test_사진_1장을_가져오지_못하면_IMAGE_FETCH_FAILED() -> None:
    meta = FakeMeta(meta_error(400, 9004, 2207052))
    with pytest.raises(PreparationStoppedError) as info:
        prepare(preparer(meta), URLS[:1])
    assert (info.value.code, info.value.indexes, info.value.meta_subcode) == ("IMAGE_FETCH_FAILED", (0,), 2207052)


def test_사진_1장_컨테이너가_ERROR면_IMAGE_CONTAINER_FAILED() -> None:
    meta = FakeMeta(ok_id("400"), status("ERROR"))
    with pytest.raises(PreparationStoppedError) as info:
        prepare(preparer(meta), URLS[:1])
    assert (info.value.code, info.value.indexes) == ("IMAGE_CONTAINER_FAILED", (0,))


def test_단일_전환에서_사진을_다시_가져오지_못하면_그_사진_위치로_멈춘다() -> None:
    meta = FakeMeta(meta_error(400, 36003, 2207009), ok_id("202"), status("FINISHED"), meta_error(400, 9004, 2207052))
    with pytest.raises(PreparationStoppedError) as info:
        prepare(preparer(meta), URLS[:2])
    assert (info.value.code, info.value.indexes) == ("IMAGE_FETCH_FAILED", (1,))


def test_단일_전환_컨테이너가_ERROR면_그_사진_문제로_멈춘다() -> None:
    meta = FakeMeta(
        ok_id("201"), meta_error(400, 36003, 2207009), status("FINISHED"), ok_id("400"), status("ERROR")
    )
    with pytest.raises(PreparationStoppedError) as info:
        prepare(preparer(meta), URLS[:2])
    assert (info.value.code, info.value.indexes) == ("IMAGE_CONTAINER_FAILED", (0,))


def test_캐러셀_묶음_컨테이너가_ERROR면_사진_탓으로_보지_않는다() -> None:
    meta = FakeMeta(ok_id("201"), ok_id("202"), status("FINISHED"), status("FINISHED"), ok_id("300"), status("ERROR"))
    with pytest.raises(ContainerNotReadyError) as info:
        prepare(preparer(meta), URLS[:2])
    assert (info.value.container_id, info.value.status_code) == ("300", "ERROR")


@pytest.mark.parametrize("seconds", [60, 30, 0, -5], ids=["딱 60초", "30초", "이미 지남", "과거"])
def test_새_요청_마감이_이미_지났으면_Meta를_부르지_않는다(seconds: int) -> None:
    meta = FakeMeta()
    with pytest.raises(PreparationRefusedError) as info:
        prepare(preparer(meta), URLS[:1], deadline_at=START + timedelta(seconds=seconds))
    assert info.value.code == "DEADLINE_TOO_CLOSE"
    assert meta.requests == [] and FakeTimer.made == []
    assert info.value.execution_finished_at == START


def test_사진_주소가_20분_미만_남았으면_컨테이너를_만들지_않는다() -> None:
    meta = FakeMeta()
    with pytest.raises(PreparationRefusedError) as info:
        prepare(preparer(meta), URLS[:1], url_expires_at=START + timedelta(minutes=19, seconds=59))
    assert info.value.code == "IMAGE_URL_EXPIRING"
    assert meta.requests == []


def test_사진_주소가_딱_20분_남았으면_시작한다() -> None:
    meta = FakeMeta(ok_id("400"), status("FINISHED"))
    result = prepare(preparer(meta), URLS[:1], url_expires_at=START + timedelta(minutes=20))
    assert result.container_id == "400"


def test_준비_도중_사진_주소가_만료되면_남은_사진을_넘기지_않는다() -> None:
    """실제 시각이 갑자기 뛰는 경우(서버 시계 조정 등): 두 번째 사진을 넘기기 직전에 만료를 알아챈다."""
    walls = iter([START, START, URL_EXPIRES, URL_EXPIRES])  # 받은 때, 1번 사진 전, 2번 사진 전, 끝난 시각
    meta = FakeMeta(ok_id("201"))
    with pytest.raises(PreparationRefusedError) as info:
        prepare(preparer(meta, wall=lambda: next(walls)), URLS[:2])
    assert info.value.code == "IMAGE_URL_EXPIRING"
    assert len(meta.requests) == 1


def test_새_Meta_요청은_끝_시각_60초_전까지만_보낸다() -> None:
    """끝 200초 → 새 요청 마감 140초. 요청마다 100초: 0·100초에 보내고 200초째 요청은 보내지 않는다."""
    meta = FakeMeta(ok_id("201"), ok_id("202"), tick=100)
    with pytest.raises(DeadlineExceededError):
        prepare(preparer(meta), URLS[:3], deadline_at=START + timedelta(seconds=200))
    assert meta.sent_at == [0, 100]
    assert publish_count(meta) == 0


@pytest.mark.parametrize(
    "deadline_at,expected",
    [(START + timedelta(seconds=500), 500), (DEADLINE, 960), (START + timedelta(hours=1), 960)],
    ids=["Backend 시각이 더 이름", "같음", "Backend 시각이 더 늦음 → 960초"],
)
def test_감시_타이머는_Backend_시각과_960초_중_이른_쪽에_울린다(deadline_at: datetime, expected: float) -> None:
    meta = FakeMeta(ok_id("400"), status("FINISHED"))
    prepare(preparer(meta), URLS[:1], deadline_at=deadline_at)
    (timer,) = FakeTimer.made
    assert timer.delay == expected
    assert timer.started and timer.cancelled and timer.joined  # 끝나면 타이머를 멈추고 기다린다


def test_끝_시각에_진행_중이던_요청이_끊기면_마감_초과로_멈추고_더_보내지_않는다() -> None:
    meta = FakeMeta(ok_id("201"), status("FINISHED"))

    def timer_rings_during_request() -> Exception:
        FakeTimer.made[0].fire()  # 감시 타이머가 연결을 닫는다
        return httpx2.ReadError("connection closed")  # 진행 중이던 요청이 끊긴다

    meta.replies.insert(1, timer_rings_during_request)  # 두 번째 사진 컨테이너 요청 도중
    client = preparer(meta)
    with pytest.raises(DeadlineExceededError) as info:
        prepare(client, URLS[:2])
    assert info.value.step == "컨테이너 만들기"
    assert len(meta.requests) == 2  # 상태 확인·묶음 요청 없음
    timer = FakeTimer.made[0]
    assert timer.cancelled and timer.joined
    assert info.value.execution_finished_at == START
    with pytest.raises(DeadlineExceededError):  # 닫힌 뒤로는 요청을 보내지 않는다
        client.get_status("201")
    assert len(meta.requests) == 2


def test_실패해도_끝난_시각을_남기고_타이머를_정리한다() -> None:
    meta = FakeMeta(ok_id("400"), meta_error(400, 190, 463), tick=3)
    with pytest.raises(InstagramApiError) as info:
        prepare(preparer(meta), URLS[:1])
    assert info.value.execution_finished_at == START + timedelta(seconds=6)
    timer = FakeTimer.made[0]
    assert timer.cancelled and timer.joined


@pytest.mark.parametrize(
    "urls,kwargs,error",
    [
        ([], {}, ValueError),
        (URLS * 4, {}, ValueError),  # 12장
        (URLS[:1], {"deadline_at": datetime(2026, 12, 16, 8, 16)}, ValueError),  # 시간대 없음
        (URLS[:1], {"url_expires_at": datetime(2026, 12, 16, 8, 30)}, ValueError),
    ],
    ids=["사진 없음", "11장 이상", "마감 시각 시간대 없음", "주소 만료 시각대 없음"],
)
def test_준비_입력이_틀리면_요청_전에_거부한다(urls: list[str], kwargs: dict, error: type) -> None:
    meta = FakeMeta()
    with pytest.raises(error):
        prepare(preparer(meta), urls, **kwargs)
    assert meta.requests == []


def test_준비_게시글은_글_함수로만_받는다() -> None:
    meta = FakeMeta()
    with pytest.raises(TypeError):
        preparer(meta).prepare(URLS[:1], "글", deadline_at=DEADLINE, url_expires_at=URL_EXPIRES)
    assert meta.requests == []


# ---- 6단계 3: 준비한 컨테이너 게시 (publish_prepared)·대조 (reconcile) — #74 2·3·4절 ----


def publisher(meta: FakeMeta) -> InstagramClient:
    return meta.client(timer=FakeTimer)


def test_FINISHED면_한_번_게시하고_게시물_ID를_돌려준다() -> None:
    meta = FakeMeta(status("FINISHED"), ok_id("999"))
    outcome = publisher(meta).publish_prepared("300", account_id=USER)
    assert outcome == PublishOutcome("published", "300", media_id="999")
    assert outcome.media_publish_sent is True
    assert meta.calls() == [("GET", "/300?fields=status_code"), ("POST", f"/{USER}/media_publish")]
    assert meta.form(1) == {"creation_id": "300"}  # 같은 컨테이너만 보낸다. 글·사진은 다시 만들지 않는다
    (timer,) = FakeTimer.made
    assert timer.delay == 150 and timer.cancelled and timer.joined


def test_이미_PUBLISHED면_보내지_않고_already_published() -> None:
    meta = FakeMeta(status("PUBLISHED"))
    outcome = publisher(meta).publish_prepared("300", account_id=USER)
    assert outcome == PublishOutcome("already_published", "300")
    assert outcome.media_publish_sent is False
    assert publish_count(meta) == 0


def test_계정이_다르면_Meta를_부르지_않는다() -> None:
    meta = FakeMeta()
    with pytest.raises(PublishNotSentError) as info:
        publisher(meta).publish_prepared("300", account_id="17840000000000999")
    assert info.value.code == "ACCOUNT_MISMATCH"
    assert meta.requests == []


@pytest.mark.parametrize(
    "state,code",
    [("EXPIRED", "CONTAINER_EXPIRED"), ("ERROR", "CONTAINER_EXPIRED"),
     ("IN_PROGRESS", "CONTAINER_NOT_READY"), ("SOMETHING_NEW", "CONTAINER_NOT_READY")],
)
def test_FINISHED가_아니면_보내지_않는다(state: str, code: str) -> None:
    meta = FakeMeta(status(state))
    with pytest.raises(PublishNotSentError) as info:
        publisher(meta).publish_prepared("300", account_id=USER)
    assert (info.value.code, info.value.status_code) == (code, state)
    assert publish_count(meta) == 0


@pytest.mark.parametrize(
    "reply,code",
    [
        (meta_error(400, 190, 463), "META_REJECTED"),
        (meta_error(403, 200, 0), "META_REJECTED"),
        (meta_error(400, 2, 0, transient=True), "META_UNAVAILABLE"),
        ((500, {"error": {"code": 2}}), "META_UNAVAILABLE"),
        (httpx2.ConnectError("down"), "META_UNAVAILABLE"),
        ((200, {"id": "300"}), "META_UNAVAILABLE"),  # status_code 없는 답
    ],
    ids=["토큰 만료", "권한 없음", "일시 장애 표시", "Meta 서버 오류", "연결 실패", "형식 오류"],
)
def test_보내기_전_상태_확인이_실패하면_보내지_않는다(reply: object, code: str) -> None:
    meta = FakeMeta(reply)
    with pytest.raises(PublishNotSentError) as info:
        publisher(meta).publish_prepared("300", account_id=USER)
    assert info.value.code == code
    assert publish_count(meta) == 0


@pytest.mark.parametrize(
    "code,subcode,expected",
    [(9, 2207042, "PUBLISH_LIMIT_REACHED"), (4, 2207051, "PUBLISH_REJECTED"), (25, 2207050, "PUBLISH_REJECTED")],
    ids=["게시 한도", "스팸", "계정 제한"],
)
def test_확인된_code로_거절되면_거절_오류이고_다시_보내지_않는다(code: int, subcode: int, expected: str) -> None:
    meta = FakeMeta(status("FINISHED"), meta_error(400, code, subcode))
    with pytest.raises(PublishRejectedError) as info:
        publisher(meta).publish_prepared("300", account_id=USER)
    err = info.value
    assert (err.code, err.container_id, err.http_status, err.meta_code, err.meta_subcode) == (
        expected, "300", 400, code, subcode,
    )
    assert publish_count(meta) == 1


@pytest.mark.parametrize(
    "reply",
    [
        httpx2.ReadTimeout("timeout"),
        (503, {"error": {"code": 2}}),
        meta_error(400, -1, 2207001),
        meta_error(400, 9, 2207042, transient=True),
        httpx2.Response(400, text="<html>proxy</html>"),
        (200, {}),
    ],
    ids=["응답 없음", "5xx", "처음 보는 거절", "일시 장애 표시", "프록시 HTML", "게시물 ID 없음"],
)
def test_보낸_뒤_결과를_모르면_uncertain이고_다시_보내지_않는다(reply: object) -> None:
    meta = FakeMeta(status("FINISHED"), reply)
    outcome = publisher(meta).publish_prepared("300", account_id=USER)
    assert (outcome.result, outcome.container_id, outcome.media_id) == ("uncertain", "300", None)
    assert outcome.media_publish_sent is True
    assert publish_count(meta) == 1


def test_게시_요청_도중_끝_시각에_끊기면_uncertain이다() -> None:
    meta = FakeMeta(status("FINISHED"))

    def timer_rings_during_publish() -> Exception:
        FakeTimer.made[0].fire()
        return httpx2.ReadError("connection closed")

    meta.replies.append(timer_rings_during_publish)
    outcome = publisher(meta).publish_prepared("300", account_id=USER)
    assert outcome.result == "uncertain"
    assert publish_count(meta) == 1


def test_상태_확인_도중_끝_시각에_끊기면_보내지_않는다() -> None:
    def timer_rings_during_status() -> Exception:
        FakeTimer.made[0].fire()
        return httpx2.ReadError("connection closed")

    meta = FakeMeta(timer_rings_during_status)
    with pytest.raises(PublishNotSentError) as info:
        publisher(meta).publish_prepared("300", account_id=USER)
    assert info.value.code == "META_UNAVAILABLE"
    assert publish_count(meta) == 0


def test_같은_프로세스에서_같은_컨테이너_게시가_진행_중이면_보내지_않는다() -> None:
    """첫 게시의 상태 확인 도중에 같은 컨테이너 게시가 또 들어온 경우."""
    second: list[object] = []
    meta = FakeMeta()

    def another_publish_arrives() -> tuple[int, dict]:
        other = FakeMeta()
        try:
            publisher(other).publish_prepared("300", account_id=USER)
        except PublishNotSentError as error:
            second.append(error.code)
        second.append(len(other.requests))
        return status("FINISHED")

    meta.replies.extend([another_publish_arrives, ok_id("999")])
    outcome = publisher(meta).publish_prepared("300", account_id=USER)
    assert outcome.result == "published"
    assert second == ["PUBLISH_IN_PROGRESS", 0]  # 두 번째는 Meta를 부르지 않았다
    assert publish_count(meta) == 1


def test_게시가_끝나면_같은_컨테이너_잠금이_풀린다() -> None:
    meta = FakeMeta(status("FINISHED"), (503, {}), status("PUBLISHED"))
    client = publisher(meta)
    assert client.publish_prepared("300", account_id=USER).result == "uncertain"
    assert client.publish_prepared("300", account_id=USER).result == "already_published"


def test_다른_컨테이너는_동시에_게시할_수_있다() -> None:
    results: list[str] = []
    gate = threading.Event()

    def slow_status() -> tuple[int, dict]:
        gate.wait(5)
        return status("FINISHED")

    meta_a = FakeMeta(slow_status, ok_id("901"))
    meta_b = FakeMeta(status("FINISHED"), ok_id("902"))
    worker = threading.Thread(target=lambda: results.append(publisher(meta_a).publish_prepared("301", account_id=USER).result))
    worker.start()
    results.append(publisher(meta_b).publish_prepared("302", account_id=USER).result)
    gate.set()
    worker.join(5)
    assert sorted(results) == ["published", "published"]


@pytest.mark.parametrize("bad", ["../media", "300?x=1", "", "가"])
def test_게시할_컨테이너_ID는_숫자만_받는다(bad: str) -> None:
    meta = FakeMeta()
    with pytest.raises(ValueError):
        publisher(meta).publish_prepared(bad, account_id=USER)
    assert meta.requests == []


@pytest.mark.parametrize("code", ["PUBLISHED", "FINISHED", "EXPIRED"])
def test_대조는_계정을_확인하고_상태만_읽는다(code: str) -> None:
    meta = FakeMeta(status(code))
    result = publisher(meta).reconcile("300", account_id=USER)
    assert result == PublishReconciliation(container_id="300", status_code=code)
    assert meta.calls() == [("GET", "/300?fields=status_code")]


def test_대조도_계정이_다르면_조회하지_않는다() -> None:
    meta = FakeMeta()
    with pytest.raises(PublishNotSentError) as info:
        publisher(meta).reconcile("300", account_id="1")
    assert info.value.code == "ACCOUNT_MISMATCH"
    assert meta.requests == []

# ---- 한도 조회 감시 타이머 (PR 2) ----


def test_한도_조회는_150초_감시_타이머를_켜고_정리한다() -> None:
    limit = publisher(FakeMeta(limit_reply())).get_publishing_limit()
    assert limit.remaining == 48
    timer = FakeTimer.made[0]
    assert timer.delay == 150.0
    assert timer.started and timer.cancelled and timer.joined


def test_한도_조회_도중_끝_시각에_끊기면_DeadlineExceededError() -> None:
    def timer_rings_during_limit() -> Exception:
        FakeTimer.made[0].fire()
        return httpx2.ReadError("connection closed")

    with pytest.raises(DeadlineExceededError):
        publisher(FakeMeta(timer_rings_during_limit)).get_publishing_limit()


@pytest.mark.parametrize(
    ("http", "transient", "expected"),
    [(400, False, False), (403, False, False), (400, True, True), (500, False, True), (503, False, True), (200, False, True)],
)
def test_Meta_일시_장애_판단(http: int, transient: bool, expected: bool) -> None:
    error = InstagramApiError("단계", http, code=1, subcode=2, is_transient=transient)
    assert is_meta_unavailable(error) is expected


# ---- #75 Backend 리뷰 반영: 보낸 뒤 스트림 오류, 끝 시각을 넘긴 준비 성공 ----


class _BrokenStream(httpx2.SyncByteStream):
    """응답 본문을 읽는 순간 (원하면 감시 타이머를 울리고) 오류를 낸다. 요청은 이미 보낸 뒤다."""

    def __init__(self, fire_timer: bool, error: type[RuntimeError] = httpx2.StreamClosed) -> None:
        self.fire_timer = fire_timer
        self.error = error

    def __iter__(self):
        if self.fire_timer:
            FakeTimer.made[0].fire()
        raise self.error()


@pytest.mark.parametrize("error", [httpx2.StreamClosed, RuntimeError], ids=["StreamClosed", "일반 RuntimeError"])
@pytest.mark.parametrize("fire_timer", [True, False], ids=["타이머가 울린 뒤", "타이머 없이"])
def test_게시_요청을_보낸_뒤_응답_읽기_오류는_uncertain이다(fire_timer: bool, error: type[RuntimeError]) -> None:
    """#75 Infra 리뷰: POST를 받은 뒤 응답을 읽다가 타이머가 울리고 일반 RuntimeError가 나도 '안 보냄'이 아니다."""
    meta = FakeMeta(status("FINISHED"), httpx2.Response(200, stream=_BrokenStream(fire_timer, error)))
    outcome = publisher(meta).publish_prepared("300", account_id=USER)
    assert outcome.result == "uncertain"
    assert outcome.media_publish_sent is True
    assert publish_count(meta) == 1


def test_게시_요청을_받은_쪽에서_타이머가_울리고_RuntimeError가_나도_uncertain이다() -> None:
    """전송 계층이 POST를 받은 뒤(보낸 뒤) 끝 시각이 되어 일반 RuntimeError가 나는 경우."""

    def received_then_timer_rings() -> RuntimeError:
        FakeTimer.made[0].fire()
        return RuntimeError("연결이 닫힘")

    meta = FakeMeta(status("FINISHED"), received_then_timer_rings)
    outcome = publisher(meta).publish_prepared("300", account_id=USER)
    assert outcome.result == "uncertain"
    assert outcome.media_publish_sent is True
    assert publish_count(meta) == 1


def test_게시_전에_타이머가_연결을_닫았으면_보내지_않은_것이다() -> None:
    """남은 시간 확인을 지난 직후, 보내기 전에 타이머가 연결을 닫음: httpx2가 보내기 전에 RuntimeError를 낸다."""
    meta = FakeMeta(status("FINISHED"))
    client = publisher(meta)
    real_timeout = client._timeout

    def timeout_then_timer_rings(step, deadline, container_id):
        result = real_timeout(step, deadline, container_id)
        if step == "게시":
            FakeTimer.made[0].fire()
        return result

    client._timeout = timeout_then_timer_rings  # type: ignore[method-assign]
    with pytest.raises(PublishNotSentError) as info:
        client.publish_prepared("300", account_id=USER)
    assert info.value.code == "META_UNAVAILABLE"
    assert publish_count(meta) == 0


def test_상태_조회_응답_스트림_오류는_연결_실패로_본다() -> None:
    meta = FakeMeta(httpx2.Response(200, stream=_BrokenStream(False)))
    with pytest.raises(InstagramNetworkError):
        meta.client().get_status("300")


def test_준비_마지막_응답과_타이머가_겹치면_성공으로_답하지_않는다() -> None:
    def finished_while_timer_rings() -> tuple[int, dict]:
        FakeTimer.made[0].fire()  # 마지막 FINISHED 응답이 오는 순간 끝 시각이 된다
        return status("FINISHED")

    meta = FakeMeta(ok_id("400"), finished_while_timer_rings)
    with pytest.raises(DeadlineExceededError) as info:
        prepare(preparer(meta), URLS[:1])
    assert info.value.step == "준비 마감"
    assert info.value.container_id == "400"
    assert publish_count(meta) == 0
    assert info.value.execution_finished_at is not None


def test_준비가_끝_시각을_넘겨_끝나면_타이머가_안_울려도_성공으로_답하지_않는다() -> None:
    meta = FakeMeta(ok_id("400"), status("FINISHED"))

    def late_finished() -> tuple[int, dict]:
        meta.now = 961  # 가짜 타이머는 울리지 않았지만 시계는 끝 시각(960초)을 넘었다
        return status("FINISHED")

    meta.replies[1] = late_finished
    with pytest.raises(DeadlineExceededError) as info:
        prepare(preparer(meta), URLS[:1])
    assert info.value.execution_finished_at == START + timedelta(seconds=961)


def test_준비가_끝_시각에_딱_맞춰_끝나면_성공이다() -> None:
    meta = FakeMeta(ok_id("400"), status("FINISHED"))

    def finished_on_time() -> tuple[int, dict]:
        meta.now = 960
        return status("FINISHED")

    meta.replies[1] = finished_on_time
    result = prepare(preparer(meta), URLS[:1])
    assert result.execution_finished_at == DEADLINE


def test_마감_비교와_끝난_시각은_같은_시계_값이다() -> None:
    """#75 Infra 리뷰: 시계를 두 번 읽으면 비교는 마감 정각, 응답은 마감 뒤일 수 있다. 한 번만 읽어야 한다."""
    meta = FakeMeta(ok_id("400"), status("FINISHED"))

    def finished_on_time() -> tuple[int, dict]:
        meta.now = 960
        return status("FINISHED")

    def wall() -> datetime:
        value = START + timedelta(seconds=meta.now)
        if meta.now == 960:
            meta.now = 961  # 마감 정각을 읽은 바로 다음 읽기는 마감 뒤가 된다
        return value

    meta.replies[1] = finished_on_time
    result = prepare(preparer(meta, wall=wall), URLS[:1])
    assert result.execution_finished_at == DEADLINE

def test_prepare_trace_preserves_response_id_before_actual_body_loss():
    import socket

    errors = []
    def reply(listener):
        try:
            connection, _ = listener.accept()
            with connection:
                connection.settimeout(3)
                incoming = b""
                while b"\r\n\r\n" not in incoming:
                    block = connection.recv(4096)
                    if not block:
                        raise AssertionError("request ended before headers")
                    incoming += block
                connection.sendall(
                    b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n"
                    b"X-FB-Request-ID: actual-loopback-id\r\nConnection: close\r\n\r\n{"
                )
        except Exception as error:
            errors.append(error)

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        listener.settimeout(5)
        thread = threading.Thread(target=reply, args=(listener,))
        thread.start()
        try:
            with httpx2.Client(trust_env=False, timeout=3) as network:
                observer = InstagramClient(config(), http_client=network)
                with pytest.raises(httpx2.RemoteProtocolError):
                    network.get(
                        f"http://127.0.0.1:{listener.getsockname()[1]}/fake",
                        extensions={"trace": observer._prepare_send_trace("GET")},
                    )
                assert observer.prepare_meta_attempted is True
                assert observer.prepare_meta_request_id == "actual-loopback-id"
                assert observer.prepare_container_id is None
        finally:
            thread.join(timeout=5)
        assert not thread.is_alive()
        assert not errors
