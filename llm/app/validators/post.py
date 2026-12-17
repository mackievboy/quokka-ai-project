"""게시글 검사 (POST /post, 2026-12-11). AI를 쓰지 않는 코드 검사다.

두 가지를 한다.
1. check_post_caption(): 긴 게시글 후보 하나와 해시태그 검사.
   - 마지막 글의 경고(issues)를 낼 때 쓴다.
   - 실험 코드 검사(check_cx68)를 옮긴 것이다. 규칙을 바꾸기 쉽게 숫자와 낱말 목록을 맨 위에 모아 두었다.
   - 12-13 게시글 s20에 맞춤: 길이 200~300자, 이모지 2~3개, 공유 줄에 '저장'도, 금지 말에서 허락한 말은 뺌,
     본문의 가게 이름·장소는 보지 않음(짧은 게시글은 그대로 봄).
   - 편집에 넘길 '찾은 곳'은 validators/post_spots.py가 찾는다.
   - 실험과 다른 점: 글자 수·이모지 수는 앱 기준(화면에 보이는 글자, validators/text.py)으로 센다.
2. check_post_extras(): 짧은 게시글·랜딩 소개 글 검사 (#74 합의: 짧은 게시글 80자, 이모지 1개, 해시태그·@태그 금지).

문제가 있어도 결과를 버리지 않고 Issue 목록을 돌려준다.
"""

import regex

from app import schemas
from app.schemas import PostRequest
from app.validators.rules import Issue, _bundles, _percents
from app.validators.text import char_count, emoji_count, has_emoji

# 긴 게시글 (프롬프트 s20: 5~7문장, 공백 포함 200~300자)
CAPTION_LENGTH = (200, 300)
# 편집한 글: 길이보다 자연스럽고 정확한 문장이 먼저라 짧아지면 짧은 대로 둔다(편집 s22~, 현경님 12-12).
# 그래도 게시글로서 너무 짧은 글은 알린다 (schemas.CAPTION_MIN)
EDITED_CAPTION_LENGTH = (schemas.CAPTION_MIN, 300)
CAPTION_BLOCKS = (3, 5)  # 본문 2~4문단 + 공유 줄
CAPTION_EMOJI = (2, 3)  # 프롬프트 s20: 이모지 2~3개
# 본문에 쓰지 않는 말. 12-12 현경님: 과장 표현(최고·1등 …)은 써도 되고, "한입 베어 물면"은 어색하지 않다.
# "겠어요·겠죠"는 맛을 짐작할 때만 고친다(묻거나 권하는 말은 둔다) → 편집 전 찾은 곳(post_spots)에서만 본다
BANNED_PHRASES = ("씹는 맛", "메뉴판", "수제", "사진", "좋더라고요")
PROMOTION_ONLY_WORDS = ("할인", "이벤트")  # 프로모션이 없을 때만 금지
DAY_WORDS = ("오늘", "내일", "모레")
FRIEND_WORDS = ("친구", "태그", "공유", "보내", "저장")  # 공유 줄: 저장하거나 친구와 나누자고 권하는 한 줄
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
        add("post", "paragraphs", f"덩어리 {len(blocks)}개 (본문 2~4문단 + 공유 줄)")
    if blocks and not any(word in blocks[-1] for word in FRIEND_WORDS):
        add("post", "no_friend_line", "마지막 줄이 저장·공유 줄이 아닙니다")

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

    # 다른 메뉴. 가게 이름·장소는 보지 않는다: 게시글 s20은 권유 안에 장소 이름을 넣고, 편집 s23은 가게를 가게 이름으로도 부른다
    # 메뉴판 이름과 광고 이름이 서로 안에 들어 있으면 같은 메뉴로 보고 뺀다 ("꿀 고구마"↔"고구마", 묶음 "붕어빵"↔"팥붕어빵").
    # 한계: 광고 "떡볶이"일 때 메뉴판의 "떡볶이 세트"도 빠진다. 정상 글이 보류되는 것보다 낫다고 보았다 (#84)
    featured_norm = _norm(featured)
    for menu in store.menus:
        menu_norm = _norm(menu.name)
        if not menu_norm:
            continue
        # 광고 이름이 지우는 글자(중국어·일본어·기호 등)로만 되어 비면 겹침 비교를 하지 않는다. 빈 문자열은 어디에나 들어 있다 (#87 리뷰)
        if featured_norm and (menu_norm in featured_norm or featured_norm in menu_norm):
            continue
        if menu_norm in _norm(body):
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
        # 긴 게시글의 emoji_count(2~3개, 글 모양 경고)와 달리 #74 합의 상한이라 다른 code(보류)로 알린다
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
