"""게시에 꼭 지켜야 하는 제한 (#91 3.3).

issues와 따로 본다. 글 모양 목표(긴 게시글 200~300자, 랜딩 2~3문장, 해시태그 5개보다 적음)와
내용 경고(과장·가격·근거 없는 할인·사실 심사)는 여기서 보지 않는다. 그것은 응답 issues로 남는다.

글자 수는 화면에 보이는 글자로 센다 (text.char_count). 앞뒤 공백은 LLM 서버 검사처럼 빼고 센다.
"""

from quokka_llm_contracts.schemas import (
    HASHTAG_MAX,
    LANDING_POST_MAX,
    POST_HASHTAGS,
    SHORT_POST_EMOJI_MAX,
    SHORT_POST_MAX,
    PostResponse,
)
from quokka_llm_contracts.text import char_count, emoji_count, has_emoji


def post_limit_codes(response: PostResponse) -> list[str]:
    """제한을 어긴 code 목록. 모두 지켰으면 빈 목록. 같은 code는 한 번만 넣는다."""
    codes: list[str] = []

    def add(code: str) -> None:
        if code not in codes:
            codes.append(code)

    # 긴 게시글: 비어 있지 않음. 글자 수 상한은 두지 않는다 (인스타 2,200자는 게시 단계에서 최종 글로 본다)
    if not response.post.strip():
        add("post.empty")

    # 짧은 게시글: 80자 이하, 이모지 1개 이하, #·@ 없음
    short = response.short_post
    if not short.strip():
        add("short_post.empty")
    else:
        if char_count(short.strip()) > SHORT_POST_MAX:
            add("short_post.too_long")
        if emoji_count(short) > SHORT_POST_EMOJI_MAX:
            add("short_post.too_many_emoji")
        if "#" in short or "@" in short:
            add("short_post.tag_mark")

    # 랜딩 소개 글: 120자 이하
    landing = response.landing_intro
    if not landing.strip():
        add("landing_intro.empty")
    elif char_count(landing.strip()) > LANDING_POST_MAX:
        add("landing_intro.too_long")

    # 해시태그: 5개 이하, 서로 다름, 각각 #으로 시작·띄어쓰기 없음·# 포함 20자 이하·이모지 없음
    tags = response.hashtags
    if len(tags) > POST_HASHTAGS:
        add("hashtags.too_many")
    if len(set(tags)) != len(tags):
        add("hashtags.duplicate")
    for tag in tags:
        if not tag.startswith("#"):
            add("hashtags.no_hash")
        # 띄어쓰기뿐 아니라 줄바꿈·탭도 태그를 끊으므로 모든 공백 문자를 본다
        if any(ch.isspace() for ch in tag):
            add("hashtags.space")
        if char_count(tag) > HASHTAG_MAX:
            add("hashtags.too_long")
        if has_emoji(tag):
            add("hashtags.emoji")
    return codes
