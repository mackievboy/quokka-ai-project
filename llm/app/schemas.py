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

import base64
import binascii
from datetime import timedelta, timezone
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.validators.text import char_count, graphemes, has_emoji

# ---------------------------------------------------------------------------
# 제한값 (2026-11-27 결정, 실험하면서 바꿀 수 있음)
#
# 글자 수 세는 기준 (2026-11-27 결정): 공백 포함, 화면에 보이는 글자 기준. 이모지 1개 = 1자.
#   사장님이 화면에서 센 글자 수와 서버가 센 글자 수가 같아야 헷갈리지 않는다.
#   파이썬 len()은 이모지를 2자 이상으로 셀 수 있어, 입력 글자 수는 app/validators/text.py
#   (regex 라이브러리 \X)로 센다. 그래서 입력 칸에는 Field(max_length) 대신 _chars()를 쓴다.
#   Frontend(Intl.Segmenter)·Backend도 같은 기준이어야 하므로 shared/contracts/에서 맞춘다.
#
# 이모지 허용 (2026-11-27 결정)
#   금지: 가게 이름·메뉴 이름·장소(입력), ad_title·promo_copy(출력)
#         → 포스터에 Pillow로 합성되는데 포스터 글꼴에 이모지가 없으면 □로 깨진다.
#   금지: hashtags(출력) → 깨진 태그 방지, 가게 이름·장소 태그 검사를 단순하게.
#   허용: 메뉴 묘사·분위기·프로모션(입력) → 포스터에 직접 나오지 않는 LLM 참고용.
#   허용: instagram_caption(CAPTION_EMOJI_MAX개 이내), landing_intro(웹 화면은 이모지를 잘 보여 줌).
#   입력 금지 칸은 이 스키마가 거부하고(_chars(emoji=False)), 출력은 app/validators/rules.py가 검사한다.
#   Frontend는 입력할 때 막고 안내하고, 서버는 마지막 방어로 거부한다.
#
# 제한값의 이유는 네 가지 중 하나 이상이다.
#   출처: 값을 처음 만든 곳의 한도
#   화면: 한 줄 글자 수 ≈ 쓸 수 있는 폭 ÷ 글자 크기 (한글은 한 글자 폭 ≈ 글자 크기)
#         휴대폰: 폭 360dp - 좌우 여백 16dp×2 = 328dp, 본문 16sp → 한 줄 약 20자
#         인스타 이미지: 1080px - 좌우 여백 60px×2 = 960px
#   LLM 안전·비용: 입력이 길면 토큰 비용이 늘고 지시문을 끼워 넣을 공간이 생긴다
#   플랫폼: 인스타그램 한도 (게시글 2,200자, 해시태그 30개, 피드는 앞부분만 보이고 "더 보기"로 접힘)
# ---------------------------------------------------------------------------

# 입력: 매장 정보 (DB)
STORE_NAME_MAX = 30  # 출처: 국세청 상호 등록 한도 (띄어쓰기·영문 병기·괄호 포함 30자)
CATEGORY_MAX = 10  # 화면: 목록에서 고르는 값이라 짧고, 모바일 한 줄에 들어가도록 넉넉히 10자
MENUS_MAX = 10  # 출처: 푸드트럭은 메뉴 종류가 많지 않음
MENU_NAME_MAX = 20  # 화면: 랜딩 "이름 ··· 가격" 한 줄에서 가격(약 7자)을 빼면 12~13자, 길어도 두 줄
PRICE_MIN = 0  # 출처: 시식·서비스 메뉴 등 0원 메뉴 허용
PRICE_MAX = 1_000_000  # 출처: 0 하나 더 붙은 오타 방지
MENU_DESCRIPTION_MAX = 100  # LLM 안전: 강조할 근거는 2~3문장이면 충분 (광고할 메뉴의 묘사)

