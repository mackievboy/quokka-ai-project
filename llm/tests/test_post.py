"""두 단계 흐름 2단계 (게시글, POST /post) 확인. 실제 OpenAI는 부르지 않는다.

1. 입력 검사 (이미지, 다시 들어오는 기획서)
2. 프롬프트 (생성·심사·편집)
3. 코드 검사
4. 고르기 계산
5. 생성 → 찾은 곳 → 편집(다섯 글 한 번에) → 심사 → 고르기 흐름
API는 test_post_api.py
"""

import base64
import random

import pytest
from pydantic import ValidationError

from app.generators.ad_copy import AdGenerationError
from app.generators.post import (
    JUDGE_HEAD,
    EditJob,
    _brief_section,
    edit_jobs,
    generate_post,
    pick_score,
    render_edit_prompts,
    render_judge_prompts,
    render_post_prompts,
)
from app.schemas import JudgeScore, PostDraft, PostEditBatch, PostJudgement, PostRequest
from app.validators.post import check_post_caption, check_post_extras
from tests.fakes import ScriptedStructuredClient
from tests.post_samples import (
    GOOD_CAPTION,
    HASHTAGS,
    IMAGE,
    LANDING,
    POST_REQUEST,
    SHORT_POST,
    draft_text,
    edit_text,
    extra,
    judge_text,
    post_data,
    score,
)


def codes(issues) -> list[tuple[str, str]]:
    return [(issue.field, issue.code) for issue in issues]


# 1. 입력 검사

@pytest.mark.parametrize(("image", "why"), [
    ({"media_type": "image/jpeg", "data": IMAGE["data"]}, "media_type과 실제 형식이 다름"),
    ({"media_type": "image/png", "data": base64.b64encode(b"GIF89a....").decode()}, "jpeg·png·webp가 아님"),
    ({"media_type": "image/png", "data": "이건 base64가 아님"}, "base64가 아님"),
    ({"media_type": "image/gif", "data": IMAGE["data"]}, "받지 않는 media_type"),
    ({"url": "https://example.com/a.png"}, "URL은 받지 않음"),
])
def test_이미지가_잘못되면_거부(image, why):
    with pytest.raises(ValidationError):
        PostRequest.model_validate(post_data(image=image))


def test_기획서는_전체를_받고_쓰는_칸만_남김():
    request = PostRequest.model_validate(post_data())
    assert set(type(request.brief).model_fields) == {
        "product", "unique_features", "owner_appeals", "food_appeals", "hero_appeal", "mood",
        "how_to_eat", "owner_notes",
    }
    assert request.brief.hero_appeal == POST_REQUEST.brief.hero_appeal


def test_v6w_기획서도_받음():
    # 먹는 법·사장님 이야기가 없는 예전 기획서는 "없음"으로 본다
    data = post_data()
    data["brief"].pop("how_to_eat")
    data["brief"].pop("owner_notes")
    request = PostRequest.model_validate(data)
    assert request.brief.how_to_eat is None and request.brief.owner_notes == []


@pytest.mark.parametrize("change", [
    lambda b: b.update(product="가" * 301),
    lambda b: b.update(hero_appeal=""),
    lambda b: b.update(owner_appeals=[{"text": "가", "basis": "묘사"}] * 6),
    lambda b: b["mood"].update(ko="가" * 81),
    lambda b: b.pop("hero_appeal"),
    lambda b: b.update(owner_notes=[{"kind": "가격", "text": "6천원"}]),
    lambda b: b.update(owner_notes=[{"kind": "숫자", "text": "가"}] * 11),
    lambda b: b.update(how_to_eat={"text": "치즈를 감아 먹는다.", "basis": "메뉴판"}),
])
def test_다시_들어온_기획서도_길이_개수를_검사(change):
    data = post_data()
    change(data["brief"])
    with pytest.raises(ValidationError):
        PostRequest.model_validate(data)


def test_엔진_결과_길이_검사():
    with pytest.raises(ValidationError):
        PostRequest.model_validate(post_data(engine={"sns_copy": "가" * 51, "sns_concept": "장면"}))


# 2. 프롬프트

