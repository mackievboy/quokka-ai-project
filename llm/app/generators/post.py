"""두 단계 흐름 2단계: 게시글·짧은 게시글·랜딩 소개 글·해시태그 (POST /post, 2026-12-11).

순서 (LLM 호출은 늘 3번: 생성 → 편집 → 심사)
  1. 생성 (이미지 봄): 긴 게시글 후보 3개, 해시태그 5개, 짧은 게시글, 랜딩 소개 글
  2. 코드 검사: 다섯 글마다 고칠 만한 곳(찾은 곳)을 찾는다 (validators/post_spots.py). 글을 버리지 않는다
  3. 편집 (이미지 안 봄): 다섯 글을 한 번에 보내 글마다 찾은 곳과 편집이 찾은 곳만 고친다.
     편집 결과에 어느 글이 없거나 비어 있으면 그 글은 고치기 전 글을 쓴다
  4. 심사 (이미지 안 봄): 편집한 게시글 후보를 섞은 순서로 A·B·C로 보내 후보마다 따로 점수를 받고, 점수로 하나를 고른다.
     함께 올릴 짧은 게시글·랜딩 소개 글(편집한 글)도 같은 호출에 보내 사실 심사만 받는다 (judge_s17, #80 Backend 리뷰)
  5. 경고(issues): 고른 게시글·편집한 짧은 게시글·랜딩 소개 글의 코드 검사(validators/post.py),
     생성의 이미지 사실 검사(fact_check), 고른 후보·짧은 게시글·랜딩 소개 글의 사실 심사 탈락 또는 심사 결과 없음.
     사실 통과는 fact_pass가 true이고 fact_issues가 비어 있을 때만이다(둘이 어긋나면 탈락으로 본다).
     모델이 쓴 문제 설명 원문은 응답·로그에 넣지 않고 정해진 문장만 쓴다

프롬프트: prompts/post_system.txt·post_user.txt(생성, 실험 s20), post_edit_system.txt(편집, 실험 s24p),
post_judge_system.txt(심사, judge_s16 + 함께 올릴 글 사실 심사 = judge_s17, 먹는 동작 기준을 편집에 맞춤 = judge_s18).
생성 입력에는 기획서(v6z6)의 먹는 법(중심 매력 다음 줄)과 사장님 이야기(## 사장님 이야기)가 들어간다.
편집·심사는 같은 기획서와 사장님 이야기를 본다. 고르는 계산은 실험(run_judge_s10.new_pick)과 같다.
"""
import logging
import random
import re
from collections import Counter
from contextlib import contextmanager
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
from app.schemas import (
    BriefItemInput,
    JudgeExtraFact,
    JudgeScore,
    PostDraft,
    PostEditBatch,
    PostJudgement,
    PostRequest,
)
from app.validators.post import CAPTION_LENGTH, EDITED_CAPTION_LENGTH, check_post_caption, check_post_extras
from app.validators.post_spots import (
    Spot,
    find_caption_spots,
    find_landing_spots,
    find_short_spots,
    spots_text,
)
from app.validators.rules import Issue

# 심사 점수로 고르는 계산 (실험 run_judge_s10.new_pick과 같음)
# 심사 프롬프트: 걸리는 곳이 있으면 connect·natural을 6점 이하로 준다 → 둘 다 7점 이상인 후보 중에서 고른다
GATE = 7
SCORE_KEYS = ("connect", "opening", "concrete", "unity", "taste", "natural")

JUDGE_HEAD = "아래 기획서와 사장님 이야기로 쓴 게시글 후보 중 올릴 글 하나를 골라라. 함께 올릴 글은 사실을 확인하라."
JUDGE_LABELS = "ABC"  # 심사에 보이는 후보 이름 (섞은 순서로 붙인다)
# 함께 올릴 글: 심사에 보이는 이름 → (제목, 응답 칸 이름). 사실 심사만 받는다
JUDGE_EXTRAS = {"short": ("짧은 게시글", "short_post"), "landing": ("랜딩페이지 소개 글", "landing_intro")}
EDIT_HEAD = "아래 게시글 {count}개, 짧은 게시글, 랜딩페이지 소개 글에서 글마다 고칠 곳만 고쳐라."
EDIT_TITLE = {"short": "짧은 게시글", "landing": "랜딩페이지 소개 글"}  # 그 밖(c1, c2 …)은 "게시글"
NONE = "없음"
# 먹는 법 줄 끝에 근거를 밝힌다 (실험 s20과 같은 말)
HOW_TO_EAT_NOTE = {
    "묘사": "사장님 말",
    "음식 이해": "음식 이해: 이 음식의 일반적인 먹는 법이고, 이 가게 사장님의 추천은 아니다",
}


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
        brief_how_to_eat=(
            f"\n먹는 법: {_clean(brief.how_to_eat.text)} ({HOW_TO_EAT_NOTE[brief.how_to_eat.basis]})"
            if brief.how_to_eat
            else ""
        ),
        owner_notes="\n".join(f"- {note.kind}: {_clean(note.text)}" for note in brief.owner_notes) or NONE,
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