# 입력: 오늘 영업 정보 (사장님 입력)
PLACE_MAX = 40  # 화면: 지도 핀 카드·랜딩에서 두 줄(20자×2) 안에 끝나도록
BUSINESS_HOURS_MAX = timedelta(hours=24)  # 출처: 자정 넘는 영업은 허용, 날짜 잘못 고른 실수는 차단
MOOD_MAX = 20  # LLM 안전: 프리셋 약 5자, 자유 입력도 10자 안팎. 그보다 길면 지시문일 가능성이 큼
PROMOTION_MAX = 100  # LLM 안전: 할인·이벤트 2~3개가 들어가는 길이
# 화면 글자 하나(grapheme)를 이루는 코드포인트 수 상한 (입력 칸 공통).
# 가장 긴 보통 이모지도 10개 이내다 (예: 👩🏽‍❤️‍💋‍👨🏻 = 10개, 👨‍👩‍👧‍👦 = 7개).
GRAPHEME_CODEPOINTS_MAX = 10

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
HASHTAG_MAX = 20  # 화면: '#' 포함 20자, 모바일 한 줄
LANDING_INTRO_SENTENCES = (2, 3)  # 화면: baseline은 2~3문장. 한 줄(20자)과 비교 실험 예정
LANDING_INTRO_MAX = 120  # 화면: 20자×6줄, 첫 화면 안에 들어가도록
PROMPT_POSITIVE_WORDS_MAX = 60  # 이미지 모델: SD 계열은 77토큰 단위로 읽어 길면 뒷부분이 약해짐
PROMPT_NEGATIVE_WORDS_MAX = 40

# 한국 시간. 한국은 서머타임이 없어 +09:00 고정값으로 충분하다.
# (zoneinfo("Asia/Seoul")은 Windows에서 tzdata 패키지가 추가로 필요하다)
KST = timezone(timedelta(hours=9), "KST")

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

# 공통 설정
# - extra="forbid": 스키마에 없는 칸(예: 오타 'promotin')이 오면 조용히 버리지 않고 거부한다.
#   선택 칸 오타를 버리면 사장님이 적은 할인이 광고에서 말없이 빠진다.
# - str_strip_whitespace: 앞뒤 공백을 지운다. 공백만 있는 필수 칸은 min_length=1에서 걸린다.
_INPUT_CONFIG = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _blank_to_none(value: object) -> object:
    # 선택 칸의 빈 문자열("", "   ")을 "없음"(None)으로 통일한다.
    # 프롬프트 단계에서 ""와 None을 따로 처리하지 않아도 된다.
    if isinstance(value, str) and not value.strip():
        return None
    return value


def _chars(limit: int, *, emoji: bool = True) -> AfterValidator:
    # 화면 기준 글자 수 제한. emoji=False면 이모지도 거부한다(포스터에 합성되는 칸).
    def check(value: str | None) -> str | None:
        if value is None:
            return value
        # 글자 하나에 붙는 결합 문자 수를 제한한다 (PR #14 백엔드 리뷰).
        # "가" 뒤에 결합 부호를 10만 개 붙여도 화면 기준으로는 1자라 글자 수 제한을 통과하고,
        # 그대로 프롬프트에 들어가 토큰 비용이 커진다.
        # 먼저 원문 길이(코드포인트)를 글자 수 상한 × 글자당 상한으로 막고, 글자마다 다시 확인한다.
        if len(value) > limit * GRAPHEME_CODEPOINTS_MAX:
            raise ValueError(f"입력이 너무 깁니다 (원문 최대 {limit * GRAPHEME_CODEPOINTS_MAX}자)")
        if any(len(grapheme) > GRAPHEME_CODEPOINTS_MAX for grapheme in graphemes(value)):
            raise ValueError(f"글자 하나에 결합 문자가 너무 많습니다 (글자당 최대 {GRAPHEME_CODEPOINTS_MAX}개)")
        count = char_count(value)
        if count > limit:
            raise ValueError(f"최대 {limit}자입니다 (현재 {count}자, 화면 기준)")
        if not emoji and has_emoji(value):
            raise ValueError("이모지는 쓸 수 없습니다 (포스터 글꼴에서 깨짐)")
        return value

    return AfterValidator(check)


class MenuItem(BaseModel):
    # 가게 전체 메뉴 (DB). 이름과 가격만 받는다 (2026-11-27 결정).
    # 묘사·대표 표시는 날마다 정하는 광고할 메뉴(FeaturedMenu)로 옮겼다.
    model_config = _INPUT_CONFIG

    name: Annotated[str, Field(min_length=1), _chars(MENU_NAME_MAX, emoji=False)]
    # 가격은 DB에는 필수지만 광고 생성에는 선택이다. 표시 여부는 규칙으로 정한다.
    # strict: 정수만 받는다. 기본(lax)은 false→0, true→1, "1000"→1000으로 바꿔 받아
    # 잘못된 요청이 "무료"·"1원" 같은 허위 가격이 된다 (PR #12 Backend 리뷰).
    price: Annotated[int | None, Field(strict=True, ge=PRICE_MIN, le=PRICE_MAX)] = None


