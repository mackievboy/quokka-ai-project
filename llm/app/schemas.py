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
#   Brief:      Backend·엔진에 주는 모양(계약). 바꾸려면 Backend·이미지 담당과 협의한다.
# ---------------------------------------------------------------------------

BRIEF_VERSION = "v6z6"  # 기획서 판. 프롬프트나 규칙 줄을 바꾸면 올린다 (v6z6: 한 줄 소개 입력, how_to_eat·owner_notes 칸, 음식 이해 매력은 특징 메모)
STORE_INTRO_MAX = 50  # LLM 안전: 가게를 한 문장으로 소개하면 충분 (실험 입력 18~24자). 길면 지시문을 끼워 넣을 공간이 생긴다
BRIEF_OWNER_APPEALS_MAX = 5
BRIEF_FOOD_APPEALS_MAX = 5
BRIEF_VISUAL_APPEALS_MAX = 1  # 이미지 담당 제안: 사진에 없는 모습은 최대 1개, 허락일 뿐 요청이 아님
# 근거 값. unique·owner_appeals는 "묘사", food_appeals는 "음식 이해", visual_appeals는 둘 중 하나
BASIS_OWNER = "묘사"
BASIS_FOOD = "음식 이해"


class BriefStoreInfo(StoreInfo):
    # /brief만 받는 칸. /generate의 StoreInfo는 그대로 둔다 (모르는 칸은 거부).
    # 가게 한 줄 소개 (선택, 사장님 입력). 없으면 프롬프트에 "없음"으로 들어간다.
    intro: Annotated[str | None, _chars(STORE_INTRO_MAX)] = None

    _blank_intro = field_validator("intro", mode="before")(_blank_to_none)


class BriefRequest(AdRequest):
    # /generate와 같은 사장님 입력 + 가게 한 줄 소개(선택). 사진은 받지 않는다 (사진은 이미지 엔진만 본다).
    store: BriefStoreInfo


# LLM 출력 (OpenAI structured output). description은 실험(기획서 v6z2~v6z6 출력 모양)과 글자 하나까지 같게 둔다.
# BasedItem·VisualAppeal·DraftMood는 실험도 이 파일의 것을 그대로 썼다.
class BasedItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(description="내용 (한국어)")
    basis: str = Field(description="근거: 묘사 / 메뉴판 / 음식 이해")


class VisualAppeal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(description="음식 자체의 모습 한 줄")
    shows: str = Field(description="이 모습이 보여 주는 맛·식감")
    basis: str = Field(description="근거: 묘사 / 음식 이해")


