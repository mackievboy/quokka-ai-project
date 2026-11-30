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
