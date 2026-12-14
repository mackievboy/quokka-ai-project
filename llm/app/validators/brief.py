"""기획서(BriefDraft) 검사: LLM이 쓴 칸이 기획서 규칙을 지켰는지 코드로 확인한다 (AI 사용 안 함).

- 모양(칸·타입) 검사는 generate_structured()가 이미 했다. 여기서는 개수·근거·사실만 본다.
- 문제가 있어도 결과를 버리지 않고 Issue 목록을 함께 돌려준다 (/generate와 같은 방식).
- /brief 결과는 Backend를 거쳐 /post 입력(PostBriefInput)으로 다시 들어간다. 그 입력 검사를 여기서도 돌려
  /post에 그대로 넣을 수 없는 칸을 too_long·too_many로 알린다 (#80 Backend 리뷰). 글은 자르지 않는다.
- 기획서 LLM은 프로모션을 보지 않는다. 그래서 할인·이벤트를 뜻하는 말이 나오면 모두 알린다
  (0원 메뉴가 있을 때의 "무료"는 예외).
"""

from pydantic import ValidationError

from app import schemas
from app.schemas import BriefDraft, BriefRequest, PostBriefInput
from app.validators.rules import Issue, _bundles, _has_unparsable_price, _percents, _prices


def check_brief(request: BriefRequest, draft: BriefDraft) -> list[Issue]:
    """기획서 초안이 규칙을 지켰는지 검사한다. 문제가 없으면 빈 목록."""
    issues: list[Issue] = []

    def add(field: str, code: str, message: str) -> None:
        issues.append(Issue(field, code, message))

    # 빈 칸
    if not draft.product.strip():
        add("product", "empty", "product 칸이 비어 있습니다")
    # 분위기는 사장님이 입력했을 때만 채운다. 입력이 없으면 build_brief가 null로 둔다
    has_mood = bool(request.today.mood)
    if has_mood and not (draft.mood.ko or "").strip():
        add("mood.ko", "empty", "mood.ko 칸이 비어 있습니다")
    if has_mood and not (draft.mood.en or "").strip():
        add("mood.en", "empty", "mood.en 칸이 비어 있습니다")
    for name in ("unique", "owner_appeals", "food_appeals", "visual_appeals", "owner_notes"):
        for index, item in enumerate(getattr(draft, name)):
            if not item.text.strip():
                add(f"{name}[{index}].text", "empty", f"{name} 항목이 비어 있습니다")
    if draft.how_to_eat is not None and not draft.how_to_eat.text.strip():
        add("how_to_eat.text", "empty", "how_to_eat 칸이 비어 있습니다")

    # 개수
    for name, limit in (
        ("owner_appeals", schemas.BRIEF_OWNER_APPEALS_MAX),
        ("food_appeals", schemas.BRIEF_FOOD_APPEALS_MAX),
        ("visual_appeals", schemas.BRIEF_VISUAL_APPEALS_MAX),
    ):
        count = len(getattr(draft, name))
        if count > limit:
            add(name, "too_many", f"{name}: 최대 {limit}개입니다 (현재 {count}개)")

    # 근거: 칸마다 정해진 값만
    allowed_basis = {
        "unique": {schemas.BASIS_OWNER},
        "owner_appeals": {schemas.BASIS_OWNER},
        "food_appeals": {schemas.BASIS_FOOD},
        "visual_appeals": {schemas.BASIS_OWNER, schemas.BASIS_FOOD},
    }
    for name, allowed in allowed_basis.items():
        for index, item in enumerate(getattr(draft, name)):
            if item.basis not in allowed:
                add(f"{name}[{index}].basis", "invalid_basis", f"근거는 {' / '.join(sorted(allowed))} 중 하나여야 합니다")

    # 중심 매력은 매력 목록의 text를 글자 그대로 옮긴 것이어야 한다
    appeal_texts = [item.text for item in draft.owner_appeals + draft.food_appeals]
    if draft.hero_appeal not in appeal_texts:
        add("hero_appeal", "hero_not_in_appeals", "hero_appeal이 owner_appeals·food_appeals의 text와 같지 않습니다")

    # 사실 규칙: 이미지 엔진과 게시글에 넘어가는 글 전체
    featured = request.today.featured
    menu_prices: set[int] = set()
    if featured.price is not None:  # 광고할 메뉴 가격을 비우면 LLM은 가격을 보지 못한다
        menu_prices = {menu.price for menu in request.store.menus if menu.price is not None} | {featured.price}
    has_free_menu = 0 in menu_prices
    texts = {"product": draft.product, "hero_appeal": draft.hero_appeal}
    if has_mood and draft.mood.ko:
        texts["mood.ko"] = draft.mood.ko
    for name in ("unique", "owner_appeals", "food_appeals"):
        for index, item in enumerate(getattr(draft, name)):
            texts[f"{name}[{index}].text"] = item.text
    for index, item in enumerate(draft.visual_appeals):
        texts[f"visual_appeals[{index}].text"] = item.text
        texts[f"visual_appeals[{index}].shows"] = item.shows
    # 먹는 법·사장님 이야기도 게시글에 들어가므로 같은 사실 규칙으로 본다
    if draft.how_to_eat is not None:
        texts["how_to_eat.text"] = draft.how_to_eat.text
    for index, note in enumerate(draft.owner_notes):
        texts[f"owner_notes[{index}].text"] = note.text
    for field, text in texts.items():
        for word in schemas.BANNED_WORDS + schemas.COMPARISON_WORDS:
            if word in text:
                add(field, "exaggeration", f"과장·비교 표현을 쓸 수 없습니다: {word}")
        if _has_unparsable_price(text):
            add(field, "price_unparsable", "숫자가 너무 길어 읽을 수 없는 금액이 있습니다")
        for price in sorted(_prices(text) - {price for price in menu_prices if price}):
            add(field, "price_mismatch", f"입력에 없는 가격입니다: {price:,}원")
        for word in schemas.PROMOTION_WORDS:
            if word in text and not (word == "무료" and has_free_menu):
                add(field, "unsupported_promotion", f"기획서에는 할인·이벤트를 쓰지 않습니다: {word}")
        for percent in sorted(_percents(text)):
            add(field, "unsupported_promotion", f"기획서에는 할인율을 쓰지 않습니다: {percent}%")
        for first, second in sorted(_bundles(text)):
            add(field, "unsupported_promotion", f"기획서에는 묶음 이벤트를 쓰지 않습니다: {first}+{second}")

    # 매력 개수(too_many)처럼 위에서 이미 알린 칸·code는 다시 넣지 않는다
    seen = {(issue.field, issue.code) for issue in issues}
    issues += [issue for issue in _post_input_issues(draft, has_mood) if (issue.field, issue.code) not in seen]
    return issues


