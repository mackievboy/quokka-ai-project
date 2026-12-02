"""4단계 점검: 규칙 검사기(check_ad). 생성 결과가 규칙·입력 사실을 지키는지. AI 호출 없음."""

import unicodedata

import pytest

from app.schemas import AdContent, AdRequest
from app.validators.rules import check_ad
from tests.fakes import SAMPLE_AD_CONTENT
from tests.helpers import REQUEST, REQUEST_DATA, codes_in, content, issues_in, request_with_today

CAPTION = SAMPLE_AD_CONTENT["instagram_caption"]
TAGS = ["#꿀떡트럭", "#망원한강공원", "#분식", "#떡볶이", "#푸드트럭"]


def tags(**replace: str) -> list[str]:
    """기본 해시태그에서 일부만 바꾼 목록. 예: tags(t3="#치즈 떡볶이")"""
    result = list(TAGS)
    for key, value in replace.items():
        result[int(key[1:])] = value
    return result


def has_issue(request: AdRequest, item: AdContent, code: str, field_prefix: str) -> bool:
    return any(i.code == code and i.field.startswith(field_prefix) for i in check_ad(request, item))


def test_예시_결과는_문제_없음():
    assert check_ad(REQUEST, AdContent.model_validate(SAMPLE_AD_CONTENT)) == []


