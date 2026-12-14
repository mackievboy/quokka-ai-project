"""게시글 편집에 넘길 '찾은 곳' (POST /post, 2026-12-13). AI를 쓰지 않는 코드 검사다.

생성한 글(게시글 후보 3개, 짧은 게시글, 랜딩 소개 글)에서 고칠 만한 말을 찾아,
찾은 문장 · 찾은 말 · 이렇게 쓴다(고치는 방향)를 편집에 함께 넘긴다. 글을 버리지 않는다.
금지 이유 대신 '이렇게 쓴다'를 주는 까닭: 편집은 검사가 찾은 곳을 고치는 일이라서 (현경님 12-12).

실험 코드 검사 check_s9 + check_s10·s11·s12 고침을 합친 것이다 (게시글 실험 s20 · 편집 s23이 쓴 판).
  - check_s10: "이렇게 쓴다" 문구 중 없앤 칸을 가리키는 것(HOW_READER_GUESS, HOW_CHEW, HOW_LINK)을 바꿈
  - check_s11: 분위기 말 검사가 기획서에 이미 있는 낱말(맛 말·사장님 말)은 찾지 않음, HOW_SOFT 문구
  - check_s12: '이로 '는 낱말 처음일 때만 찾음 ("사이로", "길이로" 속에서 잡지 않게)
글 모양(길이·문단·이모지 개수 등)은 여기서 보지 않는다. 마지막 결과의 경고는 validators/post.py가 낸다.

find_caption_spots(request, caption) -> 게시글 후보 하나
find_short_spots(request, short_post) -> 짧은 게시글
find_landing_spots(request, landing) -> 랜딩 소개 글
  찾은 곳: [{"sentence", "word", "how"}]
spots_text(spots) -> 편집 프롬프트에 넣는 글
"""

import re

from app.schemas import PostRequest
from app.validators.post import (
    BANNED_PHRASES,
    DAY_WORDS,
    PROMOTION_ONLY_WORDS,
    SPELLING,
    _DATE_TIME,
    _PRICE,
    check_post_extras,
)

Spot = dict[str, str]

# ── 찾은 말 → 이렇게 쓴다 ─────────────────────────────────────────────
HOW_TASTE_DIRECT = "맛과 식감을 바로 말한다."
HOW_FACT = "계정이 알게 된 사실로 말한다."
HOW_RELAY = "같은 사실을 계정이 직접 알려 주듯 사실로 말한다."
HOW_GUESS = "맛·식감을 짐작한 말이면 적힌 사실로 바꿔 말한다. 읽는 사람에게 묻거나 권하는 말이면 그대로 둔다."
HOW_READER_GUESS = (
    "읽는 사람의 반응이나 마음을 짐작한 말이면, [맛·식감 말] + [정도를 키우는 말] 또는 "
    "[그 음식을 가리키는 말] + [계정의 평가] 꼴로 음식을 두고 말하거나, 새 정보가 없으면 뺀다. "
    "가게에 대한 사실이면 적힌 대로 사실로 말한다."
)
HOW_SOFT = "사실을 설명하는 문장이면 기획서와 사장님 이야기에 적힌 그대로 사실로 말한다. 계정의 감탄이면 그대로 둔다."
HOW_IMAGE = "글은 이미지와 함께 올라가니, 음식과 맛을 바로 말한다."
HOW_PART = "음식의 그 부분을 사람들이 부르는 이름으로 부른다."
HOW_PAIR = "함께 먹을 때 어떤 맛인지로 말한다."
HOW_MADE = "만드는 방식은 기획서와 사장님 이야기에 적힌 말로 쓴다. 적힌 것이 없으면 그 말만 뺀다."
HOW_MENU = "메뉴는 코드가 글 아래에 붙이니, 광고할 메뉴의 맛 이야기로 쓴다."
HOW_PROMO = "프로모션이 없으니 그 말은 빼고, 맛이나 들르기 좋은 때로 말한다."
HOW_WORD = "같은 뜻을 이 음식을 아는 사람이 친구에게 말할 때 쓰는 말로 쓴다."
HOW_CHEW = "어떤 식감인지 기획서와 사장님 이야기에 적힌 맛·식감 말로 말한다."
HOW_HANIP = "'한입'은 한 곳에만 두고, 다른 곳은 다른 말로 쓴다."
HOW_DAY = "날짜는 코드가 글 아래에 붙이니, 요일이나 하루 중 때로 말한다."
HOW_TIME = "시간 숫자는 코드가 글 아래에 붙이니, 하루 중 때로 말한다."
HOW_PRICE = "가격은 코드가 글 아래에 붙이니, 가격 말만 뺀다."
HOW_LINK = "앞 문장을 가리키는 말 대신, 가리키던 것을 이름으로 말하거나 그 말을 뺀다."

