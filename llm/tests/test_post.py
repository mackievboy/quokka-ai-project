"""두 단계 흐름 2단계 (게시글, POST /post) 확인. 실제 OpenAI는 부르지 않는다.

1. 입력 검사 (이미지, 다시 들어오는 기획서)
2. 프롬프트 (생성·심사·편집)
3. 코드 검사
4. 고르기 계산
5. 생성 → 코드 검사 → 심사 → 편집 흐름
API는 test_post_api.py
"""

import base64
import random

import pytest
from pydantic import ValidationError

from app.generators.ad_copy import AdGenerationError
from app.generators.post import (
    EDIT_HEAD,
    JUDGE_HEAD,
    _brief_section,
    generate_post,
    pick_score,
    render_edit_prompts,
    render_judge_prompts,
    render_post_prompts,
)
from app.schemas import JudgeScore, PostDraft, PostEdit, PostJudgement, PostRequest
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
    }
    assert request.brief.hero_appeal == POST_REQUEST.brief.hero_appeal


@pytest.mark.parametrize("change", [
    lambda b: b.update(product="가" * 301),
    lambda b: b.update(hero_appeal=""),
    lambda b: b.update(owner_appeals=[{"text": "가", "basis": "묘사"}] * 6),
    lambda b: b["mood"].update(ko="가" * 81),
    lambda b: b.pop("hero_appeal"),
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


def test_심사_편집은_같은_기획서_부분을_봄():
    section = _brief_section(render_post_prompts(POST_REQUEST).user)
    assert section.startswith("## 기획서") and "## SNS 광고" not in section
    judge = render_judge_prompts(section, {"c1": "글 하나", "c2": "글 둘"})
    assert judge.output is PostJudgement and judge.image_data_url is None
    assert judge.user == f"{JUDGE_HEAD}\n\n{section}\n\n## 후보\n### c1\n```\n글 하나\n```\n\n### c2\n```\n글 둘\n```"
    weak = JudgeScore.model_validate(score("c1", weak=[{"quote": "어색한 문장", "problem": "번역투"}]))
    edit = render_edit_prompts(section, "글 하나", weak)
    assert edit.output is PostEdit and edit.image_data_url is None
    assert edit.user == f'{EDIT_HEAD}\n\n{section}\n\n## 게시글\n```\n글 하나\n```\n\n## 고칠 문장\n- "어색한 문장" → 번역투'


# 3. 코드 검사

def test_예시_글은_통과():
    assert check_post_caption(POST_REQUEST, GOOD_CAPTION, HASHTAGS) == []
    assert check_post_extras(POST_REQUEST, SHORT_POST, LANDING) == []


@pytest.mark.parametrize(("caption", "code"), [
    (GOOD_CAPTION.replace("🔥", "") + " 오늘", "day_word"),
    (GOOD_CAPTION + " 6,000원", "price_in_body"),
    (GOOD_CAPTION.replace("천천히", "꿀떡트럭에서 천천히"), "store_or_place_in_body"),
    (GOOD_CAPTION.replace("천천히", "어묵이랑 천천히"), "other_menu"),
    (GOOD_CAPTION.replace("🧀", "").replace("🔥", ""), "emoji_count"),
    (GOOD_CAPTION.replace("떡볶이 같이 먹을 친구를 태그해 주세요 🙌", "기다릴게요 🙌"), "no_friend_line"),
    (GOOD_CAPTION.replace("좋아요", "좋더라고요"), "banned_phrase"),
    (GOOD_CAPTION[:150], "length"),
])
def test_긴_게시글_코드_검사(caption, code):
    assert code in [c for _, c in codes(check_post_caption(POST_REQUEST, caption, HASHTAGS))]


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


def test_자연스러움_7점_이상_중_합계_1등():
    picked = pick_score(_scores(score("c1", natural=9, total_rest=5), score("c2", natural=7, total_rest=9),
                                score("c3", natural=6, total_rest=10)))
    assert picked.id == "c2"


def test_7점_이상이_없으면_자연스러움_1등():
    assert pick_score(_scores(score("c1", natural=5, total_rest=10), score("c2", natural=6, total_rest=1))).id == "c2"


def test_사실_탈락은_빼고_모두_탈락이면_사실_문제가_적은_후보():
    assert pick_score(_scores(score("c1", fact_pass=False, natural=10), score("c2"))).id == "c2"
    picked = pick_score(_scores(score("c1", fact_pass=False, issues=["a", "b"]), score("c2", fact_pass=False, issues=["a"])))
    assert picked.id == "c2"


# 5. 흐름

WEAK = [{"quote": "어색한 문장", "problem": "번역투"}]
EDITED = GOOD_CAPTION.replace("계속 손이 가요", "자꾸 손이 가요")


def test_생성_심사_편집_모두_부름():
    client = ScriptedStructuredClient([
        draft_text([GOOD_CAPTION, GOOD_CAPTION + " ", GOOD_CAPTION + "  "]),
        judge_text([score("c1", total_rest=5), score("c2", total_rest=9, weak=WEAK), score("c3", total_rest=6)]),
        edit_text(EDITED),
    ])
    result = generate_post(POST_REQUEST, client, rng=random.Random(0))
    assert [step for step, _ in result.calls] == ["generate", "judge", "edit"]
    assert result.post == EDITED.strip()
    assert (result.hashtags, result.short_post, result.landing_intro) == (HASHTAGS, SHORT_POST, LANDING)
    assert result.issues == []
    generate, judge, edit = client.calls
    assert generate.image_data_url is not None and judge.image_data_url is None and edit.image_data_url is None
    assert "어색한 문장" in edit.user


def test_심사는_섞인_순서로_보내고_고른_후보를_편집():
    captions = [GOOD_CAPTION.replace("계속", word) for word in ("하나", "둘", "셋")]
    client = ScriptedStructuredClient([
        draft_text(captions),
        judge_text([score("c1", total_rest=9, weak=WEAK), score("c2"), score("c3")]),
        edit_text(EDITED),
    ])
    order = [0, 1, 2]
    random.Random(7).shuffle(order)
    generate_post(POST_REQUEST, client, rng=random.Random(7))
    judge_user, edit_user = client.calls[1].user, client.calls[2].user
    assert judge_user.index(captions[order[0]]) < judge_user.index(captions[order[1]]) < judge_user.index(captions[order[2]])
    assert captions[order[0]] in edit_user  # 심사의 c1 = 섞은 순서의 첫 후보


def test_편집한_글이_코드_검사에_걸리면_고치기_전_글():
    client = ScriptedStructuredClient([
        draft_text([GOOD_CAPTION, GOOD_CAPTION + " ", GOOD_CAPTION + "  "]),
        judge_text([score("c1", total_rest=9, weak=WEAK), score("c2"), score("c3")]),
        edit_text(EDITED + " 6,000원"),
    ])
    result = generate_post(POST_REQUEST, client, rng=random.Random(0))
    assert [step for step, _ in result.calls] == ["generate", "judge", "edit"]
    assert "6,000원" not in result.post and result.issues == []


def test_짚은_문장이_없으면_편집하지_않음():
    client = ScriptedStructuredClient([
        draft_text([GOOD_CAPTION, GOOD_CAPTION + " ", GOOD_CAPTION + "  "]),
        judge_text([score("c1"), score("c2"), score("c3")]),
    ])
    result = generate_post(POST_REQUEST, client, rng=random.Random(0))
    assert [step for step, _ in result.calls] == ["generate", "judge"]


def test_통과한_후보가_하나여도_사실_심사를_위해_심사함():
    client = ScriptedStructuredClient([draft_text([GOOD_CAPTION, "짧은 글", "짧은 글 둘"]), judge_text([score("c1")])])
    result = generate_post(POST_REQUEST, client)
    assert [step for step, _ in result.calls] == ["generate", "judge"]
    assert GOOD_CAPTION in client.calls[1].user and "짧은 글" not in client.calls[1].user
    assert result.post == GOOD_CAPTION.strip() and result.issues == []


def test_후보가_하나인데_사실_탈락이면_알림():
    client = ScriptedStructuredClient([
        draft_text([GOOD_CAPTION, "짧은 글", "짧은 글 둘"]),
        judge_text([score("c1", fact_pass=False, issues=["없는 재료"])]),
    ])
    assert ("post", "fact_check_failed") in codes(generate_post(POST_REQUEST, client).issues)


def test_이미지_사실_검사에_문제가_있으면_알림():
    read = {"lettering": [], "appeals": [], "fact_check": ["간판에 없는 할인 문구"]}
    client = ScriptedStructuredClient([
        draft_text([GOOD_CAPTION, GOOD_CAPTION + " ", GOOD_CAPTION + "  "], input_read=read),
        judge_text([score("c1"), score("c2"), score("c3")]),
    ])
    result = generate_post(POST_REQUEST, client, rng=random.Random(0))
    assert codes(result.issues) == [("image", "image_unsupported_claim")]
    assert all("할인" not in issue.message for issue in result.issues)


def test_이미지_사실_검사가_빈_문자열뿐이면_문제없음():
    read = {"lettering": [], "appeals": [], "fact_check": ["", " "]}
    client = ScriptedStructuredClient([draft_text([GOOD_CAPTION, "짧은 글", "짧은 글 둘"], input_read=read),
                                       judge_text([score("c1")])])
    assert generate_post(POST_REQUEST, client).issues == []


def test_모든_후보가_사실_탈락이면_편집해도_알림():
    client = ScriptedStructuredClient([
        draft_text([GOOD_CAPTION, GOOD_CAPTION + " ", GOOD_CAPTION + "  "]),
        judge_text([score("c1", fact_pass=False, issues=["a"], weak=WEAK),
                    score("c2", fact_pass=False, issues=["a", "b"]), score("c3", fact_pass=False, issues=["a", "b"])]),
        edit_text(EDITED),
    ])
    result = generate_post(POST_REQUEST, client, rng=random.Random(0))
    assert [step for step, _ in result.calls] == ["generate", "judge", "edit"]
    assert result.post == EDITED.strip()  # 편집은 코드 검사를 통과해 반영됐지만
    assert codes(result.issues) == [("post", "fact_check_failed")]  # 사실 탈락은 남는다


def test_모두_탈락이면_문제가_가장_적은_후보끼리_심사하고_문제를_알림():
    worse = GOOD_CAPTION.replace("좋아요", "좋더라고요") + " 오늘"  # 문제 2개
    bad1 = GOOD_CAPTION + " 오늘"  # 문제 1개
    bad2 = GOOD_CAPTION.replace("좋아요", "좋더라고요")  # 문제 1개
    client = ScriptedStructuredClient([draft_text([worse, bad1, bad2]), judge_text([score("c1"), score("c2")])])
    result = generate_post(POST_REQUEST, client, rng=random.Random(0))
    assert "c3" not in client.calls[1].user and worse not in client.calls[1].user
    assert result.issues and result.post in (bad1.strip(), bad2.strip())


def test_심사가_모르는_id만_주면_invalid_output():
    client = ScriptedStructuredClient([
        draft_text([GOOD_CAPTION, GOOD_CAPTION + " ", GOOD_CAPTION + "  "]),
        judge_text([score("x9")]),
    ])
    with pytest.raises(AdGenerationError) as caught:
        generate_post(POST_REQUEST, client)
    assert caught.value.kind == "invalid_output"


def test_후보가_없으면_invalid_output():
    with pytest.raises(AdGenerationError) as caught:
        generate_post(POST_REQUEST, ScriptedStructuredClient([draft_text(candidates=[])]))
    assert caught.value.kind == "invalid_output"


def test_짧은_게시글_랜딩_문제도_알림():
    client = ScriptedStructuredClient([draft_text([GOOD_CAPTION, "짧음", "짧음"], short_post="최고 " * 30),
                                       judge_text([score("c1")])])
    result = generate_post(POST_REQUEST, client)
    assert ("short_post", "too_long") in codes(result.issues)
