"""게시글 검사 (POST /post, 2026-12-11). AI를 쓰지 않는 코드 검사다.

두 가지를 한다.
1. check_post_caption(): 긴 게시글 후보 하나와 해시태그 검사.
   - 심사 전에 후보를 거르고, 편집한 글이 괜찮은지 볼 때 쓴다.
   - 실험 코드 검사(check_cx68)를 옮긴 것이다. 규칙을 바꾸기 쉽게 숫자와 낱말 목록을 맨 위에 모아 두었다.
   - 실험과 다른 점: 글자 수·이모지 수는 앱 기준(화면에 보이는 글자, validators/text.py)으로 센다.
2. check_post_extras(): 짧은 게시글·랜딩 소개 글 검사 (#74 합의: 짧은 게시글 80자, 이모지 1개, 해시태그·@태그 금지).

문제가 있어도 결과를 버리지 않고 Issue 목록을 돌려준다.
"""

import regex

from app import schemas
from app.schemas import PostRequest
from app.validators.rules import Issue, _bundles, _percents
from app.validators.text import char_count, emoji_count, has_emoji

# 긴 게시글 (프롬프트는 250~400자. 모델이 조금 모자라게 쓰는 경우를 받아 주려고 검사는 240부터)
CAPTION_LENGTH = (240, 400)
EDITED_CAPTION_LENGTH = (200, 400)  # 편집한 글은 문장을 빼서 짧아질 수 있다
CAPTION_BLOCKS = (3, 5)  # 본문 2~4문단 + 친구 태그 줄
CAPTION_EMOJI = (3, 5)
# 본문에 쓰지 않는 말
BANNED_PHRASES = (
    "최고", "1등", "유일", "100%", "최저가", "완벽", "역대급", "무조건", "한입 베어 물", "한 입 베어 물",
    "씹는 맛", "메뉴판", "수제", "사진", "겠어요", "겠죠", "베어 무", "좋더라고요",
)
PROMOTION_ONLY_WORDS = ("할인", "이벤트")  # 프로모션이 없을 때만 금지
DAY_WORDS = ("오늘", "내일", "모레")
FRIEND_WORDS = ("친구", "태그", "공유", "보내")
SPELLING = {
    "되요": "돼요", "됬": "됐", "할께": "할게", "할꺼": "할 거", "몇일": "며칠", "왠만": "웬만", "어떻해": "어떡해",
    "않되": "안 되", "안되요": "안 돼요", "금새": "금세", "오랫만": "오랜만", "일부로": "일부러", "희안": "희한",
    "설겆이": "설거지", "어의없": "어이없", "곰곰히": "곰곰이", "깨끗히": "깨끗이", "번번히": "번번이",
}

_NOT_WORD = regex.compile(r"[^0-9A-Za-z가-힣]")
_BLOCK_SPLIT = regex.compile(r"\n\s*\n")
_DATE_TIME = regex.compile(r"\d{1,2}:\d{2}|\d+\s*월\s*\d+\s*일|\d+\s*시")
_PRICE = regex.compile(r"\d[\d,]*\s*원")
_DETAIL_PLACE_TAG = regex.compile(r"출구|입구|\d")
_SENTENCE_END = regex.compile(r"[.!?。…]+")


def _norm(text: str) -> str:
    return _NOT_WORD.sub("", text)


def store_tag(store_name: str) -> str:
    return "#" + _norm(store_name)