# 낱말 → 이렇게 쓴다. "한입 베어 물면" 같은 말은 어색하지 않다(현경님 12-12) → 베어 무는 말은 찾지 않는다
_WORD_HOW = {
    "깨물": HOW_TASTE_DIRECT,
    "혀로": HOW_TASTE_DIRECT,
    **{w: HOW_FACT for w in ("좋더라고요", "더라고요", "더라구요", "먹어 보니", "먹어보니", "먹어 봤", "먹어봤", "다녀왔", "저는 ", "제가 ")},
    **{w: HOW_PART for w in ("아래쪽", "위쪽", "아랫부분", "윗부분", "받치는", "받침")},
    **{w: HOW_GUESS for w in ("겠죠", "겠네요")},  # 겠어요는 아래에서 따로 (알겠어요 빼고)
    **{w: HOW_IMAGE for w in ("사진", "이미지")},
    "씹는 맛": HOW_CHEW,
    "메뉴판": HOW_MENU,
    "수제": HOW_MADE,
    "잘 어울": HOW_PAIR,
}
# '이로 '(이빨로 씹는 말)는 낱말 처음일 때만 찾는다 ("사이로 ", "길이로 "는 아님)
_TEETH_WORD = "이로"
_TEETH = re.compile(r"(?<![가-힣])이로 ")

_WILL = re.compile(r"([가-힣]+)\s거예요")  # 앞 낱말 끝 글자에 받침 ㄹ이 있을 때만 (반할 거예요, 좋아할 거예요)
_SEEMS = re.compile(r"[가-힣]+\s것\s같아요")
_SOFT = re.compile(r"제일|가장(?!자리)")
# 앞 문장의 만드는 방식을 가리켜 다음 말에 잇는 꼴: 그렇게 구운 / 이렇게 만든 …
_POINT_LINK = re.compile(r"(?:그렇게|이렇게|그리|이리)\s+[가-힣]*[운든은인힌긴진친린]\s")

# ── 전하는 말투 (낱말 목록 대신 꼴로 찾기) ──────────────────────────────────
_RELAY_SOURCE = ("말씀", "그러시는데", "그러시더라", "그러셨", "귀띔", "피셜", "말로는", "말에 따르면", "얘기로는", "이야기로는")
_RELAY_PATTERNS = (
    # 간접 인용 + 하다: 맛있다고 해요 / 팔린다고 하네요 / 좋다고들 하셨어요 / 추천한다고 하더라고요
    re.compile(r"(?:다|라|자|냐)고\s?(?:들\s?)?(?:해요|해서|했|하네|하셨|하시|하더|하던|합니|하길|하니)"),
    # 들은 말: 맛있다던데 / 줄 선다더라 / 맛있다네요 / 맛있다는데요 / 끝난다면서요 / 맛있답니다
    re.compile(r"(?:다|라)(?:던데|더라|더군|네요|는데|면서)"),
    re.compile(r"[가-힣](?:답니다|랍니다)"),
)
# 줄임꼴: 구우신대요 / 많대요 / 보래요 / 메뉴래요 / 비법이래요 / 많대! (뒤에 문장 끝이 올 때)
_RELAY_SHORT = re.compile(r"([가-힣])(대요|래요|대|래)(?=[\s.!?~,…ㅎㅋ)]|$)")
_SKIP_BEFORE_RAE = ("그", "저")  # 그래요·저래요
_SKIP_BEFORE_DAE = ("기",)  # 기대요
_SKIP_BEFORE_DAE_BARE = ("기", "절", "최", "반", "시", "세", "현", "상", "무", "침", "대")  # 절대·최대·반대 …

