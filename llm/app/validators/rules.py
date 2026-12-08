"""규칙 검사: 생성 결과(AdContent)의 내용이 규칙을 지켰는지 코드로 확인한다 (AI 사용 안 함).

- 모양(칸·타입) 검사는 generate_ad()가 이미 했다. 여기서는 내용만 본다.
- 규칙은 prompts/system.txt에 쓴 것을 그대로 옮겼고, 숫자·단어는 schemas.py 상수를 쓴다.
- 문제가 있으면 Issue 목록을 돌려준다. 결과를 버리지 않고 함께 돌려주어
  사장님이 미리보기에서 보고 직접 고치거나 다시 생성하게 한다 (2026-11-27 결정, A안).
- 한계: "줄 서서 먹는 집"처럼 목록에 없는 과장·근거 없는 주장은 잡지 못한다.
"""

import math
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass

import regex

from app import schemas
from app.schemas import KST, AdContent, AdRequest, Brief, MenuItem, PostContent, PostRequest, StoreInfo, TodayBusiness
from app.generators.ad_copy import _format_hours as format_hours  # 프롬프트에 넣은 시간 글과 같은 모양
from app.validators.text import char_count, emoji_count, has_emoji, head

# 가격: 1,000원 / 6000원 / 6,000 원 / 5천 원 / 1만 원 / 1만5천원 / 1.5만 원 / 1만 2,000원
# 숫자 없이 "원"만 있는 말("원조", "회원")은 가격이 아니다.
_NUMBER = r"\d{1,3}(?:,\d{3})+|\d+"
_PRICE = regex.compile(
    r"(?<![\d.,])(?:"
    rf"(?P<man>\d+(?:\.\d+)?)\s*만\s*(?:(?P<man_cheon>\d+)\s*천\s*)?(?P<man_rest>{_NUMBER})?"
    rf"|(?P<cheon>\d+(?:\.\d+)?)\s*천\s*(?P<cheon_rest>{_NUMBER})?"
    rf"|(?P<plain>{_NUMBER})"
    r")\s*원"
)
# 할인율: 10% / 10 % / 10퍼센트
_PERCENT = regex.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(?:%|퍼센트)")
# 묶음 이벤트: 1+1 / 2 + 1
_BUNDLE = regex.compile(r"(?<!\d)(\d+)\s*\+\s*(\d+)(?!\d)")
# 17:00
_TIME = regex.compile(r"\d{1,2}:\d{2}")
# 한 줄 검사에서 잡는 줄바꿈 네 종류: \n, \r(윈도우 \r\n 포함), U+2028(줄 구분), U+2029(문단 구분).
# 복사·붙여넣기로 들어온 줄바꿈도 포스터에서는 줄을 바꾸므로 모두 잡는다. 앱(PR #27)과 같은 기준.
_LINE_BREAK = regex.compile("[\r\n\u2028\u2029]")
# 글자·숫자만 남기기 (띄어쓰기·기호 제거). 해시태그와 가게 이름·장소 비교에 쓴다.
_NOT_WORD = regex.compile(r"[^\p{L}\p{N}]+")
# 문장 끝 (대략적인 문장 세기)
_SENTENCE_END = regex.compile(r"[.!?。…]+")
# 이미지 프롬프트는 영어로 쓴다. 라틴 문자가 아닌 글자(한글·한자·가나·키릴 등)가 하나라도 있으면 알린다.
# 숫자·기호는 글자(\p{L})가 아니라 해당하지 않는다. "café"처럼 악센트가 붙은 라틴 문자는 허용한다.
_NON_LATIN_LETTER = regex.compile(r"(?!\p{Latin})\p{L}")
# 할인·이벤트 문장을 나누는 기준: 문장 끝 기호와 줄바꿈. "1.5만"의 소수점에서는 나누지 않는다.
_PROMO_SENTENCE_SPLIT = regex.compile(r"[!?。…\n]+|\.(?!\d)")
_SPACES = regex.compile(r"\s+")
# 프로모션 글을 조건 묶음으로 나누는 기준: 쉼표(숫자 사이 쉼표 "2,000" 제외)·슬래시·가운뎃점·줄바꿈
_PROMO_CLAUSE_SPLIT = regex.compile(r"(?<!\d),|,(?!\d{3})|[/·\n]")
# 조건 묶음 비교용: 띄어쓰기와 쉼표 차이는 봐준다 ("3개 2000원" = "3개 2,000원")
_SPACE_OR_COMMA = regex.compile(r"[\s,]+")
# _compact()를 거친 글에서 금액 찾기 (금액은 "15000원" 모양으로 바뀌어 있다)
_COMPACT_PRICE = regex.compile(r"(?<!\d)(\d+)원")