class StoreInfo(BaseModel):
    model_config = _INPUT_CONFIG

    name: Annotated[str, Field(min_length=1), _chars(STORE_NAME_MAX, emoji=False)]
    category: Annotated[str, Field(min_length=1), _chars(CATEGORY_MAX)]
    menus: Annotated[list[MenuItem], Field(min_length=1, max_length=MENUS_MAX)]


class FeaturedMenu(BaseModel):
    # 오늘 광고할 메뉴 (2026-11-27 결정). 포스터의 제품 이름이자 사진 속 음식.
    # 사장님이 날마다 정한다. 등록된 메뉴에서 불러오든 직접 쓰든 같은 모양으로 온다.
    # 전체 메뉴에 없는 이름도 받는다 (예: 팥붕어빵·슈붕어빵을 묶어 "붕어빵"으로 광고).
    model_config = _INPUT_CONFIG

    name: Annotated[str, Field(min_length=1), _chars(MENU_NAME_MAX, emoji=False)]
    # 비우면(null·생략) 메뉴 가격을 쓰지 않는다 (다른 메뉴 가격도 포함, 2026-11-27 결정). 0은 무료.
    # strict: 정수만 받는다. false가 0(무료)으로 바뀌면 숨길 가격까지 드러난다 (PR #12 Backend 리뷰).
    price: Annotated[int | None, Field(strict=True, ge=PRICE_MIN, le=PRICE_MAX)] = None
    # 강조할 점의 근거 (선택). 없으면 LLM은 메뉴 이름에서 꾸밈말을 찾는다.
    description: Annotated[str | None, _chars(MENU_DESCRIPTION_MAX)] = None

    _blank_description = field_validator("description", mode="before")(_blank_to_none)


class TodayBusiness(BaseModel):
    model_config = _INPUT_CONFIG

    featured: FeaturedMenu  # 오늘 광고할 메뉴 (필수)
    place: Annotated[str, Field(min_length=1), _chars(PLACE_MAX, emoji=False)]
    # 시간대가 붙은 시각만 받는다 (예: 2026-11-27T17:00:00+09:00).
    # 서버(GCP)와 로컬 PC의 시간대가 달라도 한국 시간이 틀리지 않게 하려는 것이다.
    # 사람이 읽는 형태("11월 27일(금) 17:00~22:00")로 바꾸는 일은 코드가 한다.
    start_at: AwareDatetime
    end_at: AwareDatetime
    # 분위기: 프리셋 선택 또는 자유 입력. LLM에는 같은 문자열로 전달된다.
    mood: Annotated[str | None, _chars(MOOD_MAX)] = None
    # 할인·이벤트: 여기 적힌 것만 광고에 쓴다.
    promotion: Annotated[str | None, _chars(PROMOTION_MAX)] = None

    _blank_optional = field_validator("mood", "promotion", mode="before")(_blank_to_none)

    @model_validator(mode="after")
    def _check_hours(self) -> "TodayBusiness":
        duration = self.end_at - self.start_at
        if duration <= timedelta(0):
            raise ValueError("종료 시각은 시작 시각보다 뒤여야 합니다")
        if duration > BUSINESS_HOURS_MAX:
            raise ValueError("영업 시간은 최대 24시간입니다")
        return self


class AdRequest(BaseModel):
    model_config = _INPUT_CONFIG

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


class IssueItem(BaseModel):
    field: str  # 문제가 있는 칸 (예: "hashtags[2]", "image_prompt.positive")
    code: str  # 문제 종류 고정 이름, 대문자 (예: "TOO_LONG")
    message: str  # 사람이 읽는 설명


class GenerationMeta(BaseModel):
    # 비용·속도 기록용 (llm/AGENTS.md 실제 호출 기록 규칙)
    model: str
    elapsed_seconds: float
    input_tokens: int
    output_tokens: int


class GenerateResponse(BaseModel):
    content: AdContent
    issues: list[IssueItem]
    meta: GenerationMeta


