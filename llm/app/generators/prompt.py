"""두 단계 흐름 1단계: 이미지 엔진에 넘길 광고 기획서 (POST /brief, 2026-12-11).

흐름: BriefRequest(사장님 입력) → render_brief_prompts() → 클라이언트 → BriefDraft(LLM 출력)
      → build_brief()가 입력값·규칙 줄을 붙여 Brief(계약 모양)로 만든다.

LLM에 넣는 것: 가게 이름·카테고리·한 줄 소개(선택), 전체 메뉴(이름·가격), 광고할 메뉴 이름·가격·묘사, 분위기.
LLM에 넣지 않는 것: 장소, 영업 시간, 프로모션, 사진. 장소·시간·프로모션은 코드가 기획서에 그대로 붙인다.
LLM이 쓰는 칸: product, unique, owner_appeals, food_appeals, hero_appeal, visual_appeals, how_to_eat, owner_notes, mood.
프롬프트는 prompts/brief_system.txt·brief_user.txt, 규칙 줄은 brief_fact_rules.txt·brief_creative_rules.txt.
"""

from string import Template

from app.generators.ad_copy import (
    DESCRIPTION_NONE,
    FEATURED_PRICE_NONE,
    GenerationResult,
    StructuredClient,
    StructuredPrompts,
    _clean,
    _format_menu,
    _format_price,
    _load,
    format_business_hours,
    generate_structured,
)
from app.schemas import (
    BRIEF_VERSION,
    Brief,
    BriefDraft,
    BriefFeaturedMenu,
    BriefMenuItem,
    BriefMood,
    BriefRequest,
    BriefStore,
    BriefToday,
)

# 기획서 프롬프트는 분위기가 없을 때 /generate와 다른 말을 쓴다 (실험 기획서 v6t와 같게).
BRIEF_MOOD_NONE = "입력 없음"
BRIEF_INTRO_NONE = "없음"  # 가게 한 줄 소개를 입력하지 않았을 때


def _rules(name: str) -> list[str]:
    # 한 줄에 규칙 하나. 빈 줄은 건너뛴다.
    return [line.strip() for line in _load(name).splitlines() if line.strip()]


def render_brief_prompts(request: BriefRequest) -> StructuredPrompts:
    """입력을 채운 기획서 프롬프트를 만든다. 채우지 못한 $빈칸이 있으면 KeyError."""
    featured = request.today.featured
    show_prices = featured.price is not None
    user = Template(_load("brief_user.txt")).substitute(
        store_name=_clean(request.store.name),
        category=_clean(request.store.category),
        store_intro=_clean(request.store.intro) if request.store.intro else BRIEF_INTRO_NONE,
        menus="\n".join(_format_menu(menu, show_price=show_prices) for menu in request.store.menus),
        featured_name=_clean(featured.name),
        featured_price=_format_price(featured.price) if show_prices else FEATURED_PRICE_NONE,
        featured_description=_clean(featured.description) if featured.description else DESCRIPTION_NONE,
        mood=_clean(request.today.mood) if request.today.mood else BRIEF_MOOD_NONE,
    )
    return StructuredPrompts(system=_load("brief_system.txt").rstrip("\n"), user=user.rstrip("\n"), output=BriefDraft)


def build_brief(request: BriefRequest, draft: BriefDraft) -> Brief:
    """LLM 출력에 사장님 입력값과 규칙 줄을 붙여 Backend·이미지 엔진에 줄 기획서를 만든다."""
    store = request.store
    today = request.today
    featured = today.featured
    return Brief(
        brief_version=BRIEF_VERSION,
        store=BriefStore(name=store.name, category=store.category, intro=store.intro),
        featured_menu=BriefFeaturedMenu(name=featured.name, price=featured.price),
        today=BriefToday(
            place=today.place,
            start_at=today.start_at,
            end_at=today.end_at,
            hours_text=format_business_hours(today.start_at, today.end_at),
            promotion=today.promotion,
        ),
        product=draft.product,
        unique_features=draft.unique,
        hero_appeal=draft.hero_appeal,
        owner_appeals=draft.owner_appeals,
        food_appeals=draft.food_appeals,
        visual_appeals=draft.visual_appeals,
        how_to_eat=draft.how_to_eat,
        owner_notes=draft.owner_notes,
        menu_board=[
            BriefMenuItem(name=menu.name, price=menu.price, featured=menu.name == featured.name)
            for menu in store.menus
        ],
        # 사장님이 분위기를 입력하지 않았으면 LLM이 무엇을 썼든 전부 null로 둔다
        mood=(
            BriefMood(input=today.mood, ko=draft.mood.ko, en=draft.mood.en)
            if today.mood
            else BriefMood(input=None, ko=None, en=None)
        ),
        fact_rules=_rules("brief_fact_rules.txt"),
        creative_rules=_rules("brief_creative_rules.txt"),
    )


def generate_brief(request: BriefRequest, client: StructuredClient) -> GenerationResult:
    """사장님 입력으로 기획서 초안(BriefDraft)을 만든다. 계약 모양은 build_brief()로 만든다."""
    return generate_structured(render_brief_prompts(request), client)