# 장소·가게 이름 태그로 인정할 최소 글자 수. "#망"처럼 한 글자 태그로 통과하지 않게 한다.
_TAG_BODY_MIN = 2


@dataclass(frozen=True)
class Issue:
    field: str  # 문제가 있는 칸 (예: "hashtags[2]")
    code: str  # 문제 종류 (예: "too_long"). 화면·통계에서 쓸 고정 이름
    message: str  # 사람이 읽는 설명


def _normalize(text: str) -> str:
    # 먼저 NFC로 맞춘다. 한글은 "가" 한 글자로도, "ㄱ"+"ㅏ"로 나눠서도(NFD) 저장될 수 있는데
    # 눈에는 같아도 비교하면 다르게 나온다. 해시태그 중복, 가게 이름·장소 비교가 모두 이 함수를 쓴다 (앱 PR #27과 같은 기준).
    return _NOT_WORD.sub("", unicodedata.normalize("NFC", text)).lower()


def _number(text: str | None) -> float:
    return float(text.replace(",", "")) if text else 0.0


def _price_value(match: regex.Match) -> int | None:
    # "1만5천" → 10000 + 5000, "1.5만" → 15000, "5천" → 5000
    if match["man"] is not None:
        value = _number(match["man"]) * 10_000 + _number(match["man_cheon"]) * 1_000 + _number(match["man_rest"])
    elif match["cheon"] is not None:
        value = _number(match["cheon"]) * 1_000 + _number(match["cheon_rest"])
    else:
        value = _number(match["plain"])
    # 숫자가 너무 길면 float이 무한대(inf)가 되어 round()가 OverflowError를 낸다 (PR #14 백엔드 리뷰).
    # 검사가 멈추지 않도록 None(읽을 수 없는 금액)으로 돌려주고, check_ad()가 price_unparsable로 알린다.
    if not math.isfinite(value):
        return None
    return round(value)


def _price_text(match: regex.Match) -> str:
    # 금액을 같은 모양("15000원")으로 바꾼다. 읽을 수 없는 금액은 원래 글 그대로 둔다.
    value = _price_value(match)
    return match.group(0) if value is None else f"{value}원"


def _prices(text: str) -> set[int]:
    return {value for match in _PRICE.finditer(text) if (value := _price_value(match)) is not None}


def _has_unparsable_price(text: str) -> bool:
    return any(_price_value(match) is None for match in _PRICE.finditer(text))


def _percents(text: str) -> set[str]:
    return {match.group(1) for match in _PERCENT.finditer(text)}


def _bundles(text: str) -> set[tuple[str, str]]:
    return {(match.group(1), match.group(2)) for match in _BUNDLE.finditer(text)}


def _compact(text: str) -> str:
    # 가격은 같은 모양("15000원")으로 바꾼 뒤 띄어쓰기·쉼표를 뺀다. "1만 5천 원" = "15,000원"
    text = _PRICE.sub(_price_text, text)
    return _SPACE_OR_COMMA.sub("", text)


def _promotion_clauses(promotion: str) -> dict[int, set[str]]:
    """프로모션 금액마다, 그 금액이 들어 있는 조건 묶음(띄어쓰기·쉼표 제거)을 모은다.

    예: "음료 1잔 무료, 3개 주문 시 15,000원" → {15000: {"3개주문시15000원"}}
    """
    clauses: dict[int, set[str]] = {}
    # 금액 안의 쉼표("2,000")에서 나누지 않도록, 나누기 전에 금액을 쉼표 없는 모양으로 바꾼다.
    promotion = _PRICE.sub(_price_text, promotion)
    for part in _PROMO_CLAUSE_SPLIT.split(promotion):
        for price in _prices(part):
            clauses.setdefault(price, set()).add(_compact(part.strip()))
    return clauses


def _unconditioned_prices(text: str, clauses: dict[int, set[str]], prices: set[int]) -> list[int]:
    """프로모션 금액이 나올 때마다, 그 자리가 프로모션 조건 묶음 안에 있는지 본다 (PR #14 이미지 담당 의견).

    - 묶음 앞에 숫자가 붙어 있으면 인정하지 않는다: "13개 2,000원" 안의 "3개 2,000원"
    - 같은 금액이 여러 번 나오면 하나씩 본다: "3개 2,000원. 다른 메뉴는 2,000원."의 뒤쪽
    조건 묶음 밖에 있는 금액을 나온 순서대로 돌려준다.
    """
    key = _compact(text)
    covered: list[tuple[int, int, int]] = []  # (금액, 묶음 시작, 묶음 끝)
    for price in prices:
        for clause in clauses.get(price, ()):
            for match in regex.finditer(regex.escape(clause), key, overlapped=True):
                if match.start() > 0 and key[match.start() - 1].isdigit():
                    continue
                covered.append((price, match.start(), match.end()))
    missing: list[int] = []
    # 글자 그대로 비교한 뒤에만 int로 바꾼다. 숫자가 아주 길면 int()도 ValueError를 낸다 (4,300자리 초과).
    price_texts = {str(price) for price in prices}
    for match in _COMPACT_PRICE.finditer(key):
        if match.group(1) not in price_texts:
            continue
        price = int(match.group(1))
        if not any(p == price and start <= match.start() and match.end() <= end for p, start, end in covered):
            missing.append(price)
    return missing