def check_post_caption(
    request: PostRequest, caption: str, hashtags: list[str], *, length: tuple[int, int] = CAPTION_LENGTH
) -> list[Issue]:
    """긴 게시글 하나와 해시태그를 검사한다. 문제가 없으면 빈 목록."""
    issues: list[Issue] = []

    def add(field: str, code: str, message: str) -> None:
        issues.append(Issue(field, code, message))

    body = caption.strip()
    store = request.store
    today = request.today
    featured = today.featured.name

    # 빈 글 (보류). 아래 길이·덩어리·이모지 code는 글 모양 경고라서, 빈 글이 경고만으로 통과하지 않게 따로 알린다
    if not body:
        add("post", "empty", "post 칸이 비어 있습니다")

    # 길이, 덩어리, 마지막 친구 태그 줄
    count = char_count(body)
    if not length[0] <= count <= length[1]:
        add("post", "length", f"글자 수 {count}자 ({length[0]}~{length[1]})")
    blocks = [block for block in _BLOCK_SPLIT.split(body) if block.strip()]
    if not CAPTION_BLOCKS[0] <= len(blocks) <= CAPTION_BLOCKS[1]:
        add("post", "paragraphs", f"덩어리 {len(blocks)}개 (본문 2~4문단 + 친구 태그 줄)")
    if blocks and not any(word in blocks[-1] for word in FRIEND_WORDS):
        add("post", "no_friend_line", "마지막 줄이 친구 태그·공유 줄이 아닙니다")

    # 날짜·시간 숫자, 날을 가리키는 말, 가격 (가게 줄·메뉴 줄로 따로 붙는다)
    if _DATE_TIME.search(body):
        add("post", "date_time_in_body", "본문에 날짜·시간 숫자가 있습니다")
    for word in DAY_WORDS:
        if word in body:
            add("post", "day_word", f"날을 가리키는 말: {word}")
    for price in _PRICE.findall(body):
        add("post", "price_in_body", f"본문에 가격이 있습니다: {price}")

    # 금지 말, '한입' 되풀이
    banned = BANNED_PHRASES + (() if today.promotion else PROMOTION_ONLY_WORDS)
    for word in banned:
        if word in body:
            add("post", "banned_phrase", f"쓰지 않는 말: {word}")
    if body.count("한입") + body.count("한 입") > 1:
        add("post", "hanip_repeat", "'한입'을 되풀이했습니다")

    # 이미지 큰 글자 그대로 되풀이
    copy = _norm(request.engine.sns_copy)
    if copy and copy in _norm(body):
        add("post", "copy_repeat", "이미지 큰 글자를 그대로 되풀이했습니다")

    # 가게 이름·장소 글 전체 (일부를 말로 풀어 쓴 것은 허락), 다른 메뉴
    if _norm(store.name) in _norm(body) or _norm(today.place) in _norm(body):
        add("post", "store_or_place_in_body", "본문에 가게 이름·장소 글이 그대로 있습니다 (따로 붙는다)")
    for menu in store.menus:
        if menu.name != featured and _norm(menu.name) and _norm(menu.name) in _norm(body):
            add("post", "other_menu", f"본문에 다른 메뉴가 있습니다: {menu.name}")

    # 이모지 개수, 맞춤법
    emojis = emoji_count(body)
    if not CAPTION_EMOJI[0] <= emojis <= CAPTION_EMOJI[1]:
        add("post", "emoji_count", f"이모지 {emojis}개 ({CAPTION_EMOJI[0]}~{CAPTION_EMOJI[1]})")
    for wrong, right in SPELLING.items():
        if wrong in body:
            add("post", "spelling", f"맞춤법: {wrong} → {right}")

    # 해시태그 개수·중복. 모자람(글 모양 경고)과 넘침·중복(인스타 한도·같은 태그, 보류)을 다른 code로 나눈다
    if len(hashtags) < schemas.POST_HASHTAGS:
        add("hashtags", "hashtag_too_few", f"해시태그 {len(hashtags)}개 ({schemas.POST_HASHTAGS}개)")
    if len(hashtags) > schemas.POST_HASHTAGS:
        add("hashtags", "hashtag_too_many", f"해시태그 {len(hashtags)}개 (최대 {schemas.POST_HASHTAGS}개)")
    if len(set(hashtags)) != len(hashtags):
        add("hashtags", "hashtag_duplicate", "같은 해시태그가 두 번 이상 있습니다")
    for index, tag in enumerate(hashtags):
        field = f"hashtags[{index}]"
        if not tag.startswith("#") or " " in tag or char_count(tag) > schemas.HASHTAG_MAX:
            add(field, "hashtag_format", f"해시태그 형식: {tag}")
        if has_emoji(tag):
            add(field, "hashtag_emoji", f"해시태그에 이모지: {tag}")
        if _DETAIL_PLACE_TAG.search(tag):
            add(field, "hashtag_detail_place", f"세부 위치 해시태그: {tag}")
    own_tag = store_tag(store.name)
    if own_tag not in hashtags:
        add("hashtags", "store_tag_missing", "가게 이름 태그가 없습니다")
    place = _norm(today.place)
    if not any(tag != own_tag and len(_norm(tag)) >= 2 and _norm(tag) in place for tag in hashtags):
        add("hashtags", "place_tag_missing", "장소 태그가 없습니다")
    return issues