def render_judge_prompts(brief_section: str, captions: dict[str, str], extras: dict[str, str]) -> StructuredPrompts:
    """captions: 심사에 보이는 이름(A, B …) → 편집한 후보 글. extras: short·landing → 함께 올릴 글(사실 심사만)."""
    candidates = "\n\n".join(f"### {label}\n```\n{text.strip()}\n```" for label, text in captions.items())
    together = "\n\n".join(
        f"### {eid} ({JUDGE_EXTRAS[eid][0]})\n```\n{text.strip()}\n```" for eid, text in extras.items()
    )
    user = f"{JUDGE_HEAD}\n\n{brief_section}\n\n## 후보\n{candidates}\n\n## 함께 올릴 글\n{together}"
    return StructuredPrompts(system=_load("post_judge_system.txt").rstrip("\n"), user=user, output=PostJudgement)


@dataclass
class EditJob:
    id: str  # c1, c2, c3, short, landing
    text: str  # 생성한 글
    spots: list[Spot]  # 코드가 찾은 곳


def edit_jobs(request: PostRequest, draft: PostDraft) -> list[EditJob]:
    """게시글 후보(생성 순서대로 c1, c2, c3) + 짧은 게시글 + 랜딩 소개 글. 다섯 글 모두 편집에 보낸다.

    후보가 3개보다 많으면 앞의 3개만 쓴다 (프롬프트는 3개를 쓰게 한다).
    """
    jobs = [
        EditJob(f"c{number}", candidate.instagram_caption, find_caption_spots(request, candidate.instagram_caption))
        for number, candidate in enumerate(draft.candidates[: len(JUDGE_LABELS)], 1)
    ]
    jobs.append(EditJob("short", draft.short_post, find_short_spots(request, draft.short_post)))
    jobs.append(EditJob("landing", draft.landing_intro, find_landing_spots(request, draft.landing_intro)))
    return jobs


def render_edit_prompts(brief_section: str, jobs: list[EditJob]) -> StructuredPrompts:
    count = sum(job.id not in EDIT_TITLE for job in jobs)
    parts = [
        f"## {EDIT_TITLE.get(job.id, '게시글')} {job.id}\n```\n{job.text.strip()}\n```\n\n"
        f"## 코드가 찾은 곳 ({job.id})\n{spots_text(job.spots)}"
        for job in jobs
    ]
    user = f"{EDIT_HEAD.format(count=count)}\n\n{brief_section}\n\n" + "\n\n".join(parts)
    return StructuredPrompts(system=_load("post_edit_system.txt").rstrip("\n"), user=user, output=PostEditBatch)


def fact_ok(passed: bool, problems: list[str]) -> bool:
    """사실 심사 통과: 통과 표시가 true이고 문제 목록이 비어 있을 때만.

    둘이 어긋나면(통과인데 문제를 적음) 모순된 출력이라 안전한 쪽(탈락)으로 본다 (#80 Backend 리뷰).
    """
    return passed and not any(item.strip() for item in problems)


def _total(score: JudgeScore) -> int:
    return sum(getattr(score, key) for key in SCORE_KEYS)


def pick_score(scores: list[JudgeScore]) -> JudgeScore:
    """심사 점수로 하나를 고른다 (실험 new_pick).

    사실 통과 후보(fact_ok, 모두 탈락이면 모든 후보) 중 connect·natural 둘 다 7점 이상에서 합계 1등(같으면 connect)
    → 없으면 connect+natural 1등(같으면 합계).
    """
    passed = [score for score in scores if fact_ok(score.fact_pass, score.fact_issues)] or scores
    gate_ok = [score for score in passed if score.connect >= GATE and score.natural >= GATE]
    if gate_ok:
        return max(gate_ok, key=lambda s: (_total(s), s.connect))
    return max(passed, key=lambda s: (s.connect + s.natural, _total(s)))


def _extra_fact_issues(extras: list[JudgeExtraFact]) -> list[Issue]:
    """짧은 게시글·랜딩 소개 글의 사실 심사 결과를 경고로. 결과가 없거나 같은 이름이 여러 번이면 검사 못 함으로 본다."""
    issues: list[Issue] = []
    for eid, (title, field_name) in JUDGE_EXTRAS.items():
        found = [extra for extra in extras if extra.id == eid]
        if len(found) != 1:
            issues.append(Issue(field_name, "fact_unchecked", f"{title}의 사실 심사 결과가 없습니다"))
        elif not fact_ok(found[0].fact_pass, found[0].fact_issues):
            issues.append(Issue(field_name, "fact_check_failed", f"{title}이 사실 심사를 통과하지 못했습니다"))
    return issues