def test_생성_프롬프트에_넣는_것():
    prompts = render_post_prompts(POST_REQUEST)
    assert prompts.output is PostDraft
    assert prompts.image_data_url == f"data:image/png;base64,{IMAGE['data']}"
    brief = POST_REQUEST.brief
    for text in (f"중심 매력: {brief.hero_appeal}", f"맛에서 나온 느낌: {brief.mood.ko}", f"제품: {brief.product}",
                 "큰 글자: 매운맛을 감싸는 치즈", "장소: 망원한강공원 주차장 입구", "프로모션: 6시 전 방문 시 음료 1잔 무료",
                 "- 쌀떡의 말랑하고 쫄깃한 식감"):
        assert text in prompts.user
    assert "$" not in prompts.user


def test_먹는_법은_중심_매력_다음_줄에_근거와_함께():
    user = render_post_prompts(POST_REQUEST).user
    hero = POST_REQUEST.brief.hero_appeal
    assert (f"중심 매력: {hero}\n먹는 법: 떡에 늘어난 치즈를 감아 함께 먹는다. "
            "(음식 이해: 이 음식의 일반적인 먹는 법이고, 이 가게 사장님의 추천은 아니다)\n전체 메뉴:") in user
    data = post_data()
    data["brief"]["how_to_eat"] = {"text": "떡에 치즈를 감아 드세요.", "basis": "묘사"}
    assert "먹는 법: 떡에 치즈를 감아 드세요. (사장님 말)" in render_post_prompts(PostRequest.model_validate(data)).user
    data["brief"]["how_to_eat"] = None
    user = render_post_prompts(PostRequest.model_validate(data)).user
    assert "먹는 법" not in user and f"중심 매력: {hero}\n전체 메뉴:" in user


def test_사장님_이야기():
    user = render_post_prompts(POST_REQUEST).user
    assert "## 사장님 이야기 (사장님이 쓴 말)\n없음\n\n## SNS 광고" in user
    data = post_data()
    data["brief"]["owner_notes"] = [
        {"kind": "먹는 때", "text": "추운 날 저녁에\n많이 찾으세요."},
        {"kind": "손님 반응", "text": "치즈 추가해 달라는 분이 많아요."},
    ]
    user = render_post_prompts(PostRequest.model_validate(data)).user
    assert ("## 사장님 이야기 (사장님이 쓴 말)\n- 먹는 때: 추운 날 저녁에 많이 찾으세요.\n"
            "- 손님 반응: 치즈 추가해 달라는 분이 많아요.\n\n## SNS 광고") in user
    # 심사·편집도 사장님 이야기를 본다
    assert "## 사장님 이야기" in _brief_section(user)


def test_기획서_분위기가_null이면_입력_없음():
    data = post_data()
    data["brief"]["mood"] = {"input": None, "ko": None, "en": None}
    request = PostRequest.model_validate(data)
    assert request.brief.mood.ko is None
    assert "맛에서 나온 느낌: 입력 없음" in render_post_prompts(request).user


def test_사실은_지금_입력에서_가져옴():
    # 기획서를 만든 뒤 장소가 바뀌어도 지금 입력의 장소를 쓴다
    data = post_data()
    data["today"] = dict(data["today"], place="합정역 앞")
    user = render_post_prompts(PostRequest.model_validate(data)).user
    assert "장소: 합정역 앞" in user and "망원한강공원" not in user


def test_편집은_다섯_글과_찾은_곳을_한_번에_봄():
    section = _brief_section(render_post_prompts(POST_REQUEST).user)
    assert section.startswith("## 기획서") and "## SNS 광고" not in section
    jobs = [EditJob("c1", "글 하나", []), EditJob("c2", "글 둘", []), EditJob("c3", "글 셋", []),
            EditJob("short", "짧은 글", []), EditJob("landing", "랜딩 글", [{"sentence": "랜딩 글", "word": "글", "how": "고친다."}])]
    edit = render_edit_prompts(section, jobs)
    assert edit.output is PostEditBatch and edit.image_data_url is None
    assert edit.user == (
        f"아래 게시글 3개, 짧은 게시글, 랜딩페이지 소개 글에서 글마다 고칠 곳만 고쳐라.\n\n{section}\n\n"
        "## 게시글 c1\n```\n글 하나\n```\n\n## 코드가 찾은 곳 (c1)\n없음\n\n"
        "## 게시글 c2\n```\n글 둘\n```\n\n## 코드가 찾은 곳 (c2)\n없음\n\n"
        "## 게시글 c3\n```\n글 셋\n```\n\n## 코드가 찾은 곳 (c3)\n없음\n\n"
        "## 짧은 게시글 short\n```\n짧은 글\n```\n\n## 코드가 찾은 곳 (short)\n없음\n\n"
        "## 랜딩페이지 소개 글 landing\n```\n랜딩 글\n```\n\n"
        '## 코드가 찾은 곳 (landing)\n- "랜딩 글" → 찾은 말: 글 / 이렇게 쓴다: 고친다.'
    )