# 칸별 규칙: (code, 칸, 결과)
NO_PRICE = request_with_today(featured={"name": "치즈 듬뿍 불닭 떡볶이"}, promotion="3개 주문 시 15,000원")
FIELD_RULES = {
    "제목 13자": ("too_long", "ad_title", content(ad_title="가" * 13), REQUEST),
    "제목 빈 글": ("empty", "ad_title", content(ad_title=""), REQUEST),
    "제목 이모지": ("emoji_not_allowed", "ad_title", content(ad_title="불닭의 밤🔥"), REQUEST),
    "제목에 가격": ("price_or_time_in_title", "ad_title", content(ad_title="6,000원 불닭"), REQUEST),
    "제목에 시각": ("price_or_time_in_title", "ad_title", content(ad_title="17:00 불닭"), REQUEST),
    "제목에 '1만 원'": ("price_or_time_in_title", "ad_title", content(ad_title="1만 원 떡볶이"), REQUEST),
    "홍보 문구 21자": ("too_long", "promo_copy", content(promo_copy="가" * 21), REQUEST),
    "홍보 문구 두 줄": ("not_one_line", "promo_copy", content(promo_copy="한강 노을\n매콤한 한 접시"), REQUEST),
    "게시글 짧음": ("too_short", "instagram_caption",
                content(instagram_caption="꿀떡트럭 망원한강공원 주차장 입구 17:00~22:00"), REQUEST),
    "게시글 이모지 4개": ("too_many_emoji", "instagram_caption", content(instagram_caption=CAPTION + " 🔥😋👍"), REQUEST),
    "게시글에 해시태그": ("hashtag_in_caption", "instagram_caption", content(instagram_caption=CAPTION + " #꿀떡트럭"), REQUEST),
    "게시글 앞부분에 장소 없음": ("missing_in_head", "instagram_caption", content(
        instagram_caption="꿀떡트럭이 오늘 17:00~22:00 찾아갑니다! " + "따뜻한 떡볶이와 함께하는 저녁을 즐겨 보세요. " * 4
        + "장소는 망원한강공원 주차장 입구입니다."), REQUEST),
    "해시태그 4개": ("tag_count", "hashtags", content(hashtags=TAGS[:4]), REQUEST),
    "# 없는 태그": ("bad_tag_format", "hashtags[3]", content(hashtags=tags(t3="떡볶이")), REQUEST),
    "띄어쓰기 태그": ("space_in_tag", "hashtags[3]", content(hashtags=tags(t3="#치즈 떡볶이")), REQUEST),
    "태그 21자": ("too_long", "hashtags[4]", content(hashtags=tags(t4="#" + "가" * 20)), REQUEST),
    "태그 이모지": ("emoji_not_allowed", "hashtags[3]", content(hashtags=tags(t3="#떡볶이🔥")), REQUEST),
    "태그 중복": ("duplicate_tag", "hashtags", content(hashtags=tags(t4="#떡볶이")), REQUEST),
    "가게 이름 태그 없음": ("missing_store_tag", "hashtags",
                    content(hashtags=["#망원한강공원", "#분식", "#떡볶이", "#푸드트럭", "#한강"]), REQUEST),
    "장소 태그 없음": ("missing_place_tag", "hashtags",
                  content(hashtags=["#꿀떡트럭", "#분식", "#떡볶이", "#푸드트럭", "#망원동"]), REQUEST),
    "카테고리 태그 없음": ("missing_category_tag", "hashtags",
                    content(hashtags=["#꿀떡트럭", "#망원한강공원", "#떡볶이", "#푸드트럭", "#한강"]), REQUEST),
    "랜딩 121자": ("too_long", "landing_intro", content(landing_intro="가" * 120 + "."), REQUEST),
    "랜딩 1문장": ("sentence_count", "landing_intro", content(landing_intro="망원한강공원에서 만나는 꿀떡트럭."), REQUEST),
    "랜딩 4문장": ("sentence_count", "landing_intro", content(landing_intro="하나. 둘. 셋. 넷."), REQUEST),
    "positive 61단어": ("too_many_words", "image_prompt.positive", content(image_positive=" ".join(["word"] * 61)), REQUEST),
    "positive에 카메라 각도": ("camera_angle", "image_prompt.positive",
                         content(image_positive="Top-down view of an empty wooden tabletop, soft light"), REQUEST),
    "negative 필수 단어 빠짐": ("missing_required", "image_prompt.negative",
                          content(image_negative="watermark, deformed food"), REQUEST),
    "negative에 음식 금지 빠짐": ("missing_required", "image_prompt.negative",
                           content(image_negative="advertising text, captions, extra logos, watermark, gibberish text"),
                           REQUEST),
    "내부 칸 빈 글": ("empty", "concept", content(concept="  "), REQUEST),
    # 사실 규칙 (입력과 비교)
    "과장어 '최고'": ("exaggeration", "instagram_caption", content(instagram_caption=CAPTION + " 최고의 맛!"), REQUEST),
    "비교 '제일 싼'": ("exaggeration", "promo_copy", content(promo_copy="한강에서 제일 싼 떡볶이"), REQUEST),
    "입력에 없는 가격 5,000원": ("price_mismatch", "instagram_caption",
                          content(instagram_caption=CAPTION.replace("6,000원", "5,000원")), REQUEST),
    "프로모션에 없는 '할인'": ("unsupported_promotion", "instagram_caption",
                        content(instagram_caption=CAPTION + " 오늘만 할인!"), REQUEST),
    "0원 메뉴·프로모션 없는데 '무료'": ("unsupported_promotion", "instagram_caption", content(),
                              AdRequest.model_validate({**REQUEST_DATA,
                                                        "today": {**REQUEST_DATA["today"], "promotion": None},
                                                        "store": {**REQUEST_DATA["store"],
                                                                  "menus": [REQUEST_DATA["store"]["menus"][0]]}})),
    "광고할 메뉴 가격 없음 → 메뉴 가격 6,000원 금지": ("price_mismatch", "instagram_caption", content(), NO_PRICE),
    "광고할 메뉴 가격 없음 → 0원 메뉴 '무료'도 금지": ("unsupported_promotion", "instagram_caption", content(
        instagram_caption=CAPTION.replace("6,000원", "").replace("6시 전 방문 시 음료 1잔 무료! ", "")), NO_PRICE),
    "광고할 메뉴 가격 없음 → 홍보 문구에 프로모션 금액 금지": ("promotion_amount_in_promo", "promo_copy",
                                         content(promo_copy="3개 주문 시 15,000원"), NO_PRICE),
    "광고할 메뉴 가격 있어도 → 홍보 문구에 프로모션 금액 금지": ("promotion_amount_in_promo", "promo_copy",
                                          content(promo_copy="2개 주문 시 1,000원 할인"),
                                          request_with_today(promotion="2개 주문 시 1,000원 할인")),
}