class DraftMood(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ko: str | None = Field(description="사장님이 입력한 분위기의 느낌을 이 음식에 붙인 짧은 한국어 구 (입력 없음이면 null)")
    en: str | None = Field(description="ko의 영어 형용사 1~2개 (입력 없음이면 null)")


HowToEatBasis = Literal["묘사", "음식 이해"]
OwnerNoteKind = Literal["먹는 때", "손님 반응", "포장", "숫자", "새 소식"]


class HowToEat(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(description="먹는 법 한 문장 (사장님 말이면 맞춤법·오타만 바로잡아 옮김)")
    basis: HowToEatBasis = Field(description="근거")


class OwnerNote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: OwnerNoteKind = Field(description="종류")
    text: str = Field(description="사장님이 쓴 문장 (맞춤법·오타만 바로잡음)")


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


# Backend·이미지 엔진에 주는 기획서 (계약). 세희님께 보낸 기획서 JSON과 같은 모양이다.
# v6z6에서 store.intro, how_to_eat, owner_notes를 더했다 (Backend·이미지 담당 확인 필요).
class BriefStore(BaseModel):
    name: str
    category: str
    intro: str | None  # 가게 한 줄 소개 (사장님 입력, 없으면 null)


class BriefFeaturedMenu(BaseModel):
    name: str
    price: int | None  # null이면 가격을 쓰지 않는다


class BriefToday(BaseModel):
    place: str
    start_at: AwareDatetime
    end_at: AwareDatetime
    hours_text: str  # 사람이 읽는 영업 시간 (예: 12월 14일(월) 07:30~12:00)
    promotion: str | None


class BriefMenuItem(BaseModel):
    name: str
    price: int | None
    featured: bool  # 광고할 메뉴인지


class BriefMood(BaseModel):
    input: str | None  # 사장님이 입력한 분위기 (없으면 null)
    ko: str | None  # input이 null이면 null
    en: str | None  # input이 null이면 null


class Brief(BaseModel):
    brief_version: str
    store: BriefStore
    featured_menu: BriefFeaturedMenu
    today: BriefToday
    product: str
    unique_features: list[BasedItem]
    hero_appeal: str
    owner_appeals: list[BasedItem]
    food_appeals: list[BasedItem]
    visual_appeals: list[VisualAppeal]
    how_to_eat: HowToEat | None  # 먹는 법 (근거가 "음식 이해"면 이 음식의 일반 이야기, 사장님 추천 아님)
    owner_notes: list[OwnerNote]  # 위 칸에 담기지 않은 사장님 가게 이야기
    menu_board: list[BriefMenuItem]
    mood: BriefMood
    fact_rules: list[str]  # 코드가 넣는 사실 규칙 (prompts/brief_fact_rules.txt)
    creative_rules: list[str]  # 코드가 넣는 창작 규칙 (prompts/brief_creative_rules.txt)


class BriefResponse(BaseModel):
    brief: Brief
    issues: list[IssueItem]
    meta: GenerationMeta


# ---------------------------------------------------------------------------
# 두 단계 흐름 2단계: 게시글 (POST /post, 2026-12-11)
#
# Backend가 보내는 것: 지금 사장님 입력(store·today) + /brief 기획서 + 엔진 결과(큰 글자·콘셉트) + SNS 완성 이미지
# 사실(가게·메뉴·장소·시간·프로모션)은 store·today에서, 매력은 brief에서 가져온다.
# 흐름: 생성(후보 3개 + 짧은 게시글 + 랜딩 글 + 해시태그) → 찾은 곳 → 편집(다섯 글 한 번에) → 심사 → 고르기
# Backend에 돌려주는 것: post, short_post, hashtags, landing_intro, issues, meta (필요한 칸만)
# ---------------------------------------------------------------------------

# 이미지 (SNS 완성 이미지). URL은 받지 않는다(서버가 밖으로 요청하지 않게, SSRF 방지).
# - 형식은 jpeg·png·webp만. media_type만 믿지 않고 파일 머리 바이트로 실제 형식을 확인한다.
# - 크기 상한: 실험 이미지는 1.5MB 안팎이라 넉넉히 5MB. Backend 요청 크기 상한과 함께 맞춘다 (협의 필요).
IMAGE_MAX_BYTES = 5 * 1024 * 1024
# base64는 3바이트를 4글자로 쓴다. 풀기 전에 글자 수로 먼저 막아 큰 입력을 풀지 않는다.
IMAGE_BASE64_MAX = -(-IMAGE_MAX_BYTES // 3) * 4

# Backend를 거쳐 다시 들어오는 기획서·엔진 결과의 글자 수 상한 (LLM 쪽 초안, 협의 필요).
# 실험(기획서 v6p~v6t)에서 product 50~90자, 매력 한 줄 20~45자, mood.ko 15~25자.
BRIEF_PRODUCT_MAX = 300
BRIEF_ITEM_MAX = 150  # 매력·특징·모습 한 줄
BRIEF_MOOD_MAX = 80
BRIEF_UNIQUE_MAX = 5
BRIEF_OWNER_NOTES_MAX = 10  # 사장님 이야기: 묘사(100자)와 한 줄 소개(50자)에서 나오므로 실험에서 1~3개, 넉넉히
# 엔진 결과: 실험에서 큰 글자 6~10자, 콘셉트 150~250자
SNS_COPY_MAX = 50
SNS_CONCEPT_MAX = 800

# 생성 결과 (프롬프트 post_system.txt와 같은 숫자. 검사기가 쓴다)
POST_CANDIDATES = 3
POST_HASHTAGS = 5  # Instagram 게시물당 해시태그 한도 (#74 합의: 생성 5개)
SHORT_POST_MAX = 80  # #74 합의: 최대 80자, 이모지 1개
SHORT_POST_EMOJI_MAX = 1
LANDING_POST_MAX = 120  # 랜딩 소개 글: 70자 안팎, 최대 120자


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
    """/post에 넣는 SNS 완성 이미지.

    경계: 실제 디코딩·픽셀 수·SHA·출처 검증은 Image가 하고, Backend는 검증을 통과한 같은 revision의 파일만 넘긴다.
    여기서는 base64·크기·파일 머리 바이트만 본다. 머리만 맞고 속이 깨진 파일은 걸러지지 않는다.
    """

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

    def data_url(self) -> str:
        return f"data:{self.media_type};base64,{self.data}"


_BriefText = Annotated[str, Field(min_length=1), _chars(BRIEF_ITEM_MAX)]


class BriefItemInput(BaseModel):
    # 기획서의 특징·매력 한 줄. 근거(basis)는 게시글에 쓰지 않으므로 받기만 한다.
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    text: _BriefText


class BriefHowToEatInput(BaseModel):
    # 기획서 v6z6의 먹는 법. 근거는 게시글 프롬프트에서 "사장님 말"인지 "음식 이해"인지 밝히는 데 쓴다.
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    text: _BriefText
    basis: HowToEatBasis


class BriefOwnerNoteInput(BaseModel):
    # 기획서 v6z6의 사장님 이야기 한 줄 (먹는 때·손님 반응·포장·숫자·새 소식)
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    kind: OwnerNoteKind
    text: _BriefText


class BriefMoodInput(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    ko: Annotated[str, Field(min_length=1), _chars(BRIEF_MOOD_MAX)] | None = None  # 사장님 분위기 입력이 없으면 null


class PostBriefInput(BaseModel):
    # /brief가 돌려준 기획서 전체를 그대로 받는다. 게시글에 쓰는 칸만 길이·개수를 검사하고 나머지 칸은 버린다.
    # (LLM이 만든 글이지만 Backend를 거쳐 다시 들어오므로 입력으로 검사한다. 가게·메뉴·장소·시간은 store·today를 쓴다)
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    product: Annotated[str, Field(min_length=1), _chars(BRIEF_PRODUCT_MAX)]
    unique_features: Annotated[list[BriefItemInput], Field(max_length=BRIEF_UNIQUE_MAX)]
    owner_appeals: Annotated[list[BriefItemInput], Field(max_length=BRIEF_OWNER_APPEALS_MAX)]
    food_appeals: Annotated[list[BriefItemInput], Field(max_length=BRIEF_FOOD_APPEALS_MAX)]
    hero_appeal: _BriefText
    mood: BriefMoodInput
    # v6z6에서 더한 칸. v6w 이전 기획서에는 없으므로 없으면 "없음"으로 본다.
    how_to_eat: BriefHowToEatInput | None = None
    owner_notes: Annotated[list[BriefOwnerNoteInput], Field(max_length=BRIEF_OWNER_NOTES_MAX)] = []


class EngineResult(BaseModel):
    # 이미지 엔진(세희님)이 만든 SNS 광고의 글
    model_config = _INPUT_CONFIG

    sns_copy: Annotated[str, Field(min_length=1), _chars(SNS_COPY_MAX)]  # 이미지에 크게 들어간 광고 문구
    sns_concept: Annotated[str, Field(min_length=1), _chars(SNS_CONCEPT_MAX)]  # 이미지를 어떤 장면으로 만들었는지


class PostRequest(BaseModel):
    model_config = _INPUT_CONFIG

    store: StoreInfo  # 지금 매장 정보
    today: TodayBusiness  # 지금 영업 정보 (기획서를 만든 뒤 바뀌었을 수 있다)
    brief: PostBriefInput
    engine: EngineResult
    image: ImageInput  # SNS 완성 이미지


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


# Backend에 주는 응답 (계약)
class CallMeta(BaseModel):
    step: Literal["generate", "judge", "edit"]
    model: str
    elapsed_seconds: float
    input_tokens: int
    output_tokens: int


class PostResponse(BaseModel):
    post: str  # 긴 게시글 본문 (편집 끝 + 친구 태그 줄). 가게 줄·메뉴·해시태그는 게시할 때 붙인다
    short_post: str  # 짧은 게시글 (캐러셀용)
    hashtags: list[str]
    landing_intro: str
    issues: list[IssueItem]
    meta: list[CallMeta]  # 실제로 부른 LLM 호출마다 하나 (생성·편집·심사 3개)