def _target_key(text: str) -> str:
    # 대상 비교용: 띄어쓰기를 빼고, 대상이 아닌 말("포장마차")을 지운다.
    key = _SPACES.sub("", text)
    for word in schemas.PROMOTION_TARGET_EXCLUDED:
        key = key.replace(word, "")
    return key


@dataclass(frozen=True)
class _PromotionClause:
    """프로모션의 조건 묶음 하나. 대상·조건과 혜택(할인율·묶음 이벤트)을 짝지어 둔다."""

    words: frozenset[str]  # 혜택 단어 (할인, 무료 등)
    targets: frozenset[str]  # 대상·조건 (학생, 현금 등). 모두 있어야 이 묶음의 혜택이다
    percents: frozenset[str]
    bundles: frozenset[tuple[str, str]]


def _promotion_targets(promotion: str) -> list[_PromotionClause]:
    """프로모션을 조건 묶음으로 나누고, 묶음마다 혜택 단어·대상·할인율·묶음 이벤트를 모은다.

    예: "학생 10% 할인, 직장인 20% 할인" → [할인·{학생}·{10}, 할인·{직장인}·{20}]
    혜택 단어가 없는 묶음("학생, 직장인 10% 할인"의 "학생")은 뒤 묶음의 혜택(단어·할인율·묶음 이벤트)을 함께 쓴다.
    """
    clauses: list[_PromotionClause] = []
    after: _PromotionClause | None = None  # 바로 뒤에 있는, 혜택 단어가 있는 묶음
    for part in reversed(_PROMO_CLAUSE_SPLIT.split(_target_key(promotion))):
        words = frozenset(word for word in schemas.PROMOTION_WORDS if word in part)
        targets = frozenset(word for word in schemas.PROMOTION_TARGET_WORDS if _SPACES.sub("", word) in part)
        percents, bundles = frozenset(_percents(part)), frozenset(_bundles(part))
        if not words:
            if after is None or not (targets or percents or bundles):
                continue
            words, percents, bundles = after.words, percents or after.percents, bundles or after.bundles
        clause = _PromotionClause(words, targets, percents, bundles)
        clauses.append(clause)
        after = clause
    clauses.reverse()
    return clauses


