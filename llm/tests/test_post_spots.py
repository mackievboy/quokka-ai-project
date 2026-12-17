"""편집에 넘길 '찾은 곳' (validators/post_spots.py) 확인. AI·OpenAI는 쓰지 않는다.

실험 코드 검사(check_s9 + s10~s12)와 같은 결과인지는 실험 글 120개로 따로 맞춰 봤다(CHANGELOG 3단계).
여기서는 규칙마다 대표 경우만 본다.
"""

import copy

from app.schemas import PostRequest
from app.validators.post_spots import (
    HOW_GUESS,
    HOW_HANIP,
    HOW_PRICE,
    HOW_RELAY,
    HOW_TASTE_DIRECT,
    HOW_TIME,
    find_caption_spots,
    find_landing_spots,
    find_short_spots,
    owner_notes_text,
    spots_text,
)
from tests.post_samples import POST_DATA, POST_REQUEST


def words(spots) -> list[tuple[str, str]]:
    return [(spot["word"], spot["how"]) for spot in spots]


def request_with(**brief_changes: object) -> PostRequest:
    data = copy.deepcopy(POST_DATA)
    data["brief"].update(brief_changes)
    return PostRequest.model_validate(data)


def test_찾을_곳이_없으면_없음():
    assert find_caption_spots(POST_REQUEST, "쫄깃한 쌀떡에 치즈가 듬뿍 올라가요!") == []
    assert spots_text([]) == "없음"


def test_전하는_말투는_한_번만():
    # '말씀'과 '~대요'는 고치는 방향이 같아 한 번만 알린다
    spots = find_caption_spots(POST_REQUEST, "사장님 말씀으로는 떡이 쫄깃하대요.")
    assert words(spots) == [("말씀", HOW_RELAY)]
    assert spots[0]["sentence"] == "사장님 말씀으로는 떡이 쫄깃하대요."


def test_겠어요는_짐작일_때_알겠어요는_아님():
    assert words(find_caption_spots(POST_REQUEST, "치즈가 고소하겠어요.")) == [("겠어요", HOW_GUESS)]
    assert find_caption_spots(POST_REQUEST, "이제 알겠어요.") == []


def test_이로는_낱말_처음일_때만():
    assert words(find_caption_spots(POST_REQUEST, "이로 씹으면 쫄깃해요.")) == [("이로", HOW_TASTE_DIRECT)]
    assert find_caption_spots(POST_REQUEST, "치즈 사이로 매운맛이 올라와요.") == []


def test_허락한_말은_찾지_않음():
    # 12-12 현경님: 과장 표현과 "한입 베어 물면"은 써도 된다
    assert find_caption_spots(POST_REQUEST, "최고로 맛있는 떡볶이예요. 한입 베어 물면 쫄깃해요.") == []


def test_한입_되풀이():
    spots = find_caption_spots(POST_REQUEST, "한입에 매워요. 한 입 더 먹고 싶어요.")
    assert words(spots) == [("한입", HOW_HANIP)]


def test_가격과_시간_숫자():
    spots = find_caption_spots(POST_REQUEST, "6,000원이에요. 17:00에 열어요.")
    assert ("6,000원", HOW_PRICE) in words(spots) and ("17:00", HOW_TIME) in words(spots)


def test_사장님_이야기에_있는_시간_숫자는_허락():
    request = request_with(owner_notes=[{"kind": "먹는 때", "text": "17:00쯤 퇴근길 손님이 많아요."}])
    assert "17:00" in owner_notes_text(request)
    assert find_caption_spots(request, "17:00쯤 들르면 좋아요.") == []


def test_분위기_낱말이_음식을_꾸미면():
    # 분위기 '아늑한' → '아늑', 기획서 mood.ko 마지막 낱말 '포근함' → '포근'
    spots = find_caption_spots(POST_REQUEST, "포근한 떡볶이예요.")
    assert [spot["word"] for spot in spots] == ["포근"]
    # 기획서 매력·제품 글에 이미 있는 낱말이면 찾지 않는다
    request = request_with(product="포근한 맛의 떡볶이입니다.")
    assert find_caption_spots(request, "포근한 떡볶이예요.") == []


def test_짧은_게시글_규칙():
    spots = find_short_spots(POST_REQUEST, "가" * 81)
    assert spots[0]["word"] == "글자 수" and "80자 이내" in spots[0]["how"] and "81" in spots[0]["how"]
    spots = find_short_spots(POST_REQUEST, "쫄깃해요 🧀🔥")
    assert [spot["word"] for spot in spots] == ["이모지"]


def test_랜딩_규칙과_겹침():
    spots = find_landing_spots(POST_REQUEST, "쫄깃해요. 매워요. 고소해요. 들러 보세요.")
    assert [spot["word"] for spot in spots] == ["문장 수"]
    # 가격은 낱말 검사가 이미 찾았으면 한 번만
    spots = find_landing_spots(POST_REQUEST, "6,000원이에요. 쫄깃해요.")
    assert [spot["how"] for spot in spots] == [HOW_PRICE]


def test_편집에_넣는_글():
    spots = find_caption_spots(POST_REQUEST, "치즈가 고소하겠어요.")
    assert spots_text(spots) == f'- "치즈가 고소하겠어요." → 찾은 말: 겠어요 / 이렇게 쓴다: {HOW_GUESS}'