def test_편집에_보내는_글은_생성_순서대로_c1_c2_c3_short_landing():
    draft = PostDraft.model_validate_json(draft_text(["하나", "맛을 짐작해 보면 맛있겠어요.", "셋", "넷"]))
    jobs = edit_jobs(POST_REQUEST, draft)
    assert [(job.id, job.text) for job in jobs] == [
        ("c1", "하나"), ("c2", "맛을 짐작해 보면 맛있겠어요."), ("c3", "셋"), ("short", SHORT_POST), ("landing", LANDING)]
    assert jobs[1].spots and not jobs[0].spots  # 후보가 4개여도 앞의 3개만, 찾은 곳은 글마다


def test_심사는_A_B_C로_후보를_봄():
    section = _brief_section(render_post_prompts(POST_REQUEST).user)
    judge = render_judge_prompts(section, {"A": "글 하나", "B": "글 둘"}, {"short": "짧은 글", "landing": "랜딩 글"})
    assert judge.output is PostJudgement and judge.image_data_url is None
    assert judge.user == (
        f"{JUDGE_HEAD}\n\n{section}\n\n## 후보\n### A\n```\n글 하나\n```\n\n### B\n```\n글 둘\n```"
        "\n\n## 함께 올릴 글\n### short (짧은 게시글)\n```\n짧은 글\n```\n\n### landing (랜딩페이지 소개 글)\n```\n랜딩 글\n```"
    )
    assert JUDGE_HEAD == "아래 기획서와 사장님 이야기로 쓴 게시글 후보 중 올릴 글 하나를 골라라. 함께 올릴 글은 사실을 확인하라."


# 3. 코드 검사

def test_예시_글은_통과():
    assert check_post_caption(POST_REQUEST, GOOD_CAPTION, HASHTAGS) == []
    assert check_post_extras(POST_REQUEST, SHORT_POST, LANDING) == []


@pytest.mark.parametrize(("caption", "code"), [
    (GOOD_CAPTION.replace("🔥", "") + " 오늘", "day_word"),
    (GOOD_CAPTION + " 6,000원", "price_in_body"),
    (GOOD_CAPTION.replace("천천히", "어묵이랑 천천히"), "other_menu"),
    (GOOD_CAPTION.replace("🧀", "").replace("🔥", ""), "emoji_count"),
    (GOOD_CAPTION.replace("떡볶이 같이 먹을 친구를 태그해 주세요 🙌", "기다릴게요 🙌"), "no_friend_line"),
    (GOOD_CAPTION.replace("좋아요", "좋더라고요"), "banned_phrase"),
    (GOOD_CAPTION[:150], "length"),
])
def test_긴_게시글_코드_검사(caption, code):
    assert code in [c for _, c in codes(check_post_caption(POST_REQUEST, caption, HASHTAGS))]


def _other_menu_codes(featured: str, menus: list[str], caption: str) -> list[str]:
    data = POST_REQUEST.model_dump(mode="json")
    data["today"]["featured"]["name"] = featured
    data["store"]["menus"] = [{"name": name, "price": 6000} for name in menus]
    issues = check_post_caption(PostRequest.model_validate(data), caption, HASHTAGS)
    return [f"{field}:{code}" for field, code in codes(issues) if code == "other_menu"]