def _promotion_target_issues(text: str, promotion: str, clauses: list[_PromotionClause]) -> list[tuple[str, str]]:
    """할인·이벤트 문장이 프로모션의 대상·조건과 그 혜택을 지켰는지 본다 (PR #14 Frontend·Backend 리뷰).

    - 프로모션 칸에 있는 할인·이벤트 단어가 들어간 문장만 본다. "학생들이 좋아하는 맛이에요"처럼 혜택과 관계없는 문장은 넘어간다.
    - mismatch: 프로모션에 없는 대상("직장인 할인")이나 넓히는 말("전 고객 할인")을 썼다.
      또는 다른 묶음의 혜택을 섞었다 ("학생 10% 할인, 직장인 20% 할인"인데 "학생 20% 할인").
    - missing: 그 혜택이 나오는 묶음의 대상·조건이 문장에 모두 있지 않다.
      ("학생 할인"인데 "오늘 할인해요", "학생 현금 결제 시 10% 할인"인데 "학생 10% 할인해요")
    - 한계: 목록에 없는 대상은 못 잡고, 비슷한 말("대학생"과 "학생")은 다른 대상으로 본다.
      한 문장에 여러 묶음의 대상을 함께 쓰면 그 대상들의 혜택을 모두 허용한다.
    (code, 설명) 목록을 돌려준다.
    """
    promotion_key = _target_key(promotion)
    all_percents = frozenset(percent for clause in clauses for percent in clause.percents)
    all_bundles = frozenset(bundle for clause in clauses for bundle in clause.bundles)
    issues: list[tuple[str, str]] = []
    for sentence in _PROMO_SENTENCE_SPLIT.split(text):
        key = _target_key(sentence)
        # 프로모션 칸에 있는 단어만 본다. 없는 단어는 unsupported_promotion이 이미 알린다.
        words = {word for word in schemas.PROMOTION_WORDS if word in key}
        candidates = [clause for clause in clauses if clause.words & words]
        if not candidates:
            continue
        found = {word for word in schemas.PROMOTION_TARGET_WORDS if _SPACES.sub("", word) in key}
        for word in sorted(found, key=schemas.PROMOTION_TARGET_WORDS.index):
            if _SPACES.sub("", word) not in promotion_key:
                issues.append(("promotion_target_mismatch", f"프로모션 칸에 없는 대상입니다: {word}"))
        for group in schemas.PROMOTION_BROAD_WORDS:
            if any(_SPACES.sub("", word) in promotion_key for word in group):
                continue
            for word in group:
                if _SPACES.sub("", word) in key:
                    issues.append(("promotion_target_mismatch", f"프로모션 칸보다 대상을 넓혔습니다: {word}"))
        # 대상·조건이 문장에 모두 있는 묶음만 이 문장의 혜택이 될 수 있다. 대상 없는 묶음은 늘 해당한다.
        matched = [clause for clause in candidates if clause.targets <= found]
        if not matched:
            # 가장 많이 맞춘 묶음을 기준으로 빠진 대상·조건을 알린다 (한 문장에 한 번만)
            best = max(candidates, key=lambda clause: len(clause.targets & found))
            missing = sorted(best.targets - found, key=schemas.PROMOTION_TARGET_WORDS.index)
            issues.append(("promotion_target_missing",
                           f"프로모션 대상·조건이 빠졌습니다: {', '.join(missing)} ({'·'.join(sorted(best.words))})"))
            continue
        # 문장의 할인율·묶음 이벤트는 맞춘 묶음의 것이어야 한다. 프로모션에 아예 없는 숫자는
        # unsupported_promotion이 이미 알리므로 여기서는 다른 묶음의 혜택을 섞은 경우만 본다.
        offers = [f"{percent}%" for percent in sorted(_percents(key) & all_percents)
                  if not any(percent in clause.percents for clause in matched)]
        offers += [f"{first}+{second}" for first, second in sorted(_bundles(key) & all_bundles)
                   if not any((first, second) in clause.bundles for clause in matched)]
        if offers:
            issues.append(("promotion_target_mismatch",
                           f"프로모션에서 이 대상·조건의 혜택이 아닙니다: {', '.join(offers)}"))
    return issues


_Add = Callable[[str, str, str], None]


def _menu_prices(store: StoreInfo, today: TodayBusiness) -> set[int]:
    # 광고에 쓸 수 있는 메뉴 가격. 광고할 메뉴 가격을 비우면 광고 어디에도 가격을 쓰지 않는다
    # (다른 메뉴 가격·0원 메뉴의 "무료" 포함). 프로모션에 사장님이 직접 적은 금액(묶음 가격 등)만은 허용한다.
    featured = today.featured
    if featured.price is None:
        return set()
    return {menu.price for menu in store.menus if menu.price is not None} | {featured.price}


def _check_hashtags(add: _Add, tags: list[str], store: StoreInfo, today: TodayBusiness) -> None:
    """해시태그 검사. /generate(check_ad)와 2단계(check_post)가 같이 쓴다."""
    if not schemas.HASHTAGS_MIN <= len(tags) <= schemas.HASHTAGS_MAX:
        add("hashtags", "tag_count",
            f"해시태그는 {schemas.HASHTAGS_MIN}~{schemas.HASHTAGS_MAX}개 (현재 {len(tags)}개)")
    bodies: list[str] = []
    for index, tag in enumerate(tags):
        field = f"hashtags[{index}]"
        # 길이는 화면 글자로 센다. "#" + 결합 문자는 코드포인트 2개지만 화면에는 "#" 하나만 보인다.
        if not tag.startswith("#") or tag.count("#") != 1 or char_count(tag) < 2:
            add(field, "bad_tag_format", f"해시태그는 #으로 시작하는 태그 하나여야 합니다 ({tag!r})")
        if regex.search(r"\s", tag):
            add(field, "space_in_tag", f"해시태그에 띄어쓰기가 있습니다 ({tag!r})")
        if char_count(tag) > schemas.HASHTAG_MAX:
            add(field, "too_long", f"해시태그는 # 포함 {schemas.HASHTAG_MAX}자 이내 (현재 {char_count(tag)}자)")
        if has_emoji(tag):
            add(field, "emoji_not_allowed", "해시태그에는 이모지를 쓸 수 없습니다")
        bodies.append(_normalize(tag))
    if len(set(bodies)) != len(bodies):
        add("hashtags", "duplicate_tag", "같은 해시태그가 반복됩니다")
    store_key, place_key, category_key = _normalize(store.name), _normalize(today.place), _normalize(store.category)
    if not any(len(body) >= _TAG_BODY_MIN and body in store_key for body in bodies) and store_key not in bodies:
        add("hashtags", "missing_store_tag", "가게 이름 태그가 없습니다")
    if not any(len(body) >= _TAG_BODY_MIN and body in place_key for body in bodies):
        add("hashtags", "missing_place_tag", "장소 태그가 없습니다 (장소 글에 있는 지명으로)")
    if not any(category_key in body for body in bodies):
        add("hashtags", "missing_category_tag", f"카테고리 태그가 없습니다 ({store.category})")


