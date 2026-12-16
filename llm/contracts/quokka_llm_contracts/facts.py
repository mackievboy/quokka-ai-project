"""기획서(/brief) 응답이 요청의 사실과 같은지 본다 (#91 3.2).

LLM 서버의 build_brief()가 요청에서 코드로 그대로 옮겨 적는 칸만 본다.
모델이 쓴 글(hero_appeal, food_appeals …)은 보지 않는다. 그 내용의 문제는 issues로 알린다.

영업 시간 글(hours_text)을 만드는 법도 여기에 둔다. LLM 서버도 이 함수를 써서 두 곳이 어긋나지 않는다.
"""

from datetime import datetime, timedelta, timezone

from quokka_llm_contracts.schemas import Brief, BriefRequest

KST = timezone(timedelta(hours=9), "KST")
WEEKDAYS = "월화수목금토일"


def _format_day(moment: datetime) -> str:
    return f"{moment.month}월 {moment.day}일({WEEKDAYS[moment.weekday()]})"


def format_business_hours(start_at: datetime, end_at: datetime) -> str:
    """영업 시간 표기 (한국 시간). 프롬프트·기획서·인스타 게시글이 같은 모양을 쓴다.

    예: 11월 27일(금) 17:00~22:00
        자정을 넘으면 11월 27일(금) 22:00 ~ 11월 28일(토) 02:00
    """
    start = start_at.astimezone(KST)
    end = end_at.astimezone(KST)
    if start.date() == end.date():
        return f"{_format_day(start)} {start:%H:%M}~{end:%H:%M}"
    return f"{_format_day(start)} {start:%H:%M} ~ {_format_day(end)} {end:%H:%M}"


def brief_fact_codes(request: BriefRequest, brief: Brief) -> list[str]:
    """요청과 다른 칸의 code 목록. 모두 같으면 빈 목록.

    request·brief는 이미 모양 검사를 통과한 모델이다. 값(원문)은 code에 넣지 않는다.
    """
    store = request.store
    today = request.today
    featured = today.featured
    codes: list[str] = []

    def same(code: str, ok: bool) -> None:
        if not ok:
            codes.append(code)

    same("brief.store.name.mismatch", brief.store.name == store.name)
    same("brief.store.category.mismatch", brief.store.category == store.category)
    same("brief.store.intro.mismatch", brief.store.intro == store.intro)
    same("brief.featured_menu.name.mismatch", brief.featured_menu.name == featured.name)
    same("brief.featured_menu.price.mismatch", brief.featured_menu.price == featured.price)
    same("brief.today.place.mismatch", brief.today.place == today.place)
    # 시각은 같은 순간인지 본다 (+09:00과 Z처럼 표기만 다른 것은 같다)
    same("brief.today.start_at.mismatch", brief.today.start_at == today.start_at)
    same("brief.today.end_at.mismatch", brief.today.end_at == today.end_at)
    same(
        "brief.today.hours_text.mismatch",
        brief.today.hours_text == format_business_hours(today.start_at, today.end_at),
    )
    same("brief.today.promotion.mismatch", brief.today.promotion == today.promotion)

    # 메뉴판: 요청 메뉴의 이름·가격·순서 그대로. featured는 이름이 광고 메뉴 이름과 같으면 true.
    # featured가 true인 행의 개수는 보지 않는다 (묶음 광고는 0개, 같은 이름 메뉴는 2개일 수 있다).
    expected_board = [(menu.name, menu.price, menu.name == featured.name) for menu in store.menus]
    actual_board = [(row.name, row.price, row.featured) for row in brief.menu_board]
    same("brief.menu_board.mismatch", actual_board == expected_board)

    # 분위기: 입력이 있으면 input이 입력과 같고, 없으면 세 칸 모두 null
    mood = brief.mood
    if today.mood:
        same("brief.mood.mismatch", mood.input == today.mood)
    else:
        same("brief.mood.mismatch", mood.input is None and mood.ko is None and mood.en is None)
    return codes
