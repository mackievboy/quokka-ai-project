# LLM 서비스의 입력·출력 스키마 (LLM 내부용 초안)
#
# - Backend와 주고받는 공식 계약은 shared/contracts/에서 합의한 뒤 이 파일을 맞춘다.
#   입력 제한값은 Backend DB 칸 크기·Frontend 폼 검사와 같아야 하므로 그때 함께 맞춘다.
# - 클래스 docstring과 Field description은 OpenAI structured output 요청에 그대로 실려
#   매 호출 토큰을 쓴다. 개발자용 설명은 이렇게 주석(#)으로 쓰고,
#   description에는 모델이 알아야 할 말만 짧게 쓴다.
# - 입력 제한은 API가 받는 순간 이 스키마에서 검사한다.
#   출력 제한(글자 수·개수·형식·입력과의 일치)은 프롬프트로 안내하고 app/validators/(검수기)에서 검사한다.
#   출력 스키마는 결과의 "모양"만 정한다.
# - /brief·/post 요청·응답 모델과 입력 제한값은 검증 패키지(llm/contracts, #91)로 옮겼다.
#   Backend도 같은 패키지로 검사한다. 이 파일은 그 이름들을 그대로 다시 내보내므로
#   `from app.schemas import PostRequest`, `schemas.SHORT_POST_MAX`처럼 전과 같이 쓴다.
#   여기 남은 것: LLM 출력 전용 모델(BriefDraft, PostDraft …), 옛 /generate 모델, 출력 제한·규칙 단어.

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# 한국 시간(+09:00 고정)은 영업 시간 표기와 같은 값을 쓰도록 패키지에서 가져온다.
from quokka_llm_contracts.facts import KST  # noqa: F401

# 패키지로 옮긴 계약 (다시 내보내기). 제한값 설명은 llm/contracts/quokka_llm_contracts/schemas.py에 있다.
from quokka_llm_contracts.schemas import (  # noqa: F401
    BRIEF_FOOD_APPEALS_MAX,
    BRIEF_ITEM_MAX,
    BRIEF_MOOD_MAX,
    BRIEF_OWNER_APPEALS_MAX,
    BRIEF_OWNER_NOTES_MAX,
    BRIEF_PRODUCT_MAX,
    BRIEF_UNIQUE_MAX,
    BRIEF_VERSION,
    BUSINESS_HOURS_MAX,
    CATEGORY_MAX,
    GRAPHEME_CODEPOINTS_MAX,
    HASHTAG_MAX,
    IMAGE_BASE64_MAX,
    IMAGE_MAX_BYTES,
    LANDING_POST_MAX,
    MENU_DESCRIPTION_MAX,
    MENU_NAME_MAX,
    MENUS_MAX,
    MOOD_MAX,
    PLACE_MAX,
    POST_HASHTAGS,
    PRICE_MAX,
    PRICE_MIN,
    PROMOTION_MAX,
    SHORT_POST_EMOJI_MAX,
    SHORT_POST_MAX,
    SNS_CONCEPT_MAX,
    SNS_COPY_MAX,
    STORE_INTRO_MAX,
    STORE_NAME_MAX,
    BasedItem,
    Brief,
    BriefFeaturedMenu,
    BriefHowToEatInput,
    BriefItemInput,
    BriefMenuItem,
    BriefMood,
    BriefMoodInput,
    BriefOwnerNoteInput,
    BriefRequest,
    BriefResponse,
    BriefStore,
    BriefStoreInfo,
    BriefToday,
    CallMeta,
    EngineResult,
    FeaturedMenu,
    GenerationMeta,
    HowToEat,
    HowToEatBasis,
    ImageInput,
    IssueItem,
    MenuItem,
    OwnerNote,
    OwnerNoteKind,
    PostBriefInput,
    PostRequest,
    PostResponse,
    StoreInfo,
    TodayBusiness,
    VisualAppeal,
)

# ---------------------------------------------------------------------------
# 출력 제한값 (2026-11-27 결정). 이유 표기는 패키지 schemas.py 머리 주석과 같다.
#   이모지: ad_title·promo_copy·hashtags 금지(포스터 글꼴에서 깨짐), instagram_caption은 CAPTION_EMOJI_MAX개 이내,
#   landing_intro 허용. 출력은 app/validators/rules.py가 검사한다.
# ---------------------------------------------------------------------------