def _check_facts(add: _Add, visible: dict[str, str], store: StoreInfo, today: TodayBusiness) -> None:
    """사실 규칙 검사 (과장·가격·할인·이벤트·대상). 사장님·손님에게 보이는 글 전체에 적용한다."""
    promotion = today.promotion or ""
    menu_prices = _menu_prices(store, today)
    has_free_menu = 0 in menu_prices
    # 쓸 수 있는 가격: 메뉴 가격(0원 제외, 0원은 "무료"로 씀) + 프로모션 글에 적힌 금액
    allowed_prices = {price for price in menu_prices if price} | _prices(promotion)
    promotion_only_prices = _prices(promotion) - menu_prices
    promotion_clauses = _promotion_clauses(promotion)
    promotion_percents = _percents(promotion)
    promotion_bundles = _bundles(promotion)
    promotion_targets = _promotion_targets(promotion)
    for field, text in visible.items():
        for word in schemas.BANNED_WORDS + schemas.COMPARISON_WORDS:
            if word in text:
                add(field, "exaggeration", f"과장·비교 표현을 쓸 수 없습니다: {word}")
        if _has_unparsable_price(text):
            add(field, "price_unparsable", "숫자가 너무 길어 읽을 수 없는 금액이 있습니다")
        for price in sorted(_prices(text) - allowed_prices):
            add(field, "price_mismatch", f"입력에 없는 가격입니다: {price:,}원")
        # 프로모션 금액은 조건과 함께 적힌 그대로 쓴다. "2,000원"만 쓰면 1개 가격으로 읽힌다 (PR #14 이미지 담당 의견).
        # 띄어쓰기·숫자 쉼표 차이는 봐준다. 말을 바꿔 쓴 경우("3개에 2,000원")도 이슈로 알린다.
        if field in ("instagram_caption", "landing_intro"):
            for price in _unconditioned_prices(text, promotion_clauses, promotion_only_prices):
                add(field, "promotion_condition_missing",
                    f"프로모션 금액은 조건과 함께 프로모션에 적힌 그대로 씁니다: {price:,}원")
        for word in schemas.PROMOTION_WORDS:
            if word not in text:
                continue
            if word in promotion or (word == "무료" and has_free_menu):
                continue
            add(field, "unsupported_promotion", f"프로모션 칸에 없는 할인·이벤트 표현입니다: {word}")
        # 할인율·묶음 이벤트는 숫자까지 프로모션과 같아야 한다 (PR #12 Frontend 리뷰).
        # 예: 프로모션 "10% 할인"인데 "90% 할인", 프로모션 "1+1"인데 "2+1"
        for percent in sorted(_percents(text) - promotion_percents):
            add(field, "unsupported_promotion", f"프로모션 칸에 없는 할인율입니다: {percent}%")
        for first, second in sorted(_bundles(text) - promotion_bundles):
            add(field, "unsupported_promotion", f"프로모션 칸에 없는 묶음 이벤트입니다: {first}+{second}")
        # 누구에게 주는 혜택인지도 프로모션과 같아야 한다. 해시태그는 문장이 아니라서 보지 않는다.
        if field != "hashtags":
            for code, message in _promotion_target_issues(text, promotion, promotion_targets):
                add(field, code, message)


