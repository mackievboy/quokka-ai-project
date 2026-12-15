"""글자 세기 도구: 화면에 보이는 글자 수와 이모지.

글자 수는 화면에 보이는 글자 기준으로 센다 (2026-11-27 결정, 이모지 1개 = 1자).
파이썬 len()은 코드포인트를 세서 👨‍👩‍👧를 5자, 🇰🇷를 2자로 센다.
regex 라이브러리의 \\X는 화면에 보이는 글자 하나(grapheme)씩 잘라 준다.
Frontend는 Intl.Segmenter로 같은 기준을 써야 한다 (shared/contracts/ 협의 항목).
LLM 서버와 Backend가 같은 세는 법을 쓰도록 이 패키지에 둔다. LLM 서버는 app/validators/text.py로 다시 내보내 쓴다.
"""

import regex

_GRAPHEME = regex.compile(r"\X")

# 화면에 이모지 모양으로 보이는 것만 이모지로 본다.
# - Emoji_Presentation: 기본이 이모지 모양인 문자 (😀 🔥)
# - Extended_Pictographic + U+FE0F: 이모지 모양으로 바꿔 쓴 문자 (❤️)
# - Regional_Indicator: 국기 (🇰🇷)
# - U+20E3: 숫자 키캡 (1️⃣)
# ©, ™, ★, ❤(FE0F 없음)처럼 글자 모양으로 보이는 기호는 이모지로 보지 않는다.
#   가게 이름의 ©·™ 같은 기호가 이모지로 잘못 거부되지 않게 하려는 것이다.
_EMOJI = regex.compile(r"\p{Emoji_Presentation}|\p{Extended_Pictographic}️|\p{Regional_Indicator}|⃣")


def graphemes(text: str) -> list[str]:
    """화면에 보이는 글자 단위로 자른다."""
    return _GRAPHEME.findall(text)


def char_count(text: str) -> int:
    """화면에 보이는 글자 수 (공백 포함)."""
    return len(graphemes(text))


def head(text: str, limit: int) -> str:
    """앞에서부터 화면 기준 limit자."""
    return "".join(graphemes(text)[:limit])


def emoji_count(text: str) -> int:
    """이모지 개수. 👨‍👩‍👧처럼 여러 문자로 된 이모지도 1개로 센다."""
    return sum(1 for grapheme in graphemes(text) if _EMOJI.search(grapheme))


def has_emoji(text: str) -> bool:
    return emoji_count(text) > 0