def test_다른_메뉴_광고_이름에_꾸밈말을_붙여도_안_걸림():
    # 광고 이름 "치즈 불닭 떡볶이", 메뉴판 이름 "떡볶이": 메뉴판 이름이 광고 이름 안에 있으면 같은 메뉴로 본다
    assert _other_menu_codes("치즈 불닭 떡볶이", ["떡볶이", "어묵"], GOOD_CAPTION) == []


def test_다른_메뉴_묶어서_광고한_메뉴는_안_걸림():
    # 광고 이름 "떡볶이"로 "로제 떡볶이"·"치즈 불닭 떡볶이"를 묶어 광고 (입력 규칙에서 허용하는 묶음 광고)
    caption = GOOD_CAPTION.replace("천천히", "로제 떡볶이도 천천히")
    assert _other_menu_codes("떡볶이", ["치즈 불닭 떡볶이", "로제 떡볶이", "어묵"], caption) == []


def test_다른_메뉴_이름이_겹치지_않으면_그대로_걸림():
    caption = GOOD_CAPTION.replace("천천히", "어묵이랑 천천히")
    assert _other_menu_codes("치즈 불닭 떡볶이", ["떡볶이", "어묵"], caption) == ["post:other_menu"]


@pytest.mark.parametrize("featured", ["麻辣湯", "たこ焼き", "!!!"])
def test_다른_메뉴_광고_이름이_비교에서_비어도_그대로_걸림(featured):
    # 한글·영문·숫자가 없는 광고 이름은 비교용으로 비지만, 다른 메뉴 검사를 끄면 안 된다 (#87 리뷰)
    caption = GOOD_CAPTION.replace("천천히", "어묵이랑 천천히")
    assert _other_menu_codes(featured, ["어묵"], caption) == ["post:other_menu"]


def test_다른_메뉴_한계_광고_이름을_품은_다른_메뉴는_못_잡음():
    # 받아들인 한계: 광고 "떡볶이"일 때 메뉴판의 "떡볶이 세트"는 묶음과 구별하지 못해 경고하지 않는다
    caption = GOOD_CAPTION.replace("천천히", "떡볶이 세트로 천천히")
    assert _other_menu_codes("떡볶이", ["떡볶이 세트", "어묵"], caption) == []


def test_긴_게시글은_가게_이름_장소를_써도_됨():
    # 게시글 s20은 권유 안에 장소 이름을 넣고, 편집 s23은 가게를 가게 이름으로도 부른다
    caption = GOOD_CAPTION.replace("천천히", "망원한강공원 주차장 입구 꿀떡트럭에서 천천히")
    assert "store_or_place_in_body" not in [c for _, c in codes(check_post_caption(POST_REQUEST, caption, HASHTAGS))]


@pytest.mark.parametrize(("tags", "code"), [
    (HASHTAGS[:4], "hashtag_too_few"),
    ([*HASHTAGS, "#분식"], "hashtag_too_many"),
    ([*HASHTAGS[:4], HASHTAGS[3]], "hashtag_duplicate"),
    (["#맛집", *HASHTAGS[1:]], "store_tag_missing"),
    ([HASHTAGS[0], "#합정", *HASHTAGS[2:]], "place_tag_missing"),
    ([*HASHTAGS[:4], "#7번출구"], "hashtag_detail_place"),
])
def test_해시태그_검사(tags, code):
    assert code in [c for _, c in codes(check_post_caption(POST_REQUEST, GOOD_CAPTION, tags))]


def test_빈_게시글은_empty():
    assert ("post", "empty") in codes(check_post_caption(POST_REQUEST, "  ", HASHTAGS))


def test_해시태그_5개_중복_없으면_개수_문제_없음():
    found = [c for _, c in codes(check_post_caption(POST_REQUEST, GOOD_CAPTION, HASHTAGS))]
    assert not {"hashtag_too_few", "hashtag_too_many", "hashtag_duplicate"} & set(found)