def check_ad(request: AdRequest, content: AdContent) -> list[Issue]:
    """생성 결과가 규칙을 지켰는지 검사한다. 문제가 없으면 빈 목록."""
    issues: list[Issue] = []

    def add(field: str, code: str, message: str) -> None:
        issues.append(Issue(field, code, message))

    def length(field: str, text: str, low: int, high: int, name: str) -> None:
        # 공백·탭·줄바꿈만 있으면 글자 수를 세기 전에 빈 칸으로 알린다 (PR #14 Backend 리뷰)
        if not text.strip():
            add(field, "empty", f"{name} 칸이 비어 있습니다")
            return
        count = char_count(text)
        if count < low:
            add(field, "too_short" if count else "empty", f"{name}: {low}자 이상이어야 합니다 (현재 {count}자)")
        elif count > high:
            add(field, "too_long", f"{name}: {high}자 이내여야 합니다 (현재 {count}자)")

    def no_emoji(field: str, text: str, name: str) -> None:
        if has_emoji(text):
            add(field, "emoji_not_allowed", f"{name}에는 이모지를 쓸 수 없습니다")

    def one_line(field: str, text: str, message: str) -> None:
        # 포스터에 한 줄로 들어가는 칸. 줄바꿈 네 종류를 모두 잡는다.
        if _LINE_BREAK.search(text):
            add(field, "not_one_line", message)

    store = request.store
    today = request.today
    promotion = today.promotion or ""
    # 프로모션에만 있는 금액. 홍보 문구에는 쓰지 않는다 (포스터 프로모션 줄과 중복, PR #12 이미지 담당 의견).
    promotion_only_prices = _prices(promotion) - _menu_prices(store, today)

    # 내부용 칸: 비어 있지만 않으면 된다
    for field in ("analysis", "concept"):
        if not getattr(content, field).strip():
            add(field, "empty", f"{field} 칸이 비어 있습니다")

    # 광고 제목
    title = content.ad_title
    length("ad_title", title, 1, schemas.AD_TITLE_MAX, "광고 제목")
    no_emoji("ad_title", title, "광고 제목")
    # 제목 줄바꿈 검사가 없었다 (PR #25 리뷰, 찬혁님)
    one_line("ad_title", title, "광고 제목은 한 줄이어야 합니다")
    if _PRICE.search(title) or _TIME.search(title):
        add("ad_title", "price_or_time_in_title", "광고 제목에는 가격·시간을 넣지 않습니다 (포스터에 따로 들어감)")

    # 홍보 문구
    promo = content.promo_copy
    length("promo_copy", promo, 1, schemas.PROMO_COPY_MAX, "홍보 문구")
    no_emoji("promo_copy", promo, "홍보 문구")
    one_line("promo_copy", promo, "홍보 문구는 한 줄이어야 합니다")
    for price in sorted(_prices(promo) & promotion_only_prices):
        add("promo_copy", "promotion_amount_in_promo",
            f"홍보 문구에는 프로모션 금액을 넣지 않습니다 (포스터에 따로 들어감): {price:,}원")

    # 인스타그램 게시글
    caption = content.instagram_caption
    length("instagram_caption", caption, schemas.CAPTION_MIN, schemas.CAPTION_MAX, "인스타그램 게시글")
    emojis = emoji_count(caption)
    if emojis > schemas.CAPTION_EMOJI_MAX:
        add("instagram_caption", "too_many_emoji", f"이모지는 {schemas.CAPTION_EMOJI_MAX}개 이내 (현재 {emojis}개)")
    if "#" in caption:
        add("instagram_caption", "hashtag_in_caption", "게시글 본문에는 해시태그를 넣지 않습니다")
    # 앞 125자 안에 가게 이름·장소·시간 ("더 보기"로 접히기 전)
    # 가게 이름·장소는 띄어쓰기·기호를 빼고 비교하고, 시각은 "17:00" 형태 그대로 찾는다.
    # (시각까지 기호를 빼면 "17:00"이 "17,000원"의 "17000"과 섞일 수 있다)
    caption_head = head(caption, schemas.CAPTION_HEAD)
    caption_head_key = _normalize(caption_head)
    for name, value, found in (
        ("가게 이름", store.name, _normalize(store.name) in caption_head_key),
        ("장소", today.place, _normalize(today.place) in caption_head_key),
        ("시작 시각", f"{today.start_at.astimezone(KST):%H:%M}", f"{today.start_at.astimezone(KST):%H:%M}" in caption_head),
        ("종료 시각", f"{today.end_at.astimezone(KST):%H:%M}", f"{today.end_at.astimezone(KST):%H:%M}" in caption_head),
    ):
        if not found:
            add("instagram_caption", "missing_in_head",
                f"게시글 앞 {schemas.CAPTION_HEAD}자 안에 {name}({value})이(가) 없습니다")

    # 해시태그
    tags = content.hashtags
    _check_hashtags(add, tags, store, today)

    # 랜딩페이지 소개 문구
    landing = content.landing_intro
    length("landing_intro", landing, 1, schemas.LANDING_INTRO_MAX, "랜딩 소개 문구")
    sentences = [part for part in _SENTENCE_END.split(landing) if part.strip()]
    low, high = schemas.LANDING_INTRO_SENTENCES
    if landing.strip() and not low <= len(sentences) <= high:
        add("landing_intro", "sentence_count", f"랜딩 소개 문구는 {low}~{high}문장 (현재 약 {len(sentences)}문장)")

    # 이미지 프롬프트
    prompt = content.image_prompt
    for field, text, word_max in (
        ("image_prompt.positive", prompt.positive, schemas.PROMPT_POSITIVE_WORDS_MAX),
        ("image_prompt.negative", prompt.negative, schemas.PROMPT_NEGATIVE_WORDS_MAX),
    ):
        words = len(text.split())
        if words == 0:
            add(field, "empty", "이미지 프롬프트가 비어 있습니다")
        elif words > word_max:
            add(field, "too_many_words", f"{word_max}단어 이내 (현재 {words}단어)")
        if _NON_LATIN_LETTER.search(text):
            add(field, "not_english", "이미지 프롬프트는 영어로 씁니다")
    positive = prompt.positive.lower()
    angles = [word for word in schemas.ANGLE_WORDS if word in positive]
    if angles:
        add("image_prompt.positive", "camera_angle",
            f"카메라 각도·구도는 쓰지 않습니다 (사진과 어긋남): {', '.join(angles)}")
    negative = prompt.negative.lower()
    missing = [word for word in schemas.NEGATIVE_REQUIRED if word not in negative]
    if missing:
        add("image_prompt.negative", "missing_required", f"negative 필수 단어가 없습니다: {', '.join(missing)}")

    # 사실 규칙: 사장님·손님에게 보이는 글 전체
    visible = {
        "ad_title": title,
        "promo_copy": promo,
        "instagram_caption": caption,
        "landing_intro": landing,
        "hashtags": " ".join(tags),
    }
    _check_facts(add, visible, request.store, request.today)

    return issues