# 출력 (프롬프트 안내·검수기 검사용. 출력 스키마에는 넣지 않는다)
AD_TITLE_MAX = 12  # 화면: 포스터 제목 약 80px(가정) → 960÷80 = 12자 한 줄
PROMO_COPY_MAX = 20  # 화면: 홍보 문구 약 48px(가정) → 960÷48 = 20자 한 줄
#   ↑ 포스터 글자 크기는 가정값이다. Pillow 합성 담당(이미지 팀)과 맞춰야 한다.
CAPTION_MIN = 150  # 플랫폼: 너무 짧으면 게시글로서 정보가 부족함
CAPTION_MAX = 500  # 플랫폼: 한도 2,200자보다 훨씬 짧게, 끝까지 읽히는 길이
CAPTION_HEAD = 125  # 플랫폼: 가게 이름·장소·시간은 "더 보기"로 접히기 전 앞부분에 둔다
CAPTION_EMOJI_MAX = 3  # 화면: 이모지는 눈에 띄게 돕지만 많으면 스팸처럼 보임
HASHTAGS_MIN = 5  # 플랫폼: 한도는 30개지만 많으면 스팸처럼 보여 보통 5~10개
HASHTAGS_MAX = 10
LANDING_INTRO_SENTENCES = (2, 3)  # 화면: baseline은 2~3문장. 한 줄(20자)과 비교 실험 예정
LANDING_INTRO_MAX = 120  # 화면: 20자×6줄, 첫 화면 안에 들어가도록
PROMPT_POSITIVE_WORDS_MAX = 60  # 이미지 모델: SD 계열은 77토큰 단위로 읽어 길면 뒷부분이 약해짐
PROMPT_NEGATIVE_WORDS_MAX = 40


# 규칙 단어 (2026-11-27 결정). 프롬프트(system.txt)와 검수기가 같은 목록을 쓴다.
# 과장 표현: 근거를 확인할 수 없는 최상급·단정 표현
BANNED_WORDS = ("최고", "1등", "유일", "100%", "최저가", "완벽", "역대급", "무조건")
# 가격 비교: 다른 가게와 비교할 근거가 없음 (system.txt 사실 규칙의 예시와 같음)
COMPARISON_WORDS = ("제일 싼", "가장 싼")
# 할인·이벤트를 뜻하는 말: 프로모션 칸에 같은 말이 있을 때만 허용한다.
# "무료"는 0원 메뉴가 있을 때도 허용한다.
# 할인율(10%)·묶음 이벤트(1+1)는 숫자까지 비교하므로 rules.py에서 따로 검사한다.
PROMOTION_WORDS = ("할인", "이벤트", "증정", "무료", "쿠폰")
# 프로모션 대상·조건 (PR #14 Frontend 리뷰). 할인·이벤트를 말하는 문장에서
# 프로모션 칸과 다른 대상을 쓰거나, 프로모션의 대상을 빼면 rules.py가 알린다.
# 띄어쓰기를 빼고 비교한다 ("첫 방문" = "첫방문"). 목록에 없는 대상은 잡지 못한다.
PROMOTION_TARGET_WORDS = (
    "학생", "대학생", "직장인", "어린이", "어르신", "군인", "커플", "가족", "회원", "단골",
    "첫 방문", "선착순", "포장", "현금",
)
# 대상 단어를 품고 있지만 대상이 아닌 말. 찾기 전에 지운다 ("포장마차" ≠ 포장 손님).
PROMOTION_TARGET_EXCLUDED = ("포장마차",)
# 대상을 넓히는 말. 같은 묶음의 말이 프로모션 칸에 있을 때만 허용한다.
PROMOTION_BROAD_WORDS = (
    ("전 고객", "모든 고객", "모든 손님", "누구나", "전원"),  # 모든 사람
    ("전 메뉴", "모든 메뉴"),  # 모든 메뉴
)
# negative 필수 단어 (빈 배경 생성용, 2026-11-27 이미지 담당 결정 PR #8)
# - 빈 배경에 음식·그릇·사람이 생기지 않게: 음식은 원본 사진에서 오려 붙인다.
# - 새로 생기는 광고 문구·추가 로고를 막는다 (이미지 담당 의견, PR #6).
# - 잡다한 장면을 막는다: 제품이 주인공 (2026-11-27 결정, 프롬프트 v4).
#   소품은 가장자리에 1~2개 허용하므로 "props"는 넣지 않는다.
NEGATIVE_REQUIRED = (
    "food", "dishes", "plates", "cups", "people", "hands", "clutter",
    "advertising text", "captions", "extra logos", "watermark", "gibberish text",
)

