"""1단계 점검: 입력(AdRequest)·출력(AdContent) 스키마. AI 호출 없음."""

import copy
import json

import pytest
from pydantic import ValidationError

from app.schemas import AdContent, AdRequest
from tests.helpers import REQUEST_DATA, edited, with_path

# 전체 메뉴에 가격 없는 메뉴(순대)까지 있는 입력
FULL = copy.deepcopy(REQUEST_DATA)
FULL["store"]["menus"].append({"name": "순대"})


def _full(path: list, value: object) -> dict:
    return with_path(path, value, FULL)


ACCEPTED = {
    "정상 예시": FULL,
    "자정 넘는 영업 22:00~02:00": edited(lambda d: d["today"].update(
        start_at="2026-11-27T22:00:00+09:00", end_at="2026-11-28T02:00:00+09:00"), FULL),
    "선택 칸 모두 비움": edited(lambda d: (
        d["today"].update(mood="", promotion="   "),
        d["today"]["featured"].update(description="", price=None),
    ), FULL),
    "가격 0원": _full(["store", "menus", 0, "price"], 0),
    "광고할 메뉴 가격 0원 (무료)": _full(["today", "featured", "price"], 0),
    "광고할 메뉴 가격 생략": edited(lambda d: d["today"]["featured"].pop("price"), FULL),
    "전체 메뉴에 없는 광고할 메뉴 (붕어빵)": _full(["today", "featured"], {"name": "붕어빵"}),
    # 화면 기준 글자 수: 👨‍👩‍👧는 파이썬 len()으로 5자지만 화면에서는 1자
    "분위기 19자 + 👨‍👩‍👧 = 화면 20자": _full(["today", "mood"], "가" * 19 + "👨‍👩‍👧"),
    "가게 이름 ©·(주) 기호": _full(["store", "name"], "(주)꿀떡트럭©"),
    "광고할 메뉴 묘사의 이모지": _full(["today", "featured", "description"], "국내산 쌀떡 🍡"),
    "프로모션의 이모지": _full(["today", "promotion"], "음료 1잔 무료 🎁"),
    # PR #14 리뷰: 결합 문자는 글자당 코드포인트 10개까지
    "'가'+결합부호 9개 (10코드포인트)": _full(["today", "promotion"], "가" + "́" * 9),
    "분위기 이모지 👩🏽‍❤️‍💋‍👨🏻 (10코드포인트)": _full(["today", "mood"], "다정한 👩🏽‍❤️‍💋‍👨🏻"),
    "분위기 이모지 👨‍👩‍👧‍👦 (7코드포인트)": _full(["today", "mood"], "다정한 👨‍👩‍👧‍👦"),
    "분위기 이모지 🇰🇷 (2코드포인트)": _full(["today", "mood"], "다정한 🇰🇷"),
}

REJECTED = {
    "가게 이름 31자": _full(["store", "name"], "가" * 31),
    "공백만 있는 가게 이름": _full(["store", "name"], "   "),
    "메뉴 0개": _full(["store", "menus"], []),
    "메뉴 11개": _full(["store", "menus"], [{"name": f"메뉴{i}"} for i in range(11)]),
    "광고할 메뉴 없음": edited(lambda d: d["today"].pop("featured"), FULL),
    "광고할 메뉴 이름 빈 글": _full(["today", "featured", "name"], "  "),
    "광고할 메뉴 이름 21자": _full(["today", "featured", "name"], "가" * 21),
    "광고할 메뉴 이름 이모지": _full(["today", "featured", "name"], "붕어빵🐟"),
    "광고할 메뉴 묘사 101자": _full(["today", "featured", "description"], "가" * 101),
    "광고할 메뉴 가격 -1원": _full(["today", "featured", "price"], -1),
    "전체 메뉴에 묘사 (삭제된 칸)": _full(["store", "menus", 0, "description"], "국내산"),
    "전체 메뉴에 대표 표시 (삭제된 칸)": _full(["store", "menus", 0, "is_signature"], True),
    "가격 -1원": _full(["store", "menus", 0, "price"], -1),
    "가격 1,000,001원": _full(["store", "menus", 0, "price"], 1_000_001),
    "광고할 메뉴 가격 false": _full(["today", "featured", "price"], False),
    "광고할 메뉴 가격 true": _full(["today", "featured", "price"], True),
    "광고할 메뉴 가격 글자 \"6000\"": _full(["today", "featured", "price"], "6000"),
    "광고할 메뉴 가격 소수 6000.0": _full(["today", "featured", "price"], 6000.0),
    "전체 메뉴 가격 false": _full(["store", "menus", 0, "price"], False),
    "전체 메뉴 가격 true": _full(["store", "menus", 0, "price"], True),
    "전체 메뉴 가격 글자 \"6000\"": _full(["store", "menus", 0, "price"], "6000"),
    "종료 = 시작": _full(["today", "end_at"], "2026-11-27T17:00:00+09:00"),
    "25시간 영업": _full(["today", "end_at"], "2026-11-28T18:00:00+09:00"),
    "시간대 없는 시각": _full(["today", "start_at"], "2026-11-27T17:00:00"),
    "모르는 칸 (promotin)": _full(["today", "promotin"], "할인"),
    "카테고리 11자": _full(["store", "category"], "가" * 11),
    "장소 41자": _full(["today", "place"], "가" * 41),
    "분위기 20자 + 👨‍👩‍👧 = 화면 21자": _full(["today", "mood"], "가" * 20 + "👨‍👩‍👧"),
    "가게 이름 이모지": _full(["store", "name"], "🔥꿀떡트럭"),
    "메뉴 이름 이모지": _full(["store", "menus", 0, "name"], "🌶️불닭 떡볶이"),
    "장소 이모지": _full(["today", "place"], "🌊망원한강공원"),
    # PR #14 리뷰: 결합 문자 폭탄
    "'가'+결합부호 10개 (11코드포인트)": _full(["today", "promotion"], "가" + "́" * 10),
    "'가'+결합부호 10만 개": _full(["today", "promotion"], "가" + "́" * 100_000),
    "가게 이름에 결합부호 50개": _full(["store", "name"], "꿀떡" + "́" * 50 + "트럭"),
}


@pytest.mark.parametrize("data", ACCEPTED.values(), ids=ACCEPTED.keys())
def test_올바른_입력은_통과(data):
    AdRequest.model_validate(data)


@pytest.mark.parametrize("data", REJECTED.values(), ids=REJECTED.keys())
def test_잘못된_입력은_거부(data):
    with pytest.raises(ValidationError):
        AdRequest.model_validate(data)


def test_빈_선택_칸은_없음으로_바뀜():
    request = AdRequest.model_validate(ACCEPTED["선택 칸 모두 비움"])
    assert request.today.mood is None
    assert request.today.promotion is None
    assert request.today.featured.description is None
    assert request.today.featured.price is None


@pytest.mark.parametrize("value", [False, True])
def test_JSON으로_들어온_가격_참거짓도_거부(value):
    body = json.dumps(_full(["today", "featured", "price"], value), ensure_ascii=False)
    with pytest.raises(ValidationError):
        AdRequest.model_validate_json(body)


def test_출력_스키마_모양():
    schema = AdContent.model_json_schema()
    fields = list(schema["properties"])
    assert "promo_copy" in fields
    assert "features" not in fields  # 홍보 문구로 대신함
    assert set(schema["required"]) == set(fields)  # 모든 칸 필수
    assert schema.get("additionalProperties") is False
    image = schema["$defs"]["ImagePrompt"]
    assert set(image["required"]) == {"positive", "negative"}
    assert image.get("additionalProperties") is False