# ---------------------------------------------------------------------------
# 두 단계 흐름 검사 (2026-12-08)
#   check_brief: 1단계 기획서(Brief)
#   check_post:  2단계 게시글·랜딩·해시태그(PostContent)
# /generate용 check_ad와 같이 문제를 Issue 목록으로 돌려주고 결과는 버리지 않는다.
# ---------------------------------------------------------------------------


def _landing_issues(add: _Add, landing: str) -> None:
    # 랜딩 소개 문구: 120자 이내, 2~3문장 (check_ad와 같은 기준)
    if not landing.strip():
        add("landing_intro", "empty", "랜딩 소개 문구 칸이 비어 있습니다")
        return
    count = char_count(landing)
    if count > schemas.LANDING_INTRO_MAX:
        add("landing_intro", "too_long", f"랜딩 소개 문구: {schemas.LANDING_INTRO_MAX}자 이내여야 합니다 (현재 {count}자)")
    sentences = [part for part in _SENTENCE_END.split(landing) if part.strip()]
    low, high = schemas.LANDING_INTRO_SENTENCES
    if not low <= len(sentences) <= high:
        add("landing_intro", "sentence_count", f"랜딩 소개 문구는 {low}~{high}문장 (현재 약 {len(sentences)}문장)")


def _menu_line_text(menu: MenuItem, show_prices: bool) -> str:
    # 정보 블록 메뉴 줄에 있어야 할 글 (비교용으로 _normalize 한다). 가격을 쓸 수 없으면 이름만.
    if not show_prices or menu.price is None:
        return menu.name
    return f"{menu.name} {'무료' if menu.price == 0 else f'{menu.price:,}원'}"


def _check_info_block(add: _Add, caption: str, request: PostRequest) -> None:
    """맨 끝 정보 블록(📍 가게 이름·장소·시간, • 메뉴)을 검사한다."""
    lines = caption.splitlines()
    info_index = next((i for i, line in enumerate(lines) if line.lstrip().startswith(schemas.POST_INFO_MARK)), None)
    if info_index is None:
        add("instagram_caption", "info_missing", f"맨 끝 정보({schemas.POST_INFO_MARK} 가게 이름·장소·시간) 줄이 없습니다")
        return
    tail = lines[info_index:]

    store, today = request.store, request.today
    info_key = _normalize(" ".join(line for line in tail if line.lstrip().startswith(schemas.POST_INFO_MARK)))
    for name, value in (("가게 이름", store.name), ("장소", today.place), ("시간", format_hours(today))):
        if _normalize(value) not in info_key:
            add("instagram_caption", "info_mismatch", f"맨 끝 정보에 {name}({value})이(가) 입력 그대로 없습니다")

    # 메뉴 줄: 전체 메뉴를 입력 순서대로, 줄마다 "• 메뉴 이름 가격"
    menu_lines = [line.lstrip()[len(schemas.POST_MENU_MARK):] for line in tail
                  if line.lstrip().startswith(schemas.POST_MENU_MARK)]
    show_prices = today.featured.price is not None
    expected = [_menu_line_text(menu, show_prices) for menu in store.menus]
    if [_normalize(line) for line in menu_lines] != [_normalize(text) for text in expected]:
        add("instagram_caption", "menu_lines_mismatch",
            f"맨 끝 메뉴 줄은 전체 메뉴 {len(expected)}개를 입력 순서대로 "
            f"\"{schemas.POST_MENU_MARK} 메뉴 이름 가격\"으로 씁니다 (현재 {len(menu_lines)}줄)")