# 이미지 프롬프트에 쓰지 않는 카메라 각도·구도 말 (2026-11-27 결정, 프롬프트 v4).
# 사장님 사진의 촬영 각도를 알 수 없어서, 배경 각도를 정하면 붙인 음식과 어긋난다.
ANGLE_WORDS = ("top-down", "overhead", "bird's-eye", "close-up", "eye level", "eye-level", "wide angle", "low angle")


# ---------------------------------------------------------------------------
# 입력 스키마: Backend → LLM
# ---------------------------------------------------------------------------

# 옛 /generate 입력. 칸(StoreInfo·TodayBusiness)은 패키지 것을 쓴다.
# extra="forbid": 모르는 칸 거부, str_strip_whitespace: 앞뒤 공백 지움 (패키지 입력 모델과 같은 설정).
class AdRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    store: StoreInfo  # 매장 정보 (DB)
    today: TodayBusiness  # 오늘 영업 정보 (사장님 입력)


# ---------------------------------------------------------------------------
# 출력 스키마: LLM이 만드는 결과 (OpenAI structured output)
#
# OpenAI strict 모드 조건: 모든 칸 필수, extra="forbid"(additionalProperties: false).
# 글자 수 제한은 넣지 않는다. 지켜진다는 보장이 없고, 스키마에서 거부하면 결과가 통째로
# 버려져 어디가 틀렸는지 알 수 없다. 위 출력 제한값으로 검수기에서 검사한다.
# ---------------------------------------------------------------------------


class ImagePrompt(BaseModel):
    model_config = ConfigDict(extra="forbid")

    positive: str = Field(description="ComfyUI 긍정 프롬프트(영어). 이미지에 나와야 할 것")
    negative: str = Field(description="ComfyUI 부정 프롬프트(영어). 이미지에 나오면 안 되는 것")


# LLM이 한 번에 만들어 내는 광고 콘텐츠.
# 필드 순서가 곧 모델이 쓰는 순서다. 분석·콘셉트를 먼저 쓰게 해서 나머지 문구와
# 이미지 프롬프트가 같은 방향을 따르게 한다 (이전 프로젝트 이미지 실험에서 효과 확인).
#
# 포스터 구성 (2026-11-26 팀 결정, 2026-11-27 확정):
# - ComfyUI는 글자 없는 공통 베이스 이미지를 만든다.
# - 인스타 포스터: 이미지 팀이 Pillow로 가게 이름, 광고 문구(ad_title + promo_copy),
#   가격, 장소, 시간을 합성한다. 가격·장소·시간·가게 이름은 입력 데이터를 그대로 쓴다.
# - 앱 썸네일: 베이스 이미지 또는 원본 사진 (글자 없음)
# - 랜딩페이지: 베이스 이미지 + 웹 UI 정보
class AdContent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # 내부용: 사장님·손님에게 보여주지 않는다.
    analysis: str = Field(description="입력에서 파악한 강조할 점과 그 근거")
    concept: str = Field(description="광고의 톤, 배경, 조명 방향")

    # 광고 문구 = 광고 제목 + 한 줄 홍보 문구 (포스터에 합성)
    ad_title: str = Field(description="포스터에 크게 들어갈 짧은 광고 제목")
    promo_copy: str = Field(description="광고 제목 아래에 들어갈 한 줄 홍보 문구")

    # 인스타그램 (게시 기능은 baseline 이후 구현)
    instagram_caption: str = Field(description="인스타그램 게시글 본문. 해시태그는 넣지 않는다")
    hashtags: list[str] = Field(description="해시태그 목록. 각 항목은 #으로 시작")

    # 랜딩페이지
    landing_intro: str = Field(description="랜딩페이지 소개 문구")

    # 이미지 팀 전달용
    image_prompt: ImagePrompt = Field(description="글자 없는 광고 베이스 이미지용 프롬프트")