class ErrorDetail(BaseModel):
    code: str  # INVALID_REQUEST / INTERNAL_ERROR / SERVICE_UNAVAILABLE / GENERATION_REFUSED
    message: str  # code마다 정해진 안내 문장. API 키·외부 오류 원문·사장님 입력은 넣지 않는다
    fields: list[str]  # 문제가 있는 입력 칸 (예: "today.promotion"). 칸을 특정할 수 없으면 빈 목록
    # 재시도 여부 칸은 두지 않는다. 재시도 가능성은 Frontend·Backend 합의 사항이다 (PR #20).


class ErrorResponse(BaseModel):
    error: ErrorDetail


# ===========================================================================
# 두 단계 흐름 (2026-12-08, LLM 쪽 초안. Backend·이미지 담당과 합의 전)
#
#   1단계 POST /brief: 사장님 입력 + 원본 사진 → 기획서(Brief)
#     → Backend가 기획서를 보관하고, 이미지 담당의 디자인 엔진이 이미지와 글자를 만든다.
#   2단계 POST /post: 사장님 입력 + 완성 이미지 + 기획서의 매력·조각 → 게시글·랜딩·해시태그
#
# LLM 서비스는 아무것도 저장하지 않는다. 2단계에 필요한 1단계 결과는 Backend가 다시 넘긴다.
# 기존 POST /generate(AdRequest → AdContent)는 Backend(PR #49)가 쓰고 있어 그대로 둔다.
# ===========================================================================

