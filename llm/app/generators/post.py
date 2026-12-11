"""두 단계 흐름 2단계: 게시글·짧은 게시글·랜딩 소개 글·해시태그 (POST /post, 2026-12-11).

순서 (LLM 호출은 최대 3번)
  1. 생성 (이미지 봄): 긴 게시글 후보 3개, 해시태그 5개, 짧은 게시글, 랜딩 소개 글
  2. 코드 검사: 후보마다 check_post_caption(). 통과한 후보만 심사에 보낸다 (없으면 문제가 가장 적은 후보들)
  3. 심사 (이미지 안 봄): 후보가 1개여도 부른다(사실 심사를 빠뜨리지 않으려고). 점수로 하나를 고른다
  4. 편집 (이미지 안 봄): 심사가 짚은 문장이 있을 때만. 고친 글이 코드 검사에 걸리면 고치기 전 글을 쓴다
  5. 사실 문제: 생성의 이미지 사실 검사(fact_check)나 고른 후보의 사실 심사 탈락은 issues로 알린다.
     모델이 쓴 문제 설명 원문은 응답·로그에 넣지 않고 정해진 문장만 쓴다. 편집해도 지우지 않는다

프롬프트: prompts/post_system.txt·post_user.txt(생성), post_judge_system.txt(심사), post_edit_system.txt(편집).
실험(게시글 cx68 + 심사 judge_cx68b + 편집 edit_cx68b)과 같은 순서·같은 고르기 계산이다.
"""

import random
from dataclasses import dataclass, field
from string import Template
from typing import cast

