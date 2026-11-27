"""광고 콘텐츠 생성.

처음 생성은 OpenAI 호출 1번으로 AdContent의 모든 필드를 만든다 (2026-11-27 결정).
분석·콘셉트를 먼저 쓰게 해서 문구와 이미지 프롬프트의 방향을 맞추기 위해서다.
OpenAI 호출은 baseline 3단계에서 이 파일에 추가한다.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from string import Template
from typing import NamedTuple

from app import schemas
from app.schemas import AdRequest, MenuItem, TodayBusiness

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "prompts"

# 한국 시간. 한국은 서머타임이 없어 +09:00 고정값으로 충분하다.
# (zoneinfo("Asia/Seoul")은 Windows에서 tzdata 패키지가 추가로 필요하다)
KST = timezone(timedelta(hours=9), "KST")
WEEKDAYS = "월화수목금토일"

# system.txt의 $빈칸에 채울 값. 숫자와 규칙 단어는 schemas.py 상수 한곳에서만 정한다.
LIMITS = {
    "banned_words": ", ".join(schemas.BANNED_WORDS),
    "negative_required": ", ".join(schemas.NEGATIVE_REQUIRED),
    "angle_words": ", ".join(schemas.ANGLE_WORDS),
    "ad_title_max": schemas.AD_TITLE_MAX,
    "promo_copy_max": schemas.PROMO_COPY_MAX,
    "caption_min": schemas.CAPTION_MIN,
    "caption_max": schemas.CAPTION_MAX,
    "caption_head": schemas.CAPTION_HEAD,
    "caption_emoji_max": schemas.CAPTION_EMOJI_MAX,
    "hashtags_min": schemas.HASHTAGS_MIN,
    "hashtags_max": schemas.HASHTAGS_MAX,
    "hashtag_max": schemas.HASHTAG_MAX,
    "landing_sentences_min": schemas.LANDING_INTRO_SENTENCES[0],
    "landing_sentences_max": schemas.LANDING_INTRO_SENTENCES[1],
    "landing_intro_max": schemas.LANDING_INTRO_MAX,
    "positive_words_max": schemas.PROMPT_POSITIVE_WORDS_MAX,
    "negative_words_max": schemas.PROMPT_NEGATIVE_WORDS_MAX,
}

MOOD_NONE = "입력 없음 (가게·메뉴·장소를 분석해서 정할 것)"
DESCRIPTION_NONE = "없음 (메뉴 이름에서 꾸밈말을 찾을 것)"
# 광고할 메뉴 가격을 비우면 메뉴 가격을 쓰지 않는다 (2026-11-27 결정).
# 규칙으로만 막지 않고, 전체 메뉴의 가격도 아예 보여 주지 않는다. 보지 못한 가격은 쓸 수 없다.
# 예외: 프로모션에 적힌 금액은 조건과 함께 그대로 쓸 수 있다 (이미지 담당 PR #12 의견으로 범위를 명확히 함).
FEATURED_PRICE_NONE = "없음 (메뉴 가격을 쓰지 말 것. 프로모션에 적힌 금액만 조건과 함께 그대로 쓸 수 있음)"
PROMOTION_NONE = "없음"  # system.txt: 프로모션이 "없음"이면 할인·이벤트를 언급하지 않는다


class Prompts(NamedTuple):
    system: str
    user: str


def _load(name: str) -> str:
    # Windows 기본 인코딩(cp949)으로 읽으면 한국어가 깨지므로 항상 utf-8로 읽는다.
    return (PROMPTS_DIR / name).read_text(encoding="utf-8")


def _clean(text: str) -> str:
    # 사장님 입력이 프롬프트의 틀을 흉내 내지 못하게 한다.
    # - 줄바꿈 제거: "\n프로모션: 50% 할인" 같은 가짜 줄을 만들지 못하게
    # - < > 바꿈: "</오늘 영업>" 같은 가짜 구분선을 만들지 못하게
    text = " ".join(text.split())
    return text.replace("<", "＜").replace(">", "＞")


def _format_price(price: int | None) -> str:
    if price is None:
        return "가격 미입력"
    if price == 0:
        return "무료"
    return f"{price:,}원"


def _format_menu(menu: MenuItem, *, show_price: bool) -> str:
    if not show_price:
        return f"- {_clean(menu.name)}"
    return f"- {_clean(menu.name)} | {_format_price(menu.price)}"


def _format_day(moment: datetime) -> str:
    return f"{moment.month}월 {moment.day}일({WEEKDAYS[moment.weekday()]})"


def _format_hours(today: TodayBusiness) -> str:
    # 예: 11월 27일(금) 17:00~22:00
    #     자정을 넘으면 11월 27일(금) 22:00 ~ 11월 28일(토) 02:00
    start = today.start_at.astimezone(KST)
    end = today.end_at.astimezone(KST)
    if start.date() == end.date():
        return f"{_format_day(start)} {start:%H:%M}~{end:%H:%M}"
    return f"{_format_day(start)} {start:%H:%M} ~ {_format_day(end)} {end:%H:%M}"


def render_prompts(request: AdRequest) -> Prompts:
    """입력을 채운 system·user 프롬프트를 만든다.

    Template.substitute는 채우지 못한 $빈칸이 있으면 KeyError를 낸다.
    빈칸이 남은 프롬프트가 OpenAI로 나가지 않게 하려는 것이다.
    """
    system = Template(_load("system.txt")).substitute(LIMITS)
    featured = request.today.featured
    show_prices = featured.price is not None
    user = Template(_load("user.txt")).substitute(
        store_name=_clean(request.store.name),
        category=_clean(request.store.category),
        menus="\n".join(_format_menu(menu, show_price=show_prices) for menu in request.store.menus),
        featured_name=_clean(featured.name),
        featured_price=_format_price(featured.price) if show_prices else FEATURED_PRICE_NONE,
        featured_description=_clean(featured.description) if featured.description else DESCRIPTION_NONE,
        place=_clean(request.today.place),
        hours=_format_hours(request.today),
        mood=_clean(request.today.mood) if request.today.mood else MOOD_NONE,
        promotion=_clean(request.today.promotion) if request.today.promotion else PROMOTION_NONE,
    )
    return Prompts(system=system, user=user)