# 짧은 게시글·랜딩 소개 글: 서비스 검사(check_post_extras) code → (찾은 것, 이렇게 쓴다)
_SHORT_HOW = {
    "empty": ("빈 글", "광고할 메뉴의 맛과 식감을 1~2문장으로 쓴다."),
    "too_long": ("글자 수", "공백 포함 80자 이내로 줄여 쓴다."),
    "price_in_body": ("가격", HOW_PRICE),
    "unsupported_promotion": ("할인·이벤트", "혜택은 프로모션 칸에 적힌 것만 적힌 그대로 쓴다."),
    "emoji_max": ("이모지", "이모지는 글 끝에 1개만 둔다."),
    "tag_in_body": ("#·@", "해시태그와 @태그는 코드가 따로 붙이니, 그 말만 뺀다."),
    "store_or_place_in_body": ("가게 이름·장소", "가게 이름과 장소는 코드가 글 뒤에 붙이니, 이 글은 맛 이야기로 쓴다."),
}
_LANDING_HOW = {
    "empty": ("빈 글", "광고할 메뉴의 맛이나 식감과 들르면 좋은 때를 2~3문장으로 쓴다."),
    "too_long": ("글자 수", "공백 포함 120자 이내로 줄여 쓴다."),
    "sentence_count": ("문장 수", "2~3문장으로 쓴다."),
    "price_in_body": ("가격", HOW_PRICE),
    "unsupported_promotion": ("할인·이벤트", "혜택은 프로모션 칸에 적힌 것만 적힌 그대로 쓴다."),
}
_WITH_MESSAGE = ("too_long", "sentence_count")  # 몇 자·몇 문장인지 함께 알린다

_SENT = re.compile(r"[^.!?…\n]*[.!?…]*")
_MOOD_ENDINGS = ("스러운", "로운", "하게", "한", "함", "운", "움", "은")


def _has_rieul_final(ch: str) -> bool:
    code = ord(ch) - 0xAC00
    return 0 <= code < 11172 and code % 28 == 8  # 받침 ㄹ (할래요·드실래요는 권하는 말)


def _is_hangul(ch: str) -> bool:
    return "가" <= ch <= "힣"


def relay_words(body: str) -> list[str]:
    """글에서 전하는 말투로 보이는 말을 찾는다."""
    found = [w for w in _RELAY_SOURCE if w in body]
    for pattern in _RELAY_PATTERNS:
        found += [m.group(0) for m in pattern.finditer(body)]
    for m in _RELAY_SHORT.finditer(body):
        before, end = m.group(1), m.group(2)
        if end.startswith("래"):
            if before in _SKIP_BEFORE_RAE or _has_rieul_final(before):
                continue
            # '이래요': 앞에 글자가 붙어 있으면 '비법이래요'(전한 말), 띄어 쓴 '이래요'는 '이렇다'
            if before == "이" and not (m.start() > 0 and _is_hangul(body[m.start() - 1])):
                continue
        elif before in (_SKIP_BEFORE_DAE if end == "대요" else _SKIP_BEFORE_DAE_BARE):
            continue
        found.append(m.group(0))
    return found


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENT.findall(text) if s.strip()]


def _sentence_of(text: str, word: str) -> str:
    for s in _sentences(text):
        if word in s:
            return s
    return word


def owner_notes_text(request: PostRequest) -> str:
    """생성 프롬프트의 '## 사장님 이야기' 부분과 같은 글. 사장님 이야기에 있는 시간 숫자는 허락한다."""
    lines = [f"- {note.kind}: {note.text}" for note in request.brief.owner_notes] or ["없음"]
    return "## 사장님 이야기 (사장님이 쓴 말)\n" + "\n".join(lines)


def _brief_text(request: PostRequest) -> str:
    brief = request.brief
    parts = [brief.product, brief.hero_appeal]
    for items in (brief.unique_features, brief.owner_appeals, brief.food_appeals):
        parts += [item.text for item in items]
    return "\n".join(parts)


def _mood_stems(request: PostRequest) -> list[str]:
    """사장님 분위기와 기획서 mood.ko 마지막 낱말에서 끝을 뗀 줄기 (분위기 낱말이 음식 꾸밈말로 새는지 보기).

    기획서의 제품·특징·매력에 이미 있는 낱말(맛 말·사장님 말)은 찾지 않는다 (check_s11).
    """
    words = []
    if request.today.mood:
        words.append(request.today.mood.strip())
    ko = (request.brief.mood.ko or "").strip()
    if ko:
        words.append(ko.split()[-1])
    stems = []
    for word in words:
        for end in _MOOD_ENDINGS:
            if word.endswith(end) and len(word) - len(end) >= 2:
                word = word[: -len(end)]
                break
        if len(word) >= 2:
            stems.append(word)
    brief_text = _brief_text(request)
    return [stem for stem in stems if stem not in brief_text]