from app.generators.ad_copy import (
    FEATURED_PRICE_NONE,
    MOOD_NONE,
    PROMOTION_NONE,
    AdGenerationError,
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
from app.generators.prompt import BRIEF_MOOD_NONE
from app.schemas import BriefItemInput, JudgeScore, PostDraft, PostEdit, PostJudgement, PostRequest
from app.validators.post import CAPTION_LENGTH, EDITED_CAPTION_LENGTH, check_post_caption, check_post_extras
from app.validators.rules import Issue

# 심사 점수로 고르는 계산 (실험 judge_cx68b와 같음)
# 심사 프롬프트: 어색한 말이 하나라도 있으면 natural 6점 이하 → 7점 이상인 후보 중에서 고른다
NATURAL_GATE = 7

JUDGE_HEAD = "아래 기획서로 쓴 게시글 후보 중 올릴 글 하나를 골라라."
EDIT_HEAD = "아래 게시글에서 심사위원이 짚은 문장만 다듬어라."
NONE = "없음"


def _lines(items: list[BriefItemInput]) -> str:
    return "\n".join(f"- {_clean(item.text)}" for item in items) or NONE


def render_post_prompts(request: PostRequest) -> StructuredPrompts:
    """입력을 채운 생성 프롬프트와 SNS 완성 이미지. 채우지 못한 $빈칸이 있으면 KeyError."""
    store, today, brief = request.store, request.today, request.brief
    featured = today.featured
    show_prices = featured.price is not None
    user = Template(_load("post_user.txt")).substitute(
        store_name=_clean(store.name),
        category=_clean(store.category),
        featured_name=_clean(featured.name),
        featured_price=_format_price(featured.price) if show_prices else FEATURED_PRICE_NONE,
        brief_product=_clean(brief.product),
        brief_unique=_lines(brief.unique_features),
        brief_owner=_lines(brief.owner_appeals),
        brief_food=_lines(brief.food_appeals),
        brief_hero=_clean(brief.hero_appeal),
        menus="\n".join(_format_menu(menu, show_price=show_prices) for menu in store.menus),
        place=_clean(today.place),
        hours=format_business_hours(today.start_at, today.end_at),
        mood=_clean(today.mood) if today.mood else MOOD_NONE,
        brief_mood=_clean(brief.mood.ko) if brief.mood.ko else BRIEF_MOOD_NONE,
        promotion=_clean(today.promotion) if today.promotion else PROMOTION_NONE,
        sns_copy=_clean(request.engine.sns_copy),
        sns_concept=_clean(request.engine.sns_concept),
    )
    return StructuredPrompts(
        system=_load("post_system.txt").rstrip("\n"),
        user=user.rstrip("\n"),
        output=PostDraft,
        image_data_url=request.image.data_url(),
    )


def _brief_section(generate_user: str) -> str:
    # 생성 user 프롬프트의 "## 기획서 …" 부분 (첫 줄 지시문과 "## SNS 광고" 아래는 뺀다). 심사·편집이 같은 기획서를 본다.
    return generate_user.split("## SNS 광고")[0].split("\n", 1)[1].strip()


def render_judge_prompts(brief_section: str, captions: dict[str, str]) -> StructuredPrompts:
    """captions: 심사에 보이는 id(c1, c2 …) → 후보 글."""
    candidates = "\n\n".join(f"### {cid}\n```\n{text.strip()}\n```" for cid, text in captions.items())
    user = f"{JUDGE_HEAD}\n\n{brief_section}\n\n## 후보\n{candidates}"
    return StructuredPrompts(system=_load("post_judge_system.txt").rstrip("\n"), user=user, output=PostJudgement)


def render_edit_prompts(brief_section: str, caption: str, score: JudgeScore) -> StructuredPrompts:
    weak = "\n".join(f'- "{point.quote}" → {point.problem}' for point in score.weak_points) or NONE
    user = f"{EDIT_HEAD}\n\n{brief_section}\n\n## 게시글\n```\n{caption.strip()}\n```\n\n## 고칠 문장\n{weak}"
    return StructuredPrompts(system=_load("post_edit_system.txt").rstrip("\n"), user=user, output=PostEdit)


def _total(score: JudgeScore) -> int:
    return score.unique + score.sensory + score.density + score.flow + score.natural + score.conversion


def pick_score(scores: list[JudgeScore]) -> JudgeScore:
    """심사 점수로 하나를 고른다.

    사실 통과 후보 중 자연스러움 7점 이상에서 합계 1등 → 없으면 자연스러움 가장 높은 후보.
    모두 사실 탈락이면 사실 문제가 가장 적은 후보.
    """
    passed = [score for score in scores if score.fact_pass]
    if not passed:
        return min(scores, key=lambda s: (len(s.fact_issues), -_total(s)))
    natural_ok = [score for score in passed if score.natural >= NATURAL_GATE]
    if natural_ok:
        return max(natural_ok, key=lambda s: (_total(s), s.natural))
    return max(passed, key=lambda s: (s.natural, _total(s)))


@dataclass
class PostResult:
    post: str
    short_post: str
    hashtags: list[str]
    landing_intro: str
    issues: list[Issue]
    calls: list[tuple[str, GenerationResult]] = field(default_factory=list)  # (단계, 호출 결과)


def generate_post(request: PostRequest, client: StructuredClient, *, rng: random.Random | None = None) -> PostResult:
    """생성 → 코드 검사 → 심사 → 편집. 어느 호출이든 실패하면 AdGenerationError를 그대로 낸다."""
    rng = rng or random.Random()
    calls: list[tuple[str, GenerationResult]] = []

    prompts = render_post_prompts(request)
    generated = generate_structured(prompts, client)
    calls.append(("generate", generated))
    draft = cast(PostDraft, generated.content)
    if not draft.candidates:
        raise AdGenerationError("invalid_output", "게시글 후보가 없습니다")
    hashtags = draft.hashtags

    # 코드 검사: 통과한 후보만, 없으면 문제가 가장 적은 후보들
    captions = [candidate.instagram_caption for candidate in draft.candidates]
    problems = [check_post_caption(request, caption, hashtags) for caption in captions]
    passed = [index for index, found in enumerate(problems) if not found]
    fewest = min(len(found) for found in problems)
    pool = passed or [index for index, found in enumerate(problems) if len(found) == fewest]

    # 심사: 후보 순서로 판단하지 않게 섞어서 c1, c2 … 로 보낸다
    edited = False
    order = pool[:]
    rng.shuffle(order)
    ids = {f"c{number}": index for number, index in enumerate(order, 1)}
    brief_section = _brief_section(prompts.user)
    judged = generate_structured(
        render_judge_prompts(brief_section, {cid: captions[index] for cid, index in ids.items()}), client
    )
    calls.append(("judge", judged))
    scores = [score for score in cast(PostJudgement, judged.content).scores if score.id in ids]
    if not scores:
        raise AdGenerationError("invalid_output", "심사 결과에 후보 id가 없습니다")
    best = pick_score(scores)
    final = captions[ids[best.id]]

    # 편집: 짚은 문장이 있을 때만. 고친 글이 코드 검사에 걸리면 고치기 전 글을 쓴다
    if best.weak_points:
        result = generate_structured(render_edit_prompts(brief_section, final, best), client)
        calls.append(("edit", result))
        caption = cast(PostEdit, result.content).caption
        if not check_post_caption(request, caption, hashtags, length=EDITED_CAPTION_LENGTH):
            final, edited = caption, True

    length = EDITED_CAPTION_LENGTH if edited else CAPTION_LENGTH
    issues = check_post_caption(request, final, hashtags, length=length)
    issues += check_post_extras(request, draft.short_post, draft.landing_intro)
    # 사실 문제 (모델 원문은 넣지 않는다. 편집은 문장만 다듬으므로 사실 탈락을 지우지 않는다)
    if any(item.strip() for item in draft.input_read.fact_check):
        issues.append(Issue("image", "image_unsupported_claim", "이미지에 입력으로 확인되지 않는 주장이 있습니다"))
    if not best.fact_pass:
        issues.append(Issue("post", "fact_check_failed", "게시글이 사실 심사를 통과하지 못했습니다"))
    return PostResult(
        post=final.strip(),
        short_post=draft.short_post.strip(),
        hashtags=hashtags,
        landing_intro=draft.landing_intro.strip(),
        issues=issues,
        calls=calls,
    )
