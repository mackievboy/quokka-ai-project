"""지역 캐러셀 본문 생성 점검 (POST /generate/carousel-caption). 실제 OpenAI 호출 없음.

가짜 클라이언트만 쓰고, 진짜 OpenAI 클라이언트가 만들어지면 바로 실패하게 막아 둔다.
"""

import json

import openai
import pytest
from fastapi.testclient import TestClient

from app.generators.ad_copy import AdGenerationError, ClientReply, Prompts
from app.generators.carousel_caption import generate_carousel_caption, render_carousel_prompts
from app.main import app, get_ad_client, get_ad_client_factory
from app.schemas import CarouselCaptionRequest

ITEMS = [
    {
        "store_name": "꿀떡트럭",
        "place": "망원한강공원 주차장 입구",
        "business_hours": "17:00~22:00",
        "menu_name": "치즈 듬뿍 불닭 떡볶이",
        "individual_caption": "국내산 쌀떡으로 만든 치즈 불닭 떡볶이를 들고 왔어요.",
    },
    {
        "store_name": "바삭붕어",
        "place": "합정역 7번 출구 앞",
        "business_hours": "15:00~21:00",
        "menu_name": "팥붕어빵",
        "individual_caption": "갓 구운 팥붕어빵을 들고 왔어요.",
    },
]
REQUEST_DATA = {"region": "마포구", "items": ITEMS}
REQUEST = CarouselCaptionRequest.model_validate(REQUEST_DATA)
CAPTION = "마포구에 오늘 들른 트럭들을 소개해요."


class FakeCarouselClient:
    """정해 둔 JSON 글을 돌려주고, 받은 프롬프트를 calls에 쌓는다."""

    def __init__(self, text: str | None = None) -> None:
        self.text = json.dumps({"caption": CAPTION}, ensure_ascii=False) if text is None else text
        self.calls: list[Prompts] = []

    def complete_carousel(self, prompts: Prompts) -> ClientReply:
        self.calls.append(prompts)
        return ClientReply(text=self.text, model="fake", input_tokens=0, output_tokens=0)


class _Blocked:
    def __init__(self, *args, **kwargs):
        raise AssertionError("실제 OpenAI 클라이언트가 만들어졌습니다")


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(openai, "OpenAI", _Blocked)
    get_ad_client.cache_clear()
    yield TestClient(app)
    app.dependency_overrides.clear()
    get_ad_client.cache_clear()


def use(fake: FakeCarouselClient) -> FakeCarouselClient:
    app.dependency_overrides[get_ad_client_factory] = lambda: lambda: fake
    return fake


def test_프롬프트_파일을_llm_prompts에서_읽고_입력을_넣는다() -> None:
    prompts = render_carousel_prompts(REQUEST)
    assert "캐러셀" in prompts.system
    assert "$" not in prompts.user
    assert "마포구" in prompts.user and "팥붕어빵" in prompts.user


def test_가짜_클라이언트로_본문을_만든다() -> None:
    fake = FakeCarouselClient()
    result = generate_carousel_caption(REQUEST, fake)
    assert result.content.caption == CAPTION
    assert result.model == "fake"
    assert len(fake.calls) == 1


@pytest.mark.parametrize("text", ['{"text": "x"}', '{"caption": ""}', "not json"], ids=["칸 이름 다름", "빈 본문", "JSON 아님"])
def test_형식이_틀린_출력은_invalid_output(text: str) -> None:
    with pytest.raises(AdGenerationError) as info:
        generate_carousel_caption(REQUEST, FakeCarouselClient(text))
    assert info.value.kind == "invalid_output"


def test_API_정상_응답(api: TestClient) -> None:
    fake = use(FakeCarouselClient())
    response = api.post("/generate/carousel-caption", json=REQUEST_DATA)
    assert response.status_code == 200
    body = response.json()
    assert body["caption"] == CAPTION
    assert body["meta"]["model"] == "fake"
    assert len(fake.calls) == 1


def test_API_광고가_1개면_400이고_생성하지_않는다(api: TestClient) -> None:
    fake = use(FakeCarouselClient())
    response = api.post("/generate/carousel-caption", json={"region": "마포구", "items": ITEMS[:1]})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_REQUEST"
    assert fake.calls == []


def test_API_깨진_출력은_503(api: TestClient) -> None:
    use(FakeCarouselClient('{"text": "x"}'))
    response = api.post("/generate/carousel-caption", json=REQUEST_DATA)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SERVICE_UNAVAILABLE"
