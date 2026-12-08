"""테스트·확인용 가짜 클라이언트.

실제 OpenAI를 부르지 않고 정해 둔 JSON 글이나 에러를 돌려준다. 비용이 들지 않는다.
진짜 클라이언트(OpenAIAdClient)와 같은 complete() 모양을 지키므로
generate_ad()의 검사 동작을 그대로 확인할 수 있다.
"""

import json

from app.generators.ad_copy import ClientReply, Prompts

# AdContent 스키마에 맞는 예시 결과 (꿀떡트럭 예시 입력 기준)
SAMPLE_AD_CONTENT = {
    "analysis": "한강공원 나들이 손님에게 광고할 메뉴 치즈 불닭 떡볶이를 강조한다. 근거: 메뉴 이름 '치즈 듬뿍 불닭', 묘사 '국내산 쌀떡'.",
    "concept": "아늑한 저녁 나들이 톤. 떡볶이가 돋보이는 단순한 나무 상판과 따뜻한 베이지 배경, 부드러운 빛.",
    "ad_title": "치즈 불닭의 밤",
    "promo_copy": "국내산 쌀떡에 치즈 듬뿍",
    "instagram_caption": (
        "꿀떡트럭이 오늘 망원한강공원 주차장 입구에 찾아갑니다! 11월 27일(금) 17:00~22:00 🌇\n"
        "국내산 쌀떡으로 만든 치즈 듬뿍 불닭 떡볶이 6,000원, 어묵은 무료로 준비했어요.\n"
        "6시 전 방문 시 음료 1잔 무료! 한강 나들이 길에 따뜻하게 들러 주세요. 기다리고 있을게요."
    ),
    "hashtags": ["#꿀떡트럭", "#망원한강공원", "#분식", "#떡볶이", "#푸드트럭"],
    "landing_intro": "망원한강공원에서 만나는 꿀떡트럭. 국내산 쌀떡으로 만든 치즈 불닭 떡볶이를 맛보세요.",
    "image_prompt": {
        "positive": (
            "Empty plain wooden tabletop with a clear space in the center, no food or dishes. "
            "Plain smooth warm beige background, soft diffused light, minimal and clean."
        ),
        "negative": (
            "food, dishes, plates, cups, people, hands, clutter, advertising text, "
            "captions, extra logos, watermark, gibberish text"
        ),
    },
}


class FakeAdClient:
    """정해 둔 JSON 글(text)을 돌려주거나, 정해 둔 에러(error)를 낸다.

    calls에 받은 프롬프트를 쌓아 두어, 무엇이 전달됐는지 확인할 수 있다.
    """

    def __init__(self, text: str | None = None, *, error: Exception | None = None) -> None:
        self.text = json.dumps(SAMPLE_AD_CONTENT, ensure_ascii=False) if text is None else text
        self.error = error
        self.calls: list[Prompts] = []

    def complete(self, prompts: Prompts) -> ClientReply:
        self.calls.append(prompts)
        if self.error is not None:
            raise self.error
        return ClientReply(text=self.text, model="fake", input_tokens=0, output_tokens=0)


# ---------------------------------------------------------------------------
# 두 단계 흐름 (POST /brief, POST /post)용 가짜 클라이언트와 예시 결과 (꿀떡트럭 예시 입력 기준)
# ---------------------------------------------------------------------------

SAMPLE_BRIEF = {
    "keep": ["rice cake tteokbokki in red sauce", "melted cheese on top"],
    "visual": ["stretchy melted cheese", "glossy red sauce"],
    "appeal": "이 가게만의 장점이나 특징: 국내산 쌀떡(묘사). 광고에 쓸 매력: 1. 쫄깃한 쌀떡 2. 매콤한 불닭 맛",
    "experience": {
        "when": ["찬바람 부는 저녁", "매콤한 게 당길 때", "산책하다 출출할 때"],
        "who": ["혼자인 나", "같이 걷는 친구"],
        "feeling": ["매운맛이 주는 개운함", "따끈한 위로", "나에게 주는 보상"],
    },
    "mood": "cozy",
}

SAMPLE_POST = {
    "image_read": {
        "lettering": ["한강 바람엔 불닭 떡볶이"],
        "scene": "치즈가 녹은 떡볶이가 강가 벤치 위에 놓여 있다.",
        "message": "한강에서 찬바람을 맞을 때 매콤한 떡볶이가 반갑다.",
        "fact_check": [],
    },
    "instagram_caption": (
        "치즈 듬뿍 불닭 떡볶이, 한강 바람 맞으면 더 생각나요..\n\n"
        "해 질 녘 한강 따라 걷다 보면 매콤한 게 당기잖아요. 국내산 쌀떡이라 쫄깃하게 씹혀서 "
        "한 접시 금방 비우게 되더라고요 ㅎㅎ\n\n"
        "6시 전 방문 시 음료 1잔 무료라서 매운맛 달래기도 좋아요. 어묵도 무료라 떡볶이 국물에 "
        "같이 곁들이면 딱이에요 ^^\n\n"
        "찬바람 부는 저녁, 산책 끝에 따끈하게 한 접시 어떠세요?\n\n"
        "오늘 산책길에 들러 보세요!\n\n"
        "📍꿀떡트럭\n"
        "📍망원한강공원 주차장 입구\n"
        "📍11월 27일(금) 17:00~22:00\n\n"
        "• 치즈 듬뿍 불닭 떡볶이 6,000원\n"
        "• 어묵 무료"
    ),
    "landing_intro": "한강 바람이 차가운 저녁엔 매콤한 게 당겨요. 쫄깃한 쌀떡에 치즈까지 녹아 있어 든든해요.",
    "hashtags": ["#꿀떡트럭", "#망원한강공원", "#분식", "#불닭떡볶이", "#푸드트럭"],
}


class FakeVisionClient:
    """두 단계용 가짜 클라이언트. 요청한 출력 스키마(Brief·PostContent)에 맞는 예시 JSON 글을 돌려준다.

    text를 주면 그 글을, error를 주면 그 에러를 낸다. calls에 (프롬프트, 출력 스키마 이름)을 쌓는다.
    """

    def __init__(self, text: str | None = None, *, error: Exception | None = None) -> None:
        self.text = text
        self.error = error
        self.calls: list[tuple[object, str]] = []

    def complete(self, prompts: object, output: type) -> ClientReply:
        self.calls.append((prompts, output.__name__))
        if self.error is not None:
            raise self.error
        sample = SAMPLE_BRIEF if output.__name__ == "Brief" else SAMPLE_POST
        text = json.dumps(sample, ensure_ascii=False) if self.text is None else self.text
        return ClientReply(text=text, model="fake", input_tokens=0, output_tokens=0)