# ---------------------------------------------------------------------------
# API 응답 (POST /generate, baseline 6단계, 2026-11-27)
#
# LLM 쪽 초안이다. Backend와 shared/contracts/에서 합의하면 이 모양을 맞춘다.
# 규칙 위반(issues)이 있어도 성공(200)으로 돌려준다. 결과를 버리지 않고
# 사장님이 미리보기에서 보고 고치거나 다시 생성하게 한다 (4단계 A안).
# 오류 응답은 Backend 공개 조회 상세안(PR #20 8.7절)의 후보 모양을 따른다:
#   {"error": {"code": "대문자 이름", "message": "안전한 안내", "fields": [입력 칸]}}
# code는 대문자로 쓴다. issues의 code도 같은 표기로 맞춘다.
# ---------------------------------------------------------------------------


class GenerateResponse(BaseModel):
    content: AdContent
    issues: list[IssueItem]
    meta: GenerationMeta


class ErrorDetail(BaseModel):
    code: str  # INVALID_REQUEST / UNAUTHORIZED / INTERNAL_ERROR / SERVICE_UNAVAILABLE / GENERATION_REFUSED
    message: str  # code마다 정해진 안내 문장. API 키·외부 오류 원문·사장님 입력은 넣지 않는다
    fields: list[str]  # 문제가 있는 입력 칸 (예: "today.promotion"). 칸을 특정할 수 없으면 빈 목록
    # 재시도 여부 칸은 두지 않는다. 재시도 가능성은 Frontend·Backend 합의 사항이다 (PR #20).


class ErrorResponse(BaseModel):
    error: ErrorDetail


# ---------------------------------------------------------------------------
# 두 단계 흐름 1단계: 기획서 (POST /brief, 2026-12-11)
#
# 사장님 입력 → LLM이 다시 써서 기획서 → Backend가 보관하고 이미지 엔진(세희님)에 넘긴다.
# LLM은 사진을 보지 않는다. 장소·시간·프로모션도 LLM에 넣지 않고 코드가 기획서에 그대로 붙인다.
#
# 두 겹으로 나눈다.
#   BriefDraft: LLM 출력 모양. 프롬프트(prompts/brief_system.txt)와 한 쌍이라 함께 바뀔 수 있다.
#   Brief:      Backend·엔진에 주는 모양(계약, 패키지). 바꾸려면 Backend·이미지 담당과 협의한다.
# ---------------------------------------------------------------------------

BRIEF_VISUAL_APPEALS_MAX = 1  # 이미지 담당 제안: 사진에 없는 모습은 최대 1개, 허락일 뿐 요청이 아님
# 근거 값. unique·owner_appeals는 "묘사", food_appeals는 "음식 이해", visual_appeals는 둘 중 하나
BASIS_OWNER = "묘사"
BASIS_FOOD = "음식 이해"