# /post 입력 칸 이름 → 이 검사의 칸 이름 (기존 issue와 같이 BriefDraft 이름을 쓴다)
_POST_FIELD_NAMES = {"unique_features": "unique"}


def _post_input_issues(draft: BriefDraft, has_mood: bool) -> list[Issue]:
    """이 기획서를 /post에 그대로 넣었을 때 입력 검사(PostBriefInput)에 걸리는 칸.

    빈 칸은 위에서 empty로 이미 알리므로 뺀다. 개수 초과는 too_many, 그 밖(글자 수·결합 문자 등)은 too_long.
    """
    data = {
        "product": draft.product,
        "unique_features": [{"text": item.text} for item in draft.unique],
        "owner_appeals": [{"text": item.text} for item in draft.owner_appeals],
        "food_appeals": [{"text": item.text} for item in draft.food_appeals],
        "hero_appeal": draft.hero_appeal,
        "mood": {"ko": draft.mood.ko if has_mood else None},  # 분위기 입력이 없으면 build_brief가 null로 둔다
        "how_to_eat": (
            {"text": draft.how_to_eat.text, "basis": draft.how_to_eat.basis} if draft.how_to_eat is not None else None
        ),
        "owner_notes": [{"kind": note.kind, "text": note.text} for note in draft.owner_notes],
    }
    try:
        PostBriefInput.model_validate(data)
    except ValidationError as error:
        found: list[Issue] = []
        for item in error.errors():
            if item["type"] == "string_too_short":
                continue
            field = ""
            for part in item["loc"]:
                if isinstance(part, int):
                    field += f"[{part}]"
                else:
                    name = _POST_FIELD_NAMES.get(str(part), str(part))
                    field += f".{name}" if field else name
            if item["type"] == "too_long":  # 목록 개수 상한
                found.append(Issue(field, "too_many", f"{field}: /post에 넣을 수 있는 개수를 넘습니다"))
            else:
                found.append(Issue(field, "too_long", f"{field}: /post에 넣을 수 있는 글자 수를 넘습니다"))
        return found
    return []
