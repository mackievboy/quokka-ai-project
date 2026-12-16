"""code 목록 두 가지 (#91 3.2·3.4).

1. EXPLAIN_CODES: explain_* 함수가 돌려줄 수 있는 code 전부. 이 밖의 글은 돌려주지 않는다.
   사장님 입력 원문·모델이 쓴 문장·입력의 key 이름·pydantic 오류 내용은 넣지 않는다 (로그에 남지 않게).
2. KNOWN_ISSUE_CODES: LLM 서버가 응답 issues에 넣는 code (API 표기인 대문자).
   분류·진단에만 쓴다. 이 목록에 없는 code가 와도 validate_response는 False로 하지 않는다.
"""

# ---------------------------------------------------------------------------
# explain_* code
# ---------------------------------------------------------------------------

# 입력 자체
STAGE_UNKNOWN = "stage.unknown"  # stage가 "brief"·"post"가 아님
REQUEST_SCHEMA = "request.schema"  # LLM 서버가 400 INVALID_REQUEST로 거절하는 요청
RESPONSE_SCHEMA = "response.schema"  # 응답 모양이 약속과 다름
CHECK_ERROR = "check.error"  # 검사 중 예상하지 못한 오류 (패키지 버그). 예외 대신 False로 알린다

# /brief 응답
BRIEF_VERSION_MISMATCH = "brief.version.mismatch"
BRIEF_FACT_CODES = (
    "brief.store.name.mismatch",
    "brief.store.category.mismatch",
    "brief.store.intro.mismatch",
    "brief.featured_menu.name.mismatch",
    "brief.featured_menu.price.mismatch",
    "brief.today.place.mismatch",
    "brief.today.start_at.mismatch",
    "brief.today.end_at.mismatch",
    "brief.today.hours_text.mismatch",
    "brief.today.promotion.mismatch",
    "brief.menu_board.mismatch",
    "brief.mood.mismatch",
)

# /post 응답
POST_META_STEPS = "post.meta.steps"  # meta가 생성 → 편집 → 심사 3개가 아님

# post_limits
POST_LIMIT_CODES = (
    "post.empty",
    "short_post.empty",
    "short_post.too_long",
    "short_post.too_many_emoji",
    "short_post.tag_mark",
    "landing_intro.empty",
    "landing_intro.too_long",
    "hashtags.too_many",
    "hashtags.duplicate",
    "hashtags.no_hash",
    "hashtags.space",
    "hashtags.too_long",
    "hashtags.emoji",
)

EXPLAIN_CODES = frozenset(
    (STAGE_UNKNOWN, REQUEST_SCHEMA, RESPONSE_SCHEMA, CHECK_ERROR, BRIEF_VERSION_MISMATCH, POST_META_STEPS)
    + BRIEF_FACT_CODES
    + POST_LIMIT_CODES
)

# ---------------------------------------------------------------------------
# 응답 issues의 code (LLM 서버 0.1.0 기준)
# ---------------------------------------------------------------------------

BRIEF_ISSUE_CODES = frozenset(
    {
        "EMPTY",
        "EXAGGERATION",
        "HERO_NOT_IN_APPEALS",
        "INVALID_BASIS",
        "PRICE_MISMATCH",
        "PRICE_UNPARSABLE",
        "TOO_LONG",
        "TOO_MANY",
        "UNSUPPORTED_PROMOTION",
    }
)

POST_ISSUE_CODES = frozenset(
    {
        "BANNED_PHRASE",
        "COPY_REPEAT",
        "DATE_TIME_IN_BODY",
        "DAY_WORD",
        "EMOJI_COUNT",
        "EMOJI_MAX",
        "EMPTY",
        "EXAGGERATION",
        "FACT_CHECK_FAILED",
        "FACT_UNCHECKED",
        "HANIP_REPEAT",
        "HASHTAG_DETAIL_PLACE",
        "HASHTAG_DUPLICATE",
        "HASHTAG_EMOJI",
        "HASHTAG_FORMAT",
        "HASHTAG_TOO_FEW",
        "HASHTAG_TOO_MANY",
        "IMAGE_UNSUPPORTED_CLAIM",
        "LENGTH",
        "NO_FRIEND_LINE",
        "OTHER_MENU",
        "PARAGRAPHS",
        "PLACE_TAG_MISSING",
        "PRICE_IN_BODY",
        "SENTENCE_COUNT",
        "SPELLING",
        "STORE_OR_PLACE_IN_BODY",
        "STORE_TAG_MISSING",
        "TAG_IN_BODY",
        "TOO_LONG",
        "UNSUPPORTED_PROMOTION",
    }
)

KNOWN_ISSUE_CODES = {"brief": BRIEF_ISSUE_CODES, "post": POST_ISSUE_CODES}