@pytest.mark.parametrize(("short", "landing", "expected"), [
    ("가" * 81, LANDING, ("short_post", "too_long")),
    ("맛있어요 🧀🔥", LANDING, ("short_post", "emoji_max")),
    ("맛있어요 #떡볶이", LANDING, ("short_post", "tag_in_body")),
    ("꿀떡트럭 떡볶이예요", LANDING, ("short_post", "store_or_place_in_body")),
    ("최고의 떡볶이예요", LANDING, ("short_post", "exaggeration")),
    ("오늘만 할인해요", LANDING, ("short_post", "unsupported_promotion")),
    (SHORT_POST, "한 문장뿐이에요.", ("landing_intro", "sentence_count")),
    (SHORT_POST, "가" * 121 + ". 끝이에요.", ("landing_intro", "too_long")),
    (SHORT_POST, " ", ("landing_intro", "empty")),
])
def test_짧은_게시글_랜딩_검사(short, landing, expected):
    assert expected in codes(check_post_extras(POST_REQUEST, short, landing))


def test_프로모션에_있는_말은_허용():
    assert check_post_extras(POST_REQUEST, "6시 전에 오면 음료가 무료예요", LANDING) == []


# 4. 고르기 계산

def _scores(*items: dict) -> list[JudgeScore]:
    return [JudgeScore.model_validate(item) for item in items]


def test_문장_잇기_말_둘_다_7점_이상_중_합계_1등():
    picked = pick_score(_scores(score("A", connect=9, natural=9, total_rest=5), score("B", connect=7, natural=7, total_rest=9),
                                score("C", connect=6, natural=10, total_rest=10)))
    assert picked.id == "B"


def test_합계가_같으면_문장_잇기가_높은_후보():
    assert pick_score(_scores(score("A", connect=7, natural=9), score("B", connect=9, natural=7))).id == "B"


def test_7점_이상이_없으면_문장_잇기_더하기_말_1등_같으면_합계():
    assert pick_score(_scores(score("A", connect=6, natural=10, total_rest=1), score("B", connect=8, natural=6))).id == "A"
    assert pick_score(_scores(score("A", connect=6, natural=6, total_rest=5), score("B", connect=6, natural=6, total_rest=9))).id == "B"


def test_통과_표시와_사실_문제가_어긋나면_탈락으로_봄():
    # #80 Backend 리뷰: fact_pass=true인데 fact_issues가 있으면 모순 → 탈락 쪽으로
    picked = pick_score(_scores(score("A", issues=["근거 없는 인증"], total_rest=10), score("B")))
    assert picked.id == "B"
    assert pick_score(_scores(score("A", issues=[" ", ""], total_rest=10), score("B"))).id == "A"  # 빈 글자만이면 문제 없음


def test_사실_탈락은_빼고_모두_탈락이면_모두에서_고름():
    assert pick_score(_scores(score("A", fact_pass=False, total_rest=10), score("B"))).id == "B"
    picked = pick_score(_scores(score("A", fact_pass=False, issues=["a"], total_rest=5), score("B", fact_pass=False, issues=["a", "b"])))
    assert picked.id == "B"  # 모두 탈락이면 사실 문제 수는 보지 않고 점수로 (실험 new_pick)


# 5. 흐름

CAPTIONS = [GOOD_CAPTION.replace("계속", word) for word in ("하나", "둘", "셋")]
EDITED = {f"c{n}": caption.replace("손이 가요", "먹게 돼요") for n, caption in enumerate(CAPTIONS, 1)}
EDITED_SHORT = "매운 불닭 양념에 고소한 치즈가 더해져요 🧀"
EDITED_LANDING = "매콤한 양념에 치즈가 부드럽게 더해져요. 저녁 산책길에 들르기 좋아요."


class _NoShuffle(random.Random):
    def shuffle(self, x) -> None:  # 심사에 c1, c2, c3 순서 그대로 A, B, C
        pass


def _all_edited() -> str:
    return edit_text({**EDITED, "short": EDITED_SHORT, "landing": EDITED_LANDING})


