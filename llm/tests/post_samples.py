"""게시글(/post) 테스트가 함께 쓰는 예시 입력과 LLM 응답."""

import base64
import copy
import json

from app.generators.prompt import build_brief
from app.schemas import BriefDraft, BriefRequest, PostRequest
from tests.fakes import SAMPLE_BRIEF_DRAFT
from tests.helpers import REQUEST_DATA

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
IMAGE = {"media_type": "image/png", "data": base64.b64encode(PNG).decode()}
# /brief가 돌려준 기획서 전체 (Backend가 그대로 다시 보낸다)
BRIEF = json.loads(
    build_brief(BriefRequest.model_validate(REQUEST_DATA), BriefDraft.model_validate(SAMPLE_BRIEF_DRAFT)).model_dump_json()
)
POST_DATA = {
    "store": REQUEST_DATA["store"],
    "today": REQUEST_DATA["today"],
    "brief": BRIEF,
    "engine": {"sns_copy": "매운맛을 감싸는 치즈", "sns_concept": "떡볶이 위로 치즈가 길게 늘어나는 순간을 따뜻한 빛으로 그렸다."},
    "image": IMAGE,
}
POST_REQUEST = PostRequest.model_validate(POST_DATA)

# 코드 검사를 통과하는 긴 게시글 (본문 2문단 + 친구 태그 줄, 이모지 3개, 200~300자)
GOOD_CAPTION = (
    "매콤한 불닭 양념이 혀끝을 톡 쏘고 나면 고소한 치즈가 그 매운맛을 부드럽게 감싸 줘요 🧀 "
    "말랑하고 쫄깃한 쌀떡이라 양념이 겉돌지 않고 한 번에 어우러져요. "
    "맵기만 한 떡볶이가 아니라 치즈 덕분에 끝맛이 둥글게 남아서 계속 손이 가요.\n\n"
    "쌀떡의 쫀득함은 식어도 쉽게 딱딱해지지 않아서 천천히 먹어도 좋아요 🔥 "
    "한강 바람 쐬러 나온 길이라면 따끈한 불닭 떡볶이로 저녁을 시작해 보세요. "
    "매운 걸 좋아하는 사람도, 치즈를 좋아하는 사람도 같이 즐길 수 있는 맛이에요.\n\n"
    "떡볶이 같이 먹을 친구를 태그해 주세요 🙌"
)
HASHTAGS = ["#꿀떡트럭", "#망원한강공원", "#분식", "#떡볶이", "#푸드트럭"]
SHORT_POST = "매운 불닭 양념을 고소한 치즈가 감싸 줘요 🧀"
LANDING = "매콤한 양념 끝에 치즈가 부드럽게 남아요. 저녁 산책길에 들르기 딱 좋아요."


def draft_text(captions: list[str] | None = None, **changes: object) -> str:
    data = {
        "input_read": {
            "lettering": ["매운맛을 감싸는 치즈"],
            "appeals": [
                {"appeal": "쌀떡의 말랑하고 쫄깃한 식감", "kind": "맛·식감", "in_image": "안 쓰임", "obvious": "알릴 만함"}
            ],
            "fact_check": [],
        },
        "candidates": [
            {"approach": f"후보 {n}", "instagram_caption": caption}
            for n, caption in enumerate(captions or [GOOD_CAPTION] * 3, 1)
        ],
        "hashtags": HASHTAGS,
        "short_post": SHORT_POST,
        "landing_intro": LANDING,
    }
    data.update(changes)
    return json.dumps(data, ensure_ascii=False)


def score(cid: str, *, fact_pass: bool = True, connect: int = 8, natural: int = 8, total_rest: int = 8,
          weak: list | None = None, issues: list | None = None) -> dict:
    """심사 점수 하나. connect·natural 말고 네 점수(opening, concrete, unity, taste)는 total_rest."""
    return {
        "id": cid, "fact_pass": fact_pass, "fact_issues": issues or [], "connect": connect, "opening": total_rest,
        "concrete": total_rest, "unity": total_rest, "taste": total_rest, "natural": natural, "reason": "",
        "weak_points": weak or [],
    }


def extra(eid: str, *, fact_pass: bool = True, issues: list | None = None) -> dict:
    """함께 올릴 글(short, landing)의 사실 심사 하나."""
    return {"id": eid, "fact_pass": fact_pass, "fact_issues": issues or []}


def judge_text(scores: list[dict], best: str = "A", extras: list[dict] | None = None) -> str:
    """심사 결과. extras를 주지 않으면 short·landing 모두 사실 통과."""
    extras = [extra("short"), extra("landing")] if extras is None else extras
    return json.dumps({"scores": scores, "extras": extras, "best": best, "best_reason": ""}, ensure_ascii=False)


def edit_text(captions: dict[str, str]) -> str:
    """편집 결과 (글 id → 고친 글). 넣은 순서대로 돌려준다."""
    edits = [{"id": tid, "changes": [{"before": "a", "after": "b", "why": "찾음: 어색한 말"}], "kept": [], "caption": text}
             for tid, text in captions.items()]
    return json.dumps({"edits": edits}, ensure_ascii=False)


def post_data(**changes: object) -> dict:
    data = copy.deepcopy(POST_DATA)
    data.update(changes)
    return data