def check_post(request: PostRequest, content: PostContent) -> list[Issue]:
    """2단계 결과(게시글·랜딩·해시태그)가 규칙을 지켰는지 검사한다. 문제가 없으면 빈 목록."""
    issues: list[Issue] = []

    def add(field: str, code: str, message: str) -> None:
        issues.append(Issue(field, code, message))

    read = content.image_read
    if not read.message.strip():
        add("image_read.message", "empty", "이미지 판독의 message 칸이 비어 있습니다")
    # 모델이 이미지 글자에서 입력에 근거 없는 주장을 찾았다 = 글이 아니라 이미지 문제.
    # 주장 내용(모델 글)은 메시지에 넣지 않고 개수만 알린다. 내용은 content.image_read.fact_check에 있다.
    if read.fact_check:
        add("image_read.fact_check", "image_unsupported_claim",
            f"완성 이미지 글자에 입력에 근거 없는 주장이 {len(read.fact_check)}개 있습니다")

    # 인스타그램 게시글: 맨 끝 정보 블록 + 길이 + 해시태그 없음
    caption = content.instagram_caption
    if not caption.strip():
        add("instagram_caption", "empty", "인스타그램 게시글 칸이 비어 있습니다")
    else:
        _check_info_block(add, caption, request)
        # 길이는 맨 끝 정보까지 포함한 게시글 전체로 센다 (post_system.txt "공백 포함 250~400자")
        count = char_count(caption)
        low, high = schemas.POST_CAPTION_LENGTH
        if count < low:
            add("instagram_caption", "too_short", f"인스타그램 게시글: {low}자 이상이어야 합니다 (현재 {count}자)")
        elif count > high:
            add("instagram_caption", "too_long", f"인스타그램 게시글: {high}자 이내여야 합니다 (현재 {count}자)")
    if "#" in caption:
        add("instagram_caption", "hashtag_in_caption", "게시글 본문에는 해시태그를 넣지 않습니다")

    _check_hashtags(add, content.hashtags, request.store, request.today)
    _landing_issues(add, content.landing_intro)

    # 사실 규칙: 손님에게 보이는 글 전체 + 이미지 글자(디자인 엔진이 쓴 글, 모델이 옮겨 적은 것)
    _check_facts(add, {
        "instagram_caption": caption,
        "landing_intro": content.landing_intro,
        "hashtags": " ".join(content.hashtags),
        "image_read.lettering": " ".join(read.lettering),
    }, request.store, request.today)
    return issues


def check_brief(content: Brief) -> list[Issue]:
    """1단계 기획서가 규칙을 지켰는지 검사한다. 문제가 없으면 빈 목록.

    appeal·조각은 2단계 입력으로 다시 들어간다. 2단계 입력 제한(PostRequest)을 넘으면
    2단계가 400으로 거절하므로 여기서 미리 알린다.
    """
    issues: list[Issue] = []

    def add(field: str, code: str, message: str) -> None:
        issues.append(Issue(field, code, message))

    # 엔진용 영어 칸
    for field in ("keep", "visual"):
        items = getattr(content, field)
        if not items:
            add(field, "empty", f"{field} 칸이 비어 있습니다")
        for index, text in enumerate(items):
            if not text.strip():
                add(f"{field}[{index}]", "empty", f"{field} 항목이 비어 있습니다")
            elif _NON_LATIN_LETTER.search(text):
                add(f"{field}[{index}]", "not_english", f"{field}는 영어로 씁니다")
    if not content.mood.strip():
        add("mood", "empty", "mood 칸이 비어 있습니다")

    # 2단계로 넘어가는 칸
    appeal = content.appeal
    if not appeal.strip():
        add("appeal", "empty", "appeal 칸이 비어 있습니다")
    elif char_count(appeal) > schemas.BRIEF_APPEAL_MAX:
        add("appeal", "too_long", f"appeal: {schemas.BRIEF_APPEAL_MAX}자 이내여야 합니다 (현재 {char_count(appeal)}자, 2단계 입력 제한)")
    for name, (low, high) in schemas.BRIEF_FRAGMENT_COUNTS.items():
        field = f"experience.{name}"
        fragments = getattr(content.experience, name)
        if not low <= len(fragments) <= high:
            add(field, "fragment_count", f"{name} 조각은 {low}~{high}개 (현재 {len(fragments)}개)")
        for index, text in enumerate(fragments):
            if not text.strip():
                add(f"{field}[{index}]", "empty", f"{name} 조각이 비어 있습니다")
            elif char_count(text) > schemas.BRIEF_FRAGMENT_MAX:
                add(f"{field}[{index}]", "too_long",
                    f"{name} 조각: {schemas.BRIEF_FRAGMENT_MAX}자 이내여야 합니다 (현재 {char_count(text)}자, 2단계 입력 제한)")
    return issues