@pytest.mark.parametrize(("code", "field", "item", "request_"), FIELD_RULES.values(), ids=FIELD_RULES.keys())
def test_규칙_위반을_잡음(code, field, item, request_):
    assert has_issue(request_, item, code, field), [(i.field, i.code) for i in check_ad(request_, item)]


def test_제목의_숫자는_가격이_아니면_허용():
    assert codes_in(REQUEST, content(ad_title="2배 치즈 불닭"), "ad_title") == []


def test_홍보_문구의_메뉴_가격은_프로모션_금액이_아님():
    assert "promotion_amount_in_promo" not in codes_in(REQUEST, content(promo_copy="6,000원 쌀떡의 매운맛"), "promo_copy")


def test_광고할_메뉴_가격이_없어도_프로모션_묶음_가격은_허용():
    item = content(instagram_caption=CAPTION.replace("6,000원", "3개 15,000원"))
    assert not [m for c, m in issues_in(NO_PRICE, item, "instagram_caption") if c == "price_mismatch" and "15,000" in m]


def test_전체_메뉴에_없는_광고할_메뉴의_가격은_허용():
    bungeo = request_with_today(featured={"name": "붕어빵", "price": 2000})
    item = content(instagram_caption=CAPTION.replace("6,000원", "2,000원"))
    assert "price_mismatch" not in codes_in(bungeo, item, "instagram_caption")


def test_0원_메뉴가_있으면_무료_허용():
    item = content(instagram_caption=CAPTION.replace("6시 전 방문 시 음료 1잔 무료! ", ""))
    assert "unsupported_promotion" not in codes_in(REQUEST, item, "instagram_caption")


def test_프로모션에_적힌_금액과_할인은_허용():
    request = request_with_today(promotion="2개 주문 시 1,000원 할인")
    item = content(instagram_caption=CAPTION.replace("6시 전 방문 시 음료 1잔 무료!", "2개 주문 시 1,000원 할인!"))
    assert not set(codes_in(request, item, "instagram_caption")) & {"price_mismatch", "unsupported_promotion"}


def test_자정_넘는_영업_시각을_KST로_비교():
    request = request_with_today(start_at="2026-11-27T13:00:00Z", end_at="2026-11-27T17:00:00Z")
    item = content(instagram_caption=CAPTION.replace("17:00~22:00", "22:00~02:00"))
    assert "missing_in_head" not in codes_in(request, item, "instagram_caption")


# 프로모션 금액의 조건 (PR #14 리뷰)
BUNDLE = request_with_today(featured={"name": "붕어빵"}, promotion="3개 2,000원")
BUNDLE_LANDING = "망원한강공원에서 만나는 꿀떡트럭. 따끈한 붕어빵을 {} 즐겨 보세요."


def _bundle_item(field: str, money: str) -> AdContent:
    if field == "landing_intro":
        return content(landing_intro=BUNDLE_LANDING.format(money))
    return content(instagram_caption=CAPTION.replace("6,000원", money).replace("6시 전 방문 시 음료 1잔 무료! ", ""))


@pytest.mark.parametrize("field", ["instagram_caption", "landing_intro"])
@pytest.mark.parametrize(("money", "condition_missing"), [
    ("3개 2,000원", False), ("3개 2000원", False), ("3개  2,000 원", False),
    ("2,000원", True), ("3개에 2,000원", True),
])
def test_프로모션_금액에는_조건이_붙어야_함(field, money, condition_missing):
    codes = codes_in(BUNDLE, _bundle_item(field, money), field)
    assert ("promotion_condition_missing" in codes) == condition_missing, codes
    assert "price_mismatch" not in codes


@pytest.mark.parametrize("field", ["instagram_caption", "landing_intro"])
def test_프로모션과_다른_금액은_price_mismatch(field):
    assert "price_mismatch" in codes_in(BUNDLE, _bundle_item(field, "2,500원"), field)