@dataclass
class PostResult:
    post: str
    short_post: str
    hashtags: list[str]
    landing_intro: str
    issues: list[Issue]
    calls: list[tuple[str, GenerationResult]] = field(default_factory=list)  # (단계, 호출 결과)


@contextmanager
def _post_step(stage: str):
    try:
        yield
    except AdGenerationError as error:
        # 예외 원문·출력·인증 정보는 남기지 않는다. 공급자 헤더도 형식을 제한한다.
        request_id = error.request_id or ""
        logging.getLogger(__name__).warning(
            "post_failed stage=%s kind=%s reason=%s request_id=%s",
            stage, error.kind, error.reason,
            request_id if re.fullmatch(r"req_[a-zA-Z0-9_-]{1,100}", request_id) else "-",
        )
        raise


def generate_post(request: PostRequest, client: StructuredClient, *, rng: random.Random | None = None) -> PostResult:
    """생성 → 찾은 곳 → 편집(다섯 글 한 번에) → 심사 → 고르기. 어느 호출이든 실패하면 AdGenerationError를 그대로 낸다."""
    rng = rng or random.Random()
    calls: list[tuple[str, GenerationResult]] = []

    prompts = render_post_prompts(request)
    with _post_step("generate"):
        generated = generate_structured(prompts, client)
        calls.append(("generate", generated))
        draft = cast(PostDraft, generated.content)
        if not draft.candidates:
            raise AdGenerationError("invalid_output", "게시글 후보가 없습니다",
                                    reason="no_candidates", request_id=generated.request_id)
    hashtags = draft.hashtags

    # 편집: 다섯 글을 한 번에. 결과에 없거나 빈 글은 고치기 전 글을 쓴다
    brief_section = _brief_section(prompts.user)
    jobs = edit_jobs(request, draft)
    with _post_step("edit"):
        edit_result = generate_structured(render_edit_prompts(brief_section, jobs), client)
    calls.append(("edit", edit_result))
    returned = {item.id: item.caption for item in cast(PostEditBatch, edit_result.content).edits}
    texts: dict[str, str] = {}
    edited: set[str] = set()
    for job in jobs:
        caption = returned.get(job.id, "")
        if caption.strip():
            texts[job.id] = caption
            edited.add(job.id)
        else:
            texts[job.id] = job.text
    candidate_ids = [job.id for job in jobs if job.id not in EDIT_TITLE]

    # 심사: 후보 순서로 판단하지 않게 섞어서 A, B, C로 보낸다
    order = candidate_ids[:]
    rng.shuffle(order)
    labels = dict(zip(JUDGE_LABELS, order))
    with _post_step("judge"):
        judged = generate_structured(
            render_judge_prompts(
                brief_section,
                {label: texts[cid] for label, cid in labels.items()},
                {eid: texts[eid] for eid in JUDGE_EXTRAS},
            ),
            client,
        )
        calls.append(("judge", judged))
        judgement = cast(PostJudgement, judged.content)
        # 중복 판정이나 모르는 이름은 선택에서 제외한다 (#80 Backend 리뷰).
        counts = Counter(score.id for score in judgement.scores)
        scores = [score for score in judgement.scores if score.id in labels and counts[score.id] == 1]
        if not scores:
            raise AdGenerationError("invalid_output", "심사 결과에 후보마다 한 번씩인 판정이 없습니다",
                                    reason="no_unique_scores", request_id=judged.request_id)
    best = pick_score(scores)
    chosen = labels[best.id]
    final = texts[chosen]

    length = EDITED_CAPTION_LENGTH if chosen in edited else CAPTION_LENGTH
    issues = check_post_caption(request, final, hashtags, length=length)
    issues += check_post_extras(request, texts["short"], texts["landing"])
    # 사실 문제 (모델 원문은 넣지 않는다. 편집은 문장만 다듬으므로 사실 탈락을 지우지 않는다)
    if any(item.strip() for item in draft.input_read.fact_check):
        issues.append(Issue("image", "image_unsupported_claim", "이미지에 입력으로 확인되지 않는 주장이 있습니다"))
    if not fact_ok(best.fact_pass, best.fact_issues):
        issues.append(Issue("post", "fact_check_failed", "게시글이 사실 심사를 통과하지 못했습니다"))
    issues += _extra_fact_issues(judgement.extras)
    return PostResult(
        post=final.strip(),
        short_post=texts["short"].strip(),
        hashtags=hashtags,
        landing_intro=texts["landing"].strip(),
        issues=issues,
        calls=calls,
    )