def check_post_extras(request: PostRequest, short_post: str, landing_intro: str) -> list[Issue]:
    """짧은 게시글과 랜딩 소개 글을 검사한다. 문제가 없으면 빈 목록."""
    issues: list[Issue] = []

    def add(field: str, code: str, message: str) -> None:
        issues.append(Issue(field, code, message))

    promotion = request.today.promotion or ""
    for field, text, limit in (
        ("short_post", short_post, schemas.SHORT_POST_MAX),
        ("landing_intro", landing_intro, schemas.LANDING_POST_MAX),
    ):
        if not text.strip():
            add(field, "empty", f"{field} 칸이 비어 있습니다")
            continue
        count = char_count(text.strip())
        if count > limit:
            add(field, "too_long", f"{limit}자 이내여야 합니다 (현재 {count}자)")
        for word in schemas.BANNED_WORDS + schemas.COMPARISON_WORDS:
            if word in text:
                add(field, "exaggeration", f"과장·비교 표현을 쓸 수 없습니다: {word}")
        if _PRICE.search(text):
            add(field, "price_in_body", "가격은 따로 나오므로 쓰지 않습니다")
        for word in schemas.PROMOTION_WORDS:
            if word in text and word not in promotion:
                add(field, "unsupported_promotion", f"프로모션 칸에 없는 할인·이벤트 표현입니다: {word}")
        for percent in sorted(_percents(text) - _percents(promotion)):
            add(field, "unsupported_promotion", f"프로모션 칸에 없는 할인율입니다: {percent}%")
        for first, second in sorted(_bundles(text) - _bundles(promotion)):
            add(field, "unsupported_promotion", f"프로모션 칸에 없는 묶음 이벤트입니다: {first}+{second}")

    # 짧은 게시글: 이모지 1개까지, 해시태그·@태그 금지, 가게 이름·장소 글 금지 (가게 줄로 붙는다)
    if emoji_count(short_post) > schemas.SHORT_POST_EMOJI_MAX:
        # 긴 게시글의 emoji_count(3~5개, 글 모양 경고)와 달리 #74 합의 상한이라 다른 code(보류)로 알린다
        add("short_post", "emoji_max", f"이모지는 {schemas.SHORT_POST_EMOJI_MAX}개까지입니다")
    if "#" in short_post or "@" in short_post:
        add("short_post", "tag_in_body", "해시태그·@태그는 쓰지 않습니다")
    if _norm(request.store.name) in _norm(short_post) or _norm(request.today.place) in _norm(short_post):
        add("short_post", "store_or_place_in_body", "가게 이름·장소는 따로 붙으므로 쓰지 않습니다")

    # 랜딩 소개 글: 2~3문장
    sentences = [part for part in _SENTENCE_END.split(landing_intro) if part.strip()]
    if landing_intro.strip() and not 2 <= len(sentences) <= 3:
        add("landing_intro", "sentence_count", f"2~3문장이어야 합니다 (현재 약 {len(sentences)}문장)")
    return issues