def test_생성_편집_심사_차례로_부르고_편집한_글을_돌려줌():
    client = ScriptedStructuredClient([
        draft_text(CAPTIONS),
        _all_edited(),
        judge_text([score("A", total_rest=5), score("B", total_rest=9), score("C", total_rest=6)]),
    ])
    result = generate_post(POST_REQUEST, client, rng=_NoShuffle())
    assert [step for step, _ in result.calls] == ["generate", "edit", "judge"]
    assert result.post == EDITED["c2"].strip()
    assert (result.hashtags, result.short_post, result.landing_intro) == (HASHTAGS, EDITED_SHORT, EDITED_LANDING)
    assert result.issues == []
    generate, edit, judge = client.calls
    assert generate.image_data_url is not None and edit.image_data_url is None and judge.image_data_url is None
    # 편집은 생성한 다섯 글을, 심사는 편집한 후보만 본다
    for text in (*CAPTIONS, SHORT_POST, LANDING):
        assert text in edit.user
    assert all(text in judge.user for text in EDITED.values()) and all(text not in judge.user for text in CAPTIONS)
    # 짧은 게시글·랜딩 소개 글은 편집한 글을 '함께 올릴 글'로 본다 (사실 심사만)
    together = judge.user.split("## 함께 올릴 글", 1)[1]
    assert EDITED_SHORT in together and EDITED_LANDING in together
    assert SHORT_POST not in judge.user and LANDING not in judge.user


def test_심사는_섞인_순서로_A_B_C를_붙임():
    client = ScriptedStructuredClient([
        draft_text(CAPTIONS), _all_edited(), judge_text([score("A", total_rest=9), score("B"), score("C")]),
    ])
    order = ["c1", "c2", "c3"]
    random.Random(7).shuffle(order)
    result = generate_post(POST_REQUEST, client, rng=random.Random(7))
    judge_user = client.calls[2].user
    positions = [judge_user.index(f"### {label}\n```\n{EDITED[cid].strip()}") for label, cid in zip("ABC", order)]
    assert positions == sorted(positions)
    assert result.post == EDITED[order[0]].strip()  # 심사의 A = 섞은 순서의 첫 후보


def test_편집_결과에_없거나_빈_글은_고치기_전_글():
    client = ScriptedStructuredClient([
        draft_text(CAPTIONS),
        edit_text({"c1": EDITED["c1"], "c2": "  ", "short": ""}),
        judge_text([score("A", total_rest=1), score("B", total_rest=9), score("C", total_rest=1)]),
    ])
    result = generate_post(POST_REQUEST, client, rng=_NoShuffle())
    assert result.post == CAPTIONS[1].strip()
    assert (result.short_post, result.landing_intro) == (SHORT_POST, LANDING)
    assert EDITED["c1"] in client.calls[2].user and CAPTIONS[2] in client.calls[2].user


def test_편집한_글은_150자부터_고치지_않은_글은_200자부터():
    short_caption = "가" * 160 + " 🧀🔥\n\n본문 둘이에요.\n\n친구를 태그해 주세요 🙌"
    for edit, expect_length in ((edit_text({"c1": short_caption}), False), (edit_text({}), True)):
        client = ScriptedStructuredClient([
            draft_text([short_caption] * 3), edit, judge_text([score("A", total_rest=9), score("B"), score("C")]),
        ])
        result = generate_post(POST_REQUEST, client, rng=_NoShuffle())
        assert (("post", "length") in codes(result.issues)) is expect_length


def test_편집한_글의_문제는_되돌리지_않고_알림():
    edited = EDITED["c1"] + " 6,000원"
    client = ScriptedStructuredClient([
        draft_text(CAPTIONS),
        edit_text({"c1": edited, "short": "꿀떡트럭 떡볶이예요"}),
        judge_text([score("A", total_rest=9), score("B"), score("C")]),
    ])
    result = generate_post(POST_REQUEST, client, rng=_NoShuffle())
    assert result.post == edited.strip() and result.short_post == "꿀떡트럭 떡볶이예요"
    assert {("post", "price_in_body"), ("short_post", "store_or_place_in_body")} <= set(codes(result.issues))


def test_후보가_하나여도_편집과_사실_심사를_함():
    client = ScriptedStructuredClient([draft_text([GOOD_CAPTION]), edit_text({}), judge_text([score("A")])])
    result = generate_post(POST_REQUEST, client)
    assert [step for step, _ in result.calls] == ["generate", "edit", "judge"]
    assert "아래 게시글 1개," in client.calls[1].user and "### B" not in client.calls[2].user
    assert result.post == GOOD_CAPTION.strip() and result.issues == []