# 이미지 입력 (2026-12-08 결정: JSON 안에 base64로 받는다)
# - 외부 주소(URL)를 받지 않는다: 서버가 남의 주소를 대신 열면 SSRF 위험이 생긴다.
#   R2 주소로 받는 방식은 R2 업로드 주체가 정해지면 다시 협의한다.
# - 형식은 jpeg·png·webp만 받는다. media_type만 믿지 않고 파일 머리 바이트로 실제 형식을 확인한다.
# - 크기 상한: 실험 이미지(원본 사진·완성 이미지)는 1.5MB 안팎이라 넉넉히 5MB.
#   Backend 요청 크기 상한(llm_client max_request_bytes)과 함께 맞춘다.
IMAGE_MAX_BYTES = 5 * 1024 * 1024
# base64는 3바이트를 4글자로 쓴다. 풀기 전에 글자 수로 먼저 막아 큰 입력을 풀지 않는다.
IMAGE_BASE64_MAX = -(-IMAGE_MAX_BYTES // 3) * 4
IMAGE_MEDIA_TYPES = ("image/jpeg", "image/png", "image/webp")

# 2단계 입력으로 돌아오는 기획서 조각 (LLM이 만든 글이지만 Backend를 거쳐 다시 들어오므로 입력으로 검사한다)
# 실험(brief_v4d) 결과: appeal 120~240자, 조각은 칸마다 3~4개, 하나에 25자 안팎.
BRIEF_APPEAL_MAX = 400
BRIEF_FRAGMENTS_MAX = 6  # 때·누구·마음 칸마다 최대 개수
BRIEF_FRAGMENT_MAX = 40  # 조각 하나의 글자 수


def _magic_type(data: bytes) -> str | None:
    # 파일 머리 바이트로 실제 형식을 알아낸다.
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


class ImageInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_type: Literal["image/jpeg", "image/png", "image/webp"]
    # base64 글자 (data: 접두어 없이). 줄바꿈·공백 없는 표준 base64만 받는다.
    data: Annotated[str, Field(min_length=1, max_length=IMAGE_BASE64_MAX)]

    @model_validator(mode="after")
    def _check_image(self) -> "ImageInput":
        try:
            raw = base64.b64decode(self.data, validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("이미지 base64 형식이 아닙니다") from None
        if len(raw) > IMAGE_MAX_BYTES:
            raise ValueError(f"이미지는 최대 {IMAGE_MAX_BYTES // (1024 * 1024)}MB입니다")
        if _magic_type(raw) != self.media_type:
            raise ValueError("이미지 실제 형식이 media_type과 다릅니다")
        return self


class BriefRequest(BaseModel):
    # 1단계 입력: 사장님 입력 + 원본 사진
    model_config = _INPUT_CONFIG

    store: StoreInfo
    today: TodayBusiness
    photo: ImageInput  # 사장님이 올린 원본 사진


class Experience(BaseModel):
    model_config = ConfigDict(extra="forbid")

    when: list[str] = Field(description="이 음식이 생각나는 때 3~5개 (짧은 말)")
    who: list[str] = Field(description="누구와·누구를 위해 2~4개 (짧은 말)")
    feeling: list[str] = Field(description="그때의 마음 3~5개 (짧은 말)")


class Brief(BaseModel):
    # 1단계 출력 (실험 brief_v4d). 필드 순서가 모델이 쓰는 순서다.
    # keep·visual·mood는 디자인 엔진용(영어), appeal·experience는 엔진과 2단계 글이 함께 쓴다.
    model_config = ConfigDict(extra="forbid")

    keep: list[str] = Field(description="지켜야 할 상품 모습 (영어 구절)")
    visual: list[str] = Field(description="사진에서 보이는 먹음직스러운 점 (영어 구절 2~3개)")
    appeal: str = Field(description="음식의 매력 (한국어)")
    experience: Experience
    mood: str = Field(description="사장님 분위기 입력의 영어 (없으면 없음)")


_Fragment = Annotated[str, Field(min_length=1), _chars(BRIEF_FRAGMENT_MAX)]
_Fragments = Annotated[list[_Fragment], Field(min_length=1, max_length=BRIEF_FRAGMENTS_MAX)]


class ExperienceInput(BaseModel):
    # 2단계 입력으로 돌아오는 조각. 1단계 출력과 같은 모양에 길이 제한을 더했다.
    model_config = _INPUT_CONFIG

    when: _Fragments
    who: _Fragments
    feeling: _Fragments


class PostRequest(BaseModel):
    # 2단계 입력: 사장님 입력 + 완성 이미지 + 1단계 기획서의 매력·조각
    model_config = _INPUT_CONFIG

    store: StoreInfo
    today: TodayBusiness
    image: ImageInput  # 디자인 엔진이 완성한 광고 이미지
    appeal: Annotated[str, Field(min_length=1), _chars(BRIEF_APPEAL_MAX)]
    experience: ExperienceInput


class ImageRead(BaseModel):
    # 2단계: 글을 쓰기 전에 완성 이미지를 먼저 읽는다 (내부용, 사장님·손님에게 보이지 않음)
    model_config = ConfigDict(extra="forbid")

    lettering: list[str] = Field(description="이미지 속 한글 글자 덩어리 (보이는 그대로, 큰 것부터)")
    scene: str = Field(description="이미지에 보이는 것 한두 문장")
    message: str = Field(description="이미지가 전하는 생각과 감정 한 문장")
    fact_check: list[str] = Field(description="입력에 근거 없는 글자 속 주장 (없으면 빈 목록)")


class PostContent(BaseModel):
    # 2단계 출력 (실험 글 v19b). image_read를 먼저 써서 글이 이미지에 맞게 한다.
    model_config = ConfigDict(extra="forbid")

    image_read: ImageRead
    instagram_caption: str = Field(description="인스타그램 게시글")
    landing_intro: str = Field(description="랜딩페이지 소개 문구")
    hashtags: list[str] = Field(description="해시태그 5개")

# 두 단계 출력 검사 기준 (프롬프트 brief_system.txt·post_system.txt에 쓴 숫자와 같다. 검수기가 쓴다)
POST_CAPTION_LENGTH = (250, 400)  # 게시글 전체(맨 끝 정보 포함) 글자 수
POST_INFO_MARK = "📍"  # 맨 끝 정보: 가게 이름·장소·시간 줄
POST_MENU_MARK = "•"  # 맨 끝 정보: 메뉴 줄 ("• 메뉴 이름 가격")
BRIEF_FRAGMENT_COUNTS = {"when": (3, 5), "who": (2, 4), "feeling": (3, 5)}  # 기획서 조각 칸마다 개수


class BriefResponse(BaseModel):
    # POST /brief 응답. 모양은 GenerateResponse와 같다 (content만 Brief).
    content: Brief
    issues: list[IssueItem]
    meta: GenerationMeta


class PostResponse(BaseModel):
    # POST /post 응답. 모양은 GenerateResponse와 같다 (content만 PostContent).
    content: PostContent
    issues: list[IssueItem]
    meta: GenerationMeta
