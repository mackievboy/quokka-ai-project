"""여러 테스트가 함께 쓰는 예시 입력과 작은 도우미."""

import copy
from collections.abc import Callable

from app.schemas import AdContent, AdRequest
from app.validators.rules import check_ad
from tests.fakes import SAMPLE_AD_CONTENT

# 생성 경로(/brief·/post·/generate) 테스트가 쓰는 서비스 토큰. 실제 토큰이 아니다.
SERVICE_TOKEN = "service-token-for-tests-0123456789abcdef"
AUTH = {"Authorization": f"Bearer {SERVICE_TOKEN}"}

# SAMPLE_AD_CONTENT(꿀떡트럭 예시 결과)와 짝이 맞는 입력
REQUEST_DATA = {
    "store": {
        "name": "꿀떡트럭",
        "category": "분식",
        "menus": [
            {"name": "치즈 듬뿍 불닭 떡볶이", "price": 6000},
            {"name": "어묵", "price": 0},
        ],
    },
    "today": {
        "featured": {"name": "치즈 듬뿍 불닭 떡볶이", "price": 6000, "description": "국내산 쌀떡"},
        "place": "망원한강공원 주차장 입구",
        "start_at": "2026-11-27T17:00:00+09:00",
        "end_at": "2026-11-27T22:00:00+09:00",
        "mood": "아늑한",
        "promotion": "6시 전 방문 시 음료 1잔 무료",
    },
}
REQUEST = AdRequest.model_validate(REQUEST_DATA)


def edited(edit: Callable[[dict], object], base: dict = REQUEST_DATA) -> dict:
    """base를 복사해서 edit로 고친 입력(dict)을 돌려준다. base는 바뀌지 않는다."""
    data = copy.deepcopy(base)
    edit(data)
    return data


def with_path(path: list, value: object, base: dict = REQUEST_DATA) -> dict:
    """path 위치의 값만 value로 바꾼 입력(dict). 예: with_path(["store", "name"], "가" * 31)"""

    def edit(data: dict) -> None:
        cur = data
        for key in path[:-1]:
            cur = cur[key]
        cur[path[-1]] = value

    return edited(edit, base)


def request_with_today(**changes: object) -> AdRequest:
    """오늘 영업 칸 일부만 바꾼 AdRequest. 예: request_with_today(promotion="학생 할인")"""
    return AdRequest.model_validate({**REQUEST_DATA, "today": {**REQUEST_DATA["today"], **changes}})


def content(**changes: object) -> AdContent:
    """예시 결과에서 일부 칸만 바꾼 AdContent. image_positive / image_negative는 image_prompt 안쪽 칸."""
    data = copy.deepcopy(SAMPLE_AD_CONTENT)
    for key, value in changes.items():
        if key.startswith("image_"):
            data["image_prompt"][key.removeprefix("image_")] = value
        else:
            data[key] = value
    return AdContent.model_validate(data)


def issues_in(request: AdRequest, item: AdContent, field: str) -> list[tuple[str, str]]:
    """field 칸에서 나온 (code, message) 목록."""
    return [(i.code, i.message) for i in check_ad(request, item) if i.field == field]


def codes_in(request: AdRequest, item: AdContent, field: str) -> list[str]:
    """field 칸에서 나온 code 목록."""
    return [code for code, _ in issues_in(request, item, field)]