def _word_spots(request: PostRequest, body: str, material: str) -> list[Spot]:
    spots: list[Spot] = []

    def add(word: str, how: str, sentence: str | None = None) -> None:
        sentence, word = sentence or _sentence_of(body, word), word.strip()
        # 같은 문장에서 겹치는 말(예: '좋더라고요'와 '더라고요')이나 고치는 방향이 같은 말(예: '말씀'과 '~대요')은 한 번만
        if not any(s["sentence"] == sentence and (word in s["word"] or s["word"] in word or s["how"] == how) for s in spots):
            spots.append({"sentence": sentence, "word": word, "how": how})

    words = {**_WORD_HOW, **({} if request.today.promotion else {w: HOW_PROMO for w in PROMOTION_ONLY_WORDS})}
    for word, how in words.items():
        if word in body:
            add(word, how)
    for word in relay_words(body):
        add(word, HOW_RELAY)
    for m in _POINT_LINK.finditer(body):
        add(m.group(0).strip(), HOW_LINK)
    if re.search(r"(?<!알)겠어요", body):
        add("겠어요", HOW_GUESS)
    for m in _WILL.finditer(body):
        if _has_rieul_final(m.group(1)[-1]):
            add(m.group(0), HOW_READER_GUESS)
    for m in _SEEMS.finditer(body):
        add(m.group(0), HOW_READER_GUESS)
    for m in _SOFT.finditer(body):
        add(m.group(0), HOW_SOFT)
    for word in BANNED_PHRASES:  # 서비스 금지 말 목록에 새로 생긴 말도 놓치지 않게
        if word in body and word not in words and word != "겠어요":
            add(word, HOW_WORD)
    if body.count("한입") + body.count("한 입") > 1:
        add("한입", HOW_HANIP, "'한입'이 들어간 문장들")
    for word in DAY_WORDS:
        if word in body:
            add(word, HOW_DAY)
    for m in _DATE_TIME.finditer(body):  # 사장님 이야기에 있는 숫자는 허락
        if m.group(0) not in material:
            add(m.group(0), HOW_TIME)
    for price in _PRICE.findall(body):
        add(price, HOW_PRICE)
    for stem in _mood_stems(request):
        if stem in body:
            add(stem, f"'{stem}…'으로 음식을 꾸몄으면 맛과 식감을 나타내는 말로 바꾼다. 글의 분위기를 말한 것이면 그대로 둔다.")
    for wrong, right in SPELLING.items():
        if wrong in body:
            add(wrong, f"맞춤법대로 '{right}'로 쓴다.")
    # '이로 ': 앞의 검사가 같은 문장에 '맛을 바로 말한다'를 이미 줬으면 한 번만
    for sentence in _sentences(body):
        if _TEETH.search(sentence) and not any(
            s["sentence"] == sentence and s["how"] == HOW_TASTE_DIRECT for s in spots
        ):
            spots.append({"sentence": sentence, "word": _TEETH_WORD, "how": HOW_TASTE_DIRECT})
    return spots


def find_caption_spots(request: PostRequest, caption: str) -> list[Spot]:
    """게시글 후보 하나에서 편집에 넘길 곳."""
    return _word_spots(request, caption.strip(), owner_notes_text(request))


def find_short_spots(request: PostRequest, short_post: str) -> list[Spot]:
    """짧은 게시글: 낱말 검사 + 짧은 게시글 규칙(#74 합의: 80자, 이모지 1개, #·@ 없음)."""
    body = short_post.strip()
    spots = _word_spots(request, body, owner_notes_text(request))
    for issue in check_post_extras(request, body, "x. y."):  # 랜딩 글은 여기서 보지 않는다
        if issue.field == "short_post" and issue.code in _SHORT_HOW:
            word, how = _SHORT_HOW[issue.code]
            spots.append({"sentence": body, "word": word, "how": f"{how} ({issue.message})" if issue.code == "too_long" else how})
    return spots


def find_landing_spots(request: PostRequest, landing: str) -> list[Spot]:
    """랜딩 소개 글: 낱말 검사 + 랜딩 규칙(2~3문장, 120자 이내, 가격·없는 혜택 없음)."""
    body = landing.strip()
    spots = _word_spots(request, body, owner_notes_text(request))
    for issue in check_post_extras(request, "짧은 글.", body):  # 짧은 글은 여기서 보지 않는다
        if issue.field == "landing_intro" and issue.code in _LANDING_HOW:
            word, how = _LANDING_HOW[issue.code]
            if any(s["how"] == how for s in spots):  # 낱말 검사가 이미 같은 고칠 곳(가격 등)을 찾았으면 한 번만
                continue
            spots.append({"sentence": body, "word": word, "how": f"{how} ({issue.message})" if issue.code in _WITH_MESSAGE else how})
    return spots


def spots_text(spots: list[Spot]) -> str:
    """편집 프롬프트에 넣는 찾은 곳 목록. 없으면 "없음"."""
    if not spots:
        return "없음"
    return "\n".join(f'- "{s["sentence"]}" → 찾은 말: {s["word"]} / 이렇게 쓴다: {s["how"]}' for s in spots)