@pytest.mark.parametrize(("promotion", "money", "condition_missing"), [
    pytest.param("음료 1잔 무료, 3개 주문 시 15,000원", "3개 주문 시 15,000원에", False, id="여러 조건 중 금액 묶음만 있음"),
    pytest.param("음료 1잔 무료, 3개 주문 시 15,000원", "15,000원에", True, id="가격 있는 메뉴여도 조건 없는 프로모션 금액"),
    pytest.param("6시 전 방문 시 음료 1잔 무료", "6,000원에", False, id="메뉴 가격은 조건 검사 대상 아님"),
    pytest.param("2개 6,000원", "6,000원에", False, id="프로모션 금액이 메뉴 가격과 같으면 메뉴 가격으로 봄"),
])
def test_프로모션_조건_여러_경우(promotion, money, condition_missing):
    codes = codes_in(request_with_today(promotion=promotion), content(landing_intro=BUNDLE_LANDING.format(money)),
                     "landing_intro")
    assert ("promotion_condition_missing" in codes) == condition_missing, codes


# 할인율·묶음 이벤트·만/천 단위 가격 (PR #12 Frontend 리뷰)
LANDING = "망원한강공원에서 만나는 꿀떡트럭. 치즈 불닭 떡볶이를 {} 즐겨 보세요."


def promo_request(promotion: str | None, featured_price: int | None = 6000) -> AdRequest:
    featured = {"name": "치즈 듬뿍 불닭 떡볶이"}
    if featured_price is not None:
        featured["price"] = featured_price
    return request_with_today(featured=featured, promotion=promotion)


NO_PRICE_NO_PROMO = promo_request(None, featured_price=None)
WORDING = {
    "할인율 같음 '10% 할인'": ("10% 할인", "10% 할인된 가격에", "unsupported_promotion", False),
    "할인율 띄어쓰기 '10 % 할인'": ("10% 할인", "10 % 할인된 가격에", "unsupported_promotion", False),
    "할인율 다름 '90% 할인'": ("10% 할인", "90% 할인된 가격에", "unsupported_promotion", True),
    "할인율 다름 '20퍼센트 할인'": ("10% 할인", "20퍼센트 할인된 가격에", "unsupported_promotion", True),
    "프로모션 없음인데 '10% 할인'": (None, "10% 할인된 가격에", "unsupported_promotion", True),
    "묶음 같음 '1+1'": ("1+1 이벤트", "1+1 이벤트로", "unsupported_promotion", False),
    "묶음 띄어쓰기 '1 + 1'": ("1+1 이벤트", "1 + 1 이벤트로", "unsupported_promotion", False),
    "묶음 다름 '2+1'": ("1+1 이벤트", "2+1 이벤트로", "unsupported_promotion", True),
    "프로모션 없음인데 '1+1'": (None, "1+1 이벤트로", "unsupported_promotion", True),
    "맞는 가격 '6천 원'": (None, "6천 원에", "price_mismatch", False),
    "틀린 가격 '7천 원'": (None, "7천 원에", "price_mismatch", True),
}


@pytest.mark.parametrize(("promotion", "phrase", "code", "expected"), WORDING.values(), ids=WORDING.keys())
def test_할인율_묶음_만천_단위(promotion, phrase, code, expected):
    codes = codes_in(promo_request(promotion), content(landing_intro=LANDING.format(phrase)), "landing_intro")
    assert (code in codes) == expected, codes


@pytest.mark.parametrize(("phrase", "expected"), [
    ("5천 원에", True), ("1만 원에", True), ("1만5천원에", True), ("1.5만 원에", True),
    ("원조의 맛으로", False),  # '원조'는 가격이 아님
])
def test_가격이_비었을_때_만천_단위_가격(phrase, expected):
    codes = codes_in(NO_PRICE_NO_PROMO, content(landing_intro=LANDING.format(phrase)), "landing_intro")
    assert ("price_mismatch" in codes) == expected, codes


@pytest.mark.parametrize(("phrase", "condition_missing"), [("3개 10,000원에", False), ("1만 원에", True)])
def test_프로모션_만_단위_금액의_조건(phrase, condition_missing):
    request = promo_request("3개 1만 원", featured_price=None)
    codes = codes_in(request, content(landing_intro=LANDING.format(phrase)), "landing_intro")
    assert ("promotion_condition_missing" in codes) == condition_missing, codes