# LLM 출력 (OpenAI structured output). description은 실험(기획서 v6z2~v6z6 출력 모양)과 글자 하나까지 같게 둔다.
# BasedItem·VisualAppeal·HowToEat·OwnerNote는 기획서(계약)와 같은 모양이라 패키지에 있다.
class DraftMood(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ko: str | None = Field(description="사장님이 입력한 분위기의 느낌을 이 음식에 붙인 짧은 한국어 구 (입력 없음이면 null)")
    en: str | None = Field(description="ko의 영어 형용사 1~2개 (입력 없음이면 null)")



class BriefDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product: str = Field(description="상품 소개 한두 문장 (한국어)")
    unique: list[BasedItem] = Field(description="이 가게만의 특징, 근거 묘사 (없으면 빈 목록)")
    owner_appeals: list[BasedItem] = Field(description="사장님 입력에서 찾은 매력 최대 5개 (없으면 빈 목록)")
    food_appeals: list[BasedItem] = Field(
        description="음식 이해로 찾은 매력 최대 5개, owner_appeals에 없는 것만 (없으면 빈 목록)"
    )
    hero_appeal: str = Field(description="사게 만드는 힘이 가장 큰 매력 하나의 text를 글자 그대로")
    visual_appeals: list[VisualAppeal] = Field(
        description="hero_appeal의 맛·식감이 담긴 음식의 모습 최대 1개 (없으면 빈 목록)"
    )
    how_to_eat: HowToEat | None = Field(description="이 음식을 먹는 고유한 방법 하나 (없으면 null)")
    owner_notes: list[OwnerNote] = Field(
        description="위 칸에 담기지 않은 사장님 가게 이야기: 먹는 때, 손님 반응, 포장, 숫자, 새 소식 (없으면 빈 목록)"
    )
    mood: DraftMood


# ---------------------------------------------------------------------------
# 두 단계 흐름 2단계: 게시글 (POST /post, 2026-12-11)
#
# Backend가 보내는 것: 지금 사장님 입력(store·today) + /brief 기획서 + 엔진 결과(큰 글자·콘셉트) + SNS 완성 이미지
# 사실(가게·메뉴·장소·시간·프로모션)은 store·today에서, 매력은 brief에서 가져온다.
# 흐름: 생성(후보 3개 + 짧은 게시글 + 랜딩 글 + 해시태그) → 찾은 곳 → 편집(다섯 글 한 번에) → 심사 → 고르기
# Backend에 돌려주는 것: post, short_post, hashtags, landing_intro, issues, meta (필요한 칸만)
# ---------------------------------------------------------------------------

# 생성 결과 (프롬프트 post_system.txt와 같은 숫자. 검사기가 쓴다)
POST_CANDIDATES = 3


# LLM 출력 (생성·심사·편집). 프롬프트와 한 쌍이라 함께 바뀔 수 있다. Backend에는 보내지 않는다.
class PostAppeal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    appeal: str = Field(description="기획서에 적힌 매력")
    kind: Literal["구성", "맛·식감", "관계"] = Field(description="매력의 종류")
    in_image: Literal["쓰임", "안 쓰임"] = Field(description="이미지 속 모습이나 큰 글자에 드러나 있는지")
    obvious: Literal["당연함", "알릴 만함"] = Field(description="그 음식이면 당연히 그런 것인지")


class PostInputRead(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lettering: list[str] = Field(description="정보 글자를 뺀 광고 글자")
    appeals: list[PostAppeal] = Field(description="기획서의 매력 전부와 쓰는 법")
    fact_check: list[str] = Field(description="디자인 팀이 더한 것 중 근거 없는 주장")


class PostCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approach: str = Field(description="이 후보가 무엇을 앞세워 어떻게 썼는지 한 줄")
    instagram_caption: str = Field(description="인스타그램 게시글")


class PostDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    input_read: PostInputRead
    candidates: list[PostCandidate] = Field(description="서로 다른 게시글 후보 3개")
    hashtags: list[str] = Field(description="해시태그 5개")
    short_post: str = Field(description="짧은 게시글 (80자 이내)")
    landing_intro: str = Field(description="랜딩페이지 소개 글 (2~3문장)")


class JudgeWeakPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quote: str = Field(description="고칠 문장 그대로")
    problem: str = Field(description="어떤 기준에서 왜 약한지")


class JudgeScore(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    fact_pass: bool
    fact_issues: list[str]
    connect: int = Field(description="문장 잇기 1~10")
    opening: int = Field(description="첫 문장 1~10")
    concrete: int = Field(description="구체성 1~10")
    unity: int = Field(description="한 줄기 1~10")
    taste: int = Field(description="맛 1~10")
    natural: int = Field(description="말 1~10")
    reason: str
    weak_points: list[JudgeWeakPoint]


class JudgeExtraFact(BaseModel):
    # 함께 올릴 짧은 게시글·랜딩 소개 글의 사실 심사 (점수 없음, judge_s17)
    model_config = ConfigDict(extra="forbid")
    id: str = Field(description="short 또는 landing")
    fact_pass: bool
    fact_issues: list[str]


class PostJudgement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scores: list[JudgeScore]
    extras: list[JudgeExtraFact] = Field(description="함께 올릴 글(short, landing)마다 사실 심사")
    best: str
    best_reason: str


class EditChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    before: str = Field(description="원래 문장 그대로")
    after: str = Field(description="고친 문장. 뺐으면 빈 글자")
    why: str


class EditKept(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quote: str
    reason: str


class PostEditItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(description="글 id 그대로 (c1, c2, c3, short, landing)")
    changes: list[EditChange]
    kept: list[EditKept]
    caption: str = Field(description="고친 글 전체")


class PostEditBatch(BaseModel):  # 편집 한 번에 글 다섯 개 (게시글 후보 3개, 짧은 게시글, 랜딩 소개 글)
    model_config = ConfigDict(extra="forbid")
    edits: list[PostEditItem] = Field(description="받은 글마다 하나, 받은 순서대로")