def test_고른_후보가_사실_탈락이면_알림():
    client = ScriptedStructuredClient([
        draft_text(CAPTIONS), _all_edited(),
        judge_text([score("A", fact_pass=False, issues=["없는 재료"]), score("B", fact_pass=False), score("C", fact_pass=False)]),
    ])
    result = generate_post(POST_REQUEST, client, rng=_NoShuffle())
    assert codes(result.issues) == [("post", "fact_check_failed")]
    assert all("없는 재료" not in issue.message for issue in result.issues)


def test_이미지_사실_검사에_문제가_있으면_알림():
    read = {"lettering": [], "appeals": [], "fact_check": ["간판에 없는 할인 문구"]}
    client = ScriptedStructuredClient([
        draft_text(CAPTIONS, input_read=read), _all_edited(), judge_text([score("A"), score("B"), score("C")]),
    ])
    result = generate_post(POST_REQUEST, client, rng=_NoShuffle())
    assert codes(result.issues) == [("image", "image_unsupported_claim")]
    assert all("할인" not in issue.message for issue in result.issues)


def test_이미지_사실_검사가_빈_문자열뿐이면_문제없음():
    read = {"lettering": [], "appeals": [], "fact_check": ["", " "]}
    client = ScriptedStructuredClient([draft_text(CAPTIONS, input_read=read), _all_edited(),
                                       judge_text([score("A"), score("B"), score("C")])])
    assert generate_post(POST_REQUEST, client, rng=_NoShuffle()).issues == []


def test_심사가_모르는_이름만_주면_invalid_output():
    client = ScriptedStructuredClient([draft_text(CAPTIONS), _all_edited(), judge_text([score("c1")])])
    with pytest.raises(AdGenerationError) as caught:
        generate_post(POST_REQUEST, client)
    assert caught.value.kind == "invalid_output"


def test_후보가_없으면_invalid_output():
    with pytest.raises(AdGenerationError) as caught:
        generate_post(POST_REQUEST, ScriptedStructuredClient([draft_text(candidates=[])]))
    assert caught.value.kind == "invalid_output"


def test_깨진_편집_결과는_invalid_output():
    client = ScriptedStructuredClient([draft_text(CAPTIONS), '{"edits": [{"id": "c1"}]}'])
    with pytest.raises(AdGenerationError) as caught:
        generate_post(POST_REQUEST, client)
    assert caught.value.kind == "invalid_output"


def test_짧은_게시글_랜딩_문제도_알림():
    client = ScriptedStructuredClient([draft_text(CAPTIONS), edit_text({"short": "최고 " * 30}),
                                       judge_text([score("A"), score("B"), score("C")])])
    result = generate_post(POST_REQUEST, client, rng=_NoShuffle())
    assert ("short_post", "too_long") in codes(result.issues)



# #80 Backend 리뷰: 함께 올릴 글의 사실 심사, 통과 표시와 문제 목록이 어긋난 심사

ORGANIC_SHORT = "모든 재료가 유기농 인증을 받았어요."
ORGANIC_LANDING = "모든 재료가 유기농 인증을 받았어요. 안심하고 드셔 보세요."


def test_편집이_짧은_글_랜딩에_넣은_주장도_사실_심사에_보냄():
    client = ScriptedStructuredClient([
        draft_text(CAPTIONS),
        edit_text({**EDITED, "short": ORGANIC_SHORT, "landing": ORGANIC_LANDING}),
        judge_text([score("A"), score("B"), score("C")], extras=[
            extra("short", fact_pass=False, issues=[ORGANIC_SHORT]),
            extra("landing", fact_pass=False, issues=[ORGANIC_LANDING]),
        ]),
    ])
    result = generate_post(POST_REQUEST, client, rng=_NoShuffle())
    judge_user = client.calls[2].user
    assert ORGANIC_SHORT in judge_user and ORGANIC_LANDING in judge_user
    assert codes(result.issues) == [("short_post", "fact_check_failed"), ("landing_intro", "fact_check_failed")]
    assert all("유기농" not in issue.message for issue in result.issues)  # 모델 원문은 넣지 않는다
    assert [step for step, _ in result.calls] == ["generate", "edit", "judge"]  # 호출은 그대로 3번