# 프로모션 금액의 위치·수량 경계 (PR #14 리뷰 2차)
FISH = AdRequest.model_validate({
    **REQUEST_DATA,
    "store": {**REQUEST_DATA["store"], "menus": [{"name": "붕어빵", "price": 900}, {"name": "어묵", "price": 2500}]},
    "today": {**REQUEST_DATA["today"], "featured": {"name": "붕어빵"}, "promotion": "3개 2,000원"},
})
FISH_TEMPLATES = {
    "instagram_caption": ("꿀떡트럭이 오늘 망원한강공원 주차장 입구에서 17:00부터 22:00까지 문을 엽니다. "
                          "따끈한 붕어빵을 {} 바삭하고 고소한 맛을 즐겨 보세요. 한강 바람과 함께 간식 시간을 보내세요."),
    "landing_intro": "망원한강공원에서 만나는 꿀떡트럭. 따끈한 붕어빵을 {}",
}


@pytest.mark.parametrize("field", FISH_TEMPLATES)
@pytest.mark.parametrize(("phrase", "count"), [
    ("2,000원.", 1), ("3개 2,000원.", 0), ("13개 2,000원.", 1),
    ("3개 2,000원. 다른 메뉴는 2,000원.", 1), ("3개 2,000원, 3개 2천 원.", 0), ("2,000원. 3개 2,000원.", 1),
])
def test_프로모션_금액이_나오는_자리마다_조건_검사(field, phrase, count):
    codes = codes_in(FISH, content(**{field: FISH_TEMPLATES[field].format(phrase)}), field)
    assert codes.count("promotion_condition_missing") == count, codes
    assert "price_mismatch" not in codes


# PR #14 리뷰 (찬혁님): 아주 긴 숫자 가격에서 멈추지 않음

@pytest.mark.parametrize("digits", [400, 5000])
def test_아주_긴_숫자_가격은_price_unparsable(digits):
    item = content(instagram_caption=CAPTION + " " + "9" * digits + "원")
    assert "price_unparsable" in codes_in(REQUEST, item, "instagram_caption")


def test_프로모션_금액이_있을_때도_긴_숫자에서_멈추지_않음():
    item = content(landing_intro="망원한강공원 꿀떡트럭. " + "9" * 5000 + "원 3개 2,000원에 즐겨 보세요.")
    assert "price_unparsable" in codes_in(request_with_today(promotion="3개 2,000원"), item, "landing_intro")


def test_300자리_숫자는_기존처럼_price_mismatch():
    item = content(instagram_caption=CAPTION + " " + "9" * 300 + "원")
    assert "price_mismatch" in codes_in(REQUEST, item, "instagram_caption")


# PR #14 리뷰 (찬혁님): 이미지 프롬프트의 영어 외 글자
JAPANESE = "白い背景と木製のテーブル"
NEGATIVE = SAMPLE_AD_CONTENT["image_prompt"]["negative"]


@pytest.mark.parametrize(("field", "value", "expected"), [
    ("positive", JAPANESE, True),
    ("positive", "warm light on a 木製 table", True),
    ("positive", "дерево table with soft light", True),
    ("positive", "떡볶이 centered on table", True),
    ("negative", NEGATIVE + ", " + JAPANESE, True),
    ("negative", NEGATIVE + ", 사람", True),
    ("positive", SAMPLE_AD_CONTENT["image_prompt"]["positive"], False),
    ("positive", "café style wooden table, 3 candles, warm 2700K light", False),  # 라틴 악센트·숫자는 허용
    ("negative", NEGATIVE, False),
])
def test_이미지_프롬프트_영어_외_글자(field, value, expected):
    codes = codes_in(REQUEST, content(**{f"image_{field}": value}), f"image_prompt.{field}")
    assert ("not_english" in codes) == expected, codes


# PR #14 리뷰 (빈센트님): 프로모션 대상 검사
TARGET = "망원한강공원에서 만나는 꿀떡트럭. {}"
TARGET_CODES = ("promotion_target_missing", "promotion_target_mismatch")


def target_result(promotion: str | None, phrase: str, field: str = "landing_intro") -> str:
    item = content(landing_intro=TARGET.format(phrase)) if field == "landing_intro" else content(**{field: phrase})
    found = [c for c in codes_in(request_with_today(promotion=promotion), item, field) if c in TARGET_CODES]
    return found[0].removeprefix("promotion_target_") if found else "pass"


@pytest.mark.parametrize(("promotion", "phrase", "expected"), [
    ("학생 할인", "오늘 할인해요.", "missing"),
    ("학생 할인", "직장인 할인해요.", "mismatch"),
    ("학생 할인", "전 고객 할인해요.", "mismatch"),
    ("학생 할인", "학생 할인해요.", "pass"),
    ("학생 할인", "학생이라면 할인받으세요.", "pass"),
    ("학생 할인", "학생들이 좋아하는 맛이에요. 학생 할인도 있어요.", "pass"),
    ("학생 할인, 음료 1잔 무료", "음료 1잔 무료로 드려요.", "pass"),  # 대상 없는 묶음의 혜택
    ("학생 할인, 음료 1잔 무료", "오늘 할인해요.", "missing"),
    ("학생 할인", "포장마차 감성 그대로, 학생 할인해요.", "pass"),  # '포장마차'는 포장 대상이 아님
    ("포장 시 10% 할인", "포장하면 10% 할인해요.", "pass"),
    ("첫 방문 쿠폰 증정", "첫방문 손님께 쿠폰을 드려요.", "pass"),  # 띄어쓰기 차이
    ("전 메뉴 10% 할인", "모든 메뉴 10% 할인이에요.", "pass"),  # 같은 묶음의 넓히는 말
    ("전 메뉴 10% 할인", "누구나 10% 할인받아요.", "mismatch"),  # 다른 묶음(모든 사람)
    ("학생 할인", "대학생 할인해요.", "mismatch"),  # 한계: 비슷한 말도 다른 대상으로 봄
    ("6시 전 방문 시 음료 1잔 무료", "음료 1잔 무료예요.", "pass"),  # 대상 목록에 없는 조건은 보지 않음
])
def test_프로모션_대상(promotion, phrase, expected):
    assert target_result(promotion, phrase) == expected


@pytest.mark.parametrize(("field", "phrase", "expected"), [
    ("promo_copy", "직장인 할인해요", "mismatch"),
    ("ad_title", "오늘 할인", "missing"),
])
def test_프로모션_대상_다른_칸(field, phrase, expected):
    assert target_result("학생 할인", phrase, field) == expected


def test_해시태그는_대상_검사_안_함():
    item = content(hashtags=["#꿀떡트럭", "#망원한강공원", "#분식", "#할인", "#떡볶이"])
    assert not set(codes_in(request_with_today(promotion="학생 할인"), item, "hashtags")) & set(TARGET_CODES)


def test_프로모션_없음이면_unsupported_promotion만():
    codes = codes_in(request_with_today(promotion=None), content(landing_intro=TARGET.format("학생 할인해요.")),
                     "landing_intro")
    assert "unsupported_promotion" in codes
    assert not set(codes) & set(TARGET_CODES)


# PR #14 리뷰 (찬혁님 2차): 조건 묶음 안의 대상·조건과 혜택을 짝지어 검사
@pytest.mark.parametrize(("promotion", "phrase", "expected"), [
    # 같은 혜택에 함께 필요한 조건이 일부 빠짐
    ("학생 현금 결제 시 10% 할인", "학생 10% 할인해요.", "missing"),
    ("첫 방문 회원 10% 할인", "회원 10% 할인해요.", "missing"),
    # 다른 묶음의 혜택을 섞음
    ("학생 10% 할인, 직장인 20% 할인", "학생 20% 할인해요.", "mismatch"),
    ("학생 10% 할인, 직장인 20% 할인", "직장인 10% 할인해요.", "mismatch"),
    ("1+1 학생 이벤트, 2+1 직장인 이벤트", "학생 2+1 이벤트예요.", "mismatch"),
    # 원래 조건과 혜택을 지킨 정상 사례
    ("학생 현금 결제 시 10% 할인", "학생이 현금으로 결제하면 10% 할인해요.", "pass"),
    ("첫 방문 회원 10% 할인", "첫 방문 회원은 10% 할인해요.", "pass"),
    ("학생 10% 할인, 직장인 20% 할인", "학생 10% 할인해요.", "pass"),
    ("학생 10% 할인, 직장인 20% 할인", "직장인 20% 할인해요.", "pass"),
    ("학생 10% 할인, 직장인 20% 할인", "학생 10%, 직장인 20% 할인해요.", "pass"),
    ("학생, 직장인 10% 할인", "학생 10% 할인해요.", "pass"),  # 앞 묶음이 뒤 묶음의 혜택을 함께 씀
])
def test_프로모션_대상과_혜택의_짝(promotion, phrase, expected):
    assert target_result(promotion, phrase) == expected