@pytest.mark.parametrize(("extras", "expected"), [
    ([], [("short_post", "fact_unchecked"), ("landing_intro", "fact_unchecked")]),
    ([extra("short")], [("landing_intro", "fact_unchecked")]),
    ([extra("short"), extra("short"), extra("landing")], [("short_post", "fact_unchecked")]),
    ([extra("short", issues=["근거 없는 인증"]), extra("landing")], [("short_post", "fact_check_failed")]),
], ids=["결과 없음", "landing 없음", "short 두 번", "통과인데 문제 있음"])
def test_함께_올릴_글_사실_심사가_없거나_어긋나면_보류(extras, expected):
    client = ScriptedStructuredClient([
        draft_text(CAPTIONS), _all_edited(), judge_text([score("A"), score("B"), score("C")], extras=extras),
    ])
    assert codes(generate_post(POST_REQUEST, client, rng=_NoShuffle()).issues) == expected


def test_고른_후보가_통과_표시인데_사실_문제가_있으면_알림():
    organic = GOOD_CAPTION.replace("말랑하고 쫄깃한 쌀떡", "유기농 인증을 받은 쌀떡")
    client = ScriptedStructuredClient([
        draft_text([organic]), edit_text({}),
        judge_text([score("A", issues=["유기농 인증을 받았다는 근거가 입력에 없습니다."])]),
    ])
    result = generate_post(POST_REQUEST, client)
    assert codes(result.issues) == [("post", "fact_check_failed")]
    assert all("유기농" not in issue.message for issue in result.issues)


# #80 Backend 리뷰 2차: 같은 후보의 심사 결과가 여러 번 오면

ORGANIC_CAPTIONS = [c.replace("말랑하고 쫄깃한 쌀떡", "유기농 인증을 받은 쌀떡") for c in CAPTIONS]
ORGANIC_FAIL = ["입력에 없는 유기농 인증"]


@pytest.mark.parametrize("a_rows", [
    [score("A", fact_pass=False, issues=ORGANIC_FAIL), score("A", total_rest=10)],
    [score("A", total_rest=10), score("A", fact_pass=False, issues=ORGANIC_FAIL)],
], ids=["탈락 다음 통과", "통과 다음 탈락"])
def test_같은_후보가_통과_탈락으로_두_번_오면_그_후보를_고르지_않음(a_rows):
    client = ScriptedStructuredClient([
        draft_text(ORGANIC_CAPTIONS), edit_text({}),
        judge_text([*a_rows, score("B", fact_pass=False, issues=ORGANIC_FAIL), score("C", fact_pass=False, issues=ORGANIC_FAIL)]),
    ])
    result = generate_post(POST_REQUEST, client, rng=_NoShuffle())
    assert result.post != ORGANIC_CAPTIONS[0].strip()
    assert ("post", "fact_check_failed") in codes(result.issues)  # 사실 탈락이 사라지지 않는다


def test_중복된_후보를_빼고_한_번씩인_후보에서_고름():
    client = ScriptedStructuredClient([
        draft_text(CAPTIONS), edit_text({}),
        judge_text([score("A", total_rest=10), score("A", total_rest=10), score("B", total_rest=5), score("C", total_rest=6)]),
    ])
    result = generate_post(POST_REQUEST, client, rng=_NoShuffle())
    assert result.post == CAPTIONS[2].strip() and result.issues == []  # A(중복)를 빼고 B·C 중 합계 1등


def test_모든_후보가_중복이면_invalid_output():
    client = ScriptedStructuredClient([
        draft_text(CAPTIONS), edit_text({}),
        judge_text([score(cid) for cid in "AABBCC"]),
    ])
    with pytest.raises(AdGenerationError) as caught:
        generate_post(POST_REQUEST, client, rng=_NoShuffle())
    assert caught.value.kind == "invalid_output"


def test_후보마다_한_번씩이면_그대로_고름():
    client = ScriptedStructuredClient([
        draft_text(CAPTIONS), edit_text({}),
        judge_text([score("A", total_rest=5), score("B", total_rest=9), score("C", total_rest=6)]),
    ])
    assert generate_post(POST_REQUEST, client, rng=_NoShuffle()).post == CAPTIONS[1].strip()