def test_프로모션에_없는_할인율은_unsupported_promotion만():
    codes = codes_in(request_with_today(promotion="학생 10% 할인"), content(landing_intro=TARGET.format("학생 90% 할인해요.")),
                     "landing_intro")
    assert codes == ["unsupported_promotion"]


# PR #14 리뷰 (찬혁님 2차): 공백뿐인 문구도 빈 칸으로 알림
@pytest.mark.parametrize("field", ["ad_title", "promo_copy", "landing_intro", "instagram_caption"])
@pytest.mark.parametrize("value", [
    pytest.param("", id="빈 글"),
    pytest.param("   ", id="공백"),
    pytest.param("\t\n ", id="탭·줄바꿈"),
])
def test_공백뿐인_문구는_empty(field, value):
    codes = codes_in(REQUEST, content(**{field: value}), field)
    assert "empty" in codes, codes
    assert "too_short" not in codes


# PR #27(앱 결과 편집 검사)과 기준 맞추기: 앱이 잡는데 LLM이 놓치던 경우

def nfd(text: str) -> str:
    """눈에는 같지만 자음·모음을 나눠 저장한 글 (예: "가" → "ㄱ"+"ㅏ")."""
    return unicodedata.normalize("NFD", text)


# 줄바꿈 네 종류(\n, \r, U+2028, U+2029)를 제목·홍보 문구 모두에서 잡는다.
# 제목 줄바꿈은 PR #25 리뷰(찬혁님)에서 검사가 없다고 확인된 경우다.
@pytest.mark.parametrize("field", ["ad_title", "promo_copy"])
@pytest.mark.parametrize("line_break", [
    pytest.param("\n", id="LF"),
    pytest.param("\r", id="CR"),
    pytest.param("\r\n", id="CRLF"),
    pytest.param("\u2028", id="U+2028"),
    pytest.param("\u2029", id="U+2029"),
])
def test_줄바꿈은_종류와_관계없이_not_one_line(field, line_break):
    codes = codes_in(REQUEST, content(**{field: f"치즈{line_break}불닭"}), field)
    assert "not_one_line" in codes, codes


def test_저장_방식만_다른_같은_태그는_중복():
    item = content(hashtags=tags(t4=nfd("#떡볶이")))
    assert "duplicate_tag" in codes_in(REQUEST, item, "hashtags")


def test_저장_방식만_다른_가게_이름_장소_태그도_인정():
    item = content(hashtags=tags(t0=nfd("#꿀떡트럭"), t1=nfd("#망원한강공원")))
    codes = codes_in(REQUEST, item, "hashtags")
    assert "missing_store_tag" not in codes, codes
    assert "missing_place_tag" not in codes, codes


def test_저장_방식만_다른_게시글_앞부분도_가게_이름_장소_인정():
    codes = codes_in(REQUEST, content(instagram_caption=nfd(CAPTION)), "instagram_caption")
    assert "missing_in_head" not in codes, codes


def test_샵_뒤에_보이는_글자가_없으면_bad_tag_format():
    # "#" + 결합 문자: 코드포인트는 2개지만 화면에는 "#" 한 글자로 보인다.
    item = content(hashtags=tags(t4="#\u0301"))
    assert "bad_tag_format" in codes_in(REQUEST, item, "hashtags[4]")
