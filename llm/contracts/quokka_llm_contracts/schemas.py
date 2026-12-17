# /brief·/post 요청·응답 모델과 제한 숫자 (Backend와 주고받는 계약)
#
# - llm/app/schemas.py에서 옮겼다 (#91 협의안 2절). LLM 서버는 app/schemas.py로 다시 내보내 쓴다.
#   LLM 출력 전용 모델(BriefDraft, PostDraft …)과 옛 /generate 모델은 app/schemas.py에 남는다.
# - 클래스 docstring과 Field description은 OpenAI structured output 요청에 그대로 실려
#   매 호출 토큰을 쓴다. 개발자용 설명은 이렇게 주석(#)으로 쓰고,
#   description에는 모델이 알아야 할 말만 짧게 쓴다. (BasedItem 등은 LLM 출력에도 쓰인다)
# - 입력 제한은 API가 받는 순간 이 스키마에서 검사한다. 출력 스키마는 결과의 "모양"만 정한다.

import base64
import binascii
from datetime import timedelta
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

from quokka_llm_contracts.text import char_count, graphemes, has_emoji

# ---------------------------------------------------------------------------
# 제한값 (2026-11-27 결정, 실험하면서 바꿀 수 있음)
#
# 글자 수 세는 기준 (2026-11-27 결정): 공백 포함, 화면에 보이는 글자 기준. 이모지 1개 = 1자.
#   사장님이 화면에서 센 글자 수와 서버가 센 글자 수가 같아야 헷갈리지 않는다.
#   파이썬 len()은 이모지를 2자 이상으로 셀 수 있어, 입력 글자 수는 text.py
#   (regex 라이브러리 \X)로 센다. 그래서 입력 칸에는 Field(max_length) 대신 _chars()를 쓴다.
#   Frontend(Intl.Segmenter)·Backend도 같은 기준이어야 하므로 shared/contracts/에서 맞춘다.
#
# 이모지 허용 (2026-11-27 결정)
#   금지: 가게 이름·메뉴 이름·장소(입력) → 포스터에 Pillow로 합성되는데 포스터 글꼴에 이모지가 없으면 □로 깨진다.
#   허용: 메뉴 묘사·분위기·프로모션(입력) → 포스터에 직접 나오지 않는 LLM 참고용.
#   입력 금지 칸은 이 스키마가 거부한다(_chars(emoji=False)).
#   Frontend는 입력할 때 막고 안내하고, 서버는 마지막 방어로 거부한다.
#
# 제한값의 이유는 네 가지 중 하나 이상이다.
#   출처: 값을 처음 만든 곳의 한도
#   화면: 한 줄 글자 수 ≈ 쓸 수 있는 폭 ÷ 글자 크기 (한글은 한 글자 폭 ≈ 글자 크기)
#         휴대폰: 폭 360dp - 좌우 여백 16dp×2 = 328dp, 본문 16sp → 한 줄 약 20자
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

# 출력: 해시태그 한 개 ('#' 포함)
HASHTAG_MAX = 20  # 화면: '#' 포함 20자, 모바일 한 줄


# ---------------------------------------------------------------------------
# 입력 스키마 공통
# ---------------------------------------------------------------------------

# 공통 설정
# - extra="forbid": 스키마에 없는 칸(예: 오타 'promotin')이 오면 조용히 버리지 않고 거부한다.
#   선택 칸 오타를 버리면 사장님이 적은 할인이 광고에서 말없이 빠진다.
# - str_strip_whitespace: 앞뒤 공백을 지운다. 공백만 있는 필수 칸은 min_length=1에서 걸린다.
_INPUT_CONFIG = ConfigDict(extra="forbid", str_strip_whitespace=True)
# 응답 모델: 모르는 칸이 있으면 거절한다 (안쪽·바깥쪽 같은 규칙, #96 리뷰).
# 칸을 늘리면 패키지 두 번째 자리 버전을 올리고, Backend는 /health 버전이 같을 때만 쓴다 (#91 4·5절).
# 서버가 응답을 만들 때는 영향이 없다. 값은 바꾸지 않으므로 공백 정리도 하지 않는다.
_RESPONSE_CONFIG = ConfigDict(extra="forbid")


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


# ---------------------------------------------------------------------------
# 응답 공통
#
# 규칙 위반(issues)이 있어도 성공(200)으로 돌려준다. 결과를 버리지 않고
# 사장님이 미리보기에서 보고 고치거나 다시 생성하게 한다 (4단계 A안).
# ---------------------------------------------------------------------------


class IssueItem(BaseModel):
    model_config = _RESPONSE_CONFIG

    field: str  # 문제가 있는 칸 (예: "hashtags[2]", "image_prompt.positive")
    code: str  # 문제 종류 고정 이름 (예: "TOO_LONG")
    message: str  # 사람이 읽는 설명


class GenerationMeta(BaseModel):
    model_config = _RESPONSE_CONFIG

    # 비용·속도 기록용 (llm/AGENTS.md 실제 호출 기록 규칙)
    model: str
    elapsed_seconds: float
    input_tokens: int
    output_tokens: int


# ---------------------------------------------------------------------------
# 두 단계 흐름 1단계: 기획서 (POST /brief, 2026-12-11)
#
# 사장님 입력 → LLM이 다시 써서 기획서 → Backend가 보관하고 이미지 엔진(세희님)에 넘긴다.
# LLM은 사진을 보지 않는다. 장소·시간·프로모션도 LLM에 넣지 않고 코드가 기획서에 그대로 붙인다.
# Brief: Backend·엔진에 주는 모양(계약). 바꾸려면 Backend·이미지 담당과 협의한다.
# LLM 출력 모양(BriefDraft)은 프롬프트와 한 쌍이라 app/schemas.py에 있다.
# ---------------------------------------------------------------------------

BRIEF_VERSION = "v6z6"  # 기획서 판. 프롬프트나 규칙 줄을 바꾸면 올린다 (v6z6: 한 줄 소개 입력, how_to_eat·owner_notes 칸, 음식 이해 매력은 특징 메모)
STORE_INTRO_MAX = 50  # LLM 안전: 가게를 한 문장으로 소개하면 충분 (실험 입력 18~24자). 길면 지시문을 끼워 넣을 공간이 생긴다
BRIEF_OWNER_APPEALS_MAX = 5
BRIEF_FOOD_APPEALS_MAX = 5


class BriefStoreInfo(StoreInfo):
    # /brief만 받는 칸. /generate·/post의 StoreInfo는 그대로 둔다 (모르는 칸은 거부).
    # 가게 한 줄 소개 (선택, 사장님 입력). 없으면 프롬프트에 "없음"으로 들어간다.
    intro: Annotated[str | None, _chars(STORE_INTRO_MAX)] = None

    _blank_intro = field_validator("intro", mode="before")(_blank_to_none)


class BriefRequest(BaseModel):
    # 사장님 입력(매장 정보 + 오늘 영업 정보) + 가게 한 줄 소개(선택). 사진은 받지 않는다 (사진은 이미지 엔진만 본다).
    # 옛 /generate의 AdRequest와 같은 칸이다. AdRequest는 패키지에 넣지 않으므로 물려받지 않고 같은 칸을 둔다.
    model_config = _INPUT_CONFIG

    store: BriefStoreInfo  # 매장 정보 (DB) + 한 줄 소개
    today: TodayBusiness  # 오늘 영업 정보 (사장님 입력)


# 기획서 안의 칸. LLM 출력(BriefDraft)에도 같은 모양을 쓴다.
# description은 실험(기획서 v6z2~v6z6 출력 모양)과 글자 하나까지 같게 둔다.
class BasedItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(description="내용 (한국어)")
    basis: str = Field(description="근거: 묘사 / 메뉴판 / 음식 이해")


class VisualAppeal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(description="음식 자체의 모습 한 줄")
    shows: str = Field(description="이 모습이 보여 주는 맛·식감")
    basis: str = Field(description="근거: 묘사 / 음식 이해")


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


# Backend·이미지 엔진에 주는 기획서 (계약). 세희님께 보낸 기획서 JSON과 같은 모양이다.
# v6z6에서 store.intro, how_to_eat, owner_notes를 더했다 (Backend·이미지 담당 확인 필요).
class BriefStore(BaseModel):
    model_config = _RESPONSE_CONFIG

    name: str
    category: str
    intro: str | None  # 가게 한 줄 소개 (사장님 입력, 없으면 null)


class BriefFeaturedMenu(BaseModel):
    model_config = _RESPONSE_CONFIG

    name: str
    price: int | None  # null이면 가격을 쓰지 않는다


class BriefToday(BaseModel):
    model_config = _RESPONSE_CONFIG

    place: str
    start_at: AwareDatetime
    end_at: AwareDatetime
    hours_text: str  # 사람이 읽는 영업 시간 (예: 12월 14일(월) 07:30~12:00)
    promotion: str | None


class BriefMenuItem(BaseModel):
    model_config = _RESPONSE_CONFIG

    name: str
    price: int | None
    featured: bool  # 광고할 메뉴인지


class BriefMood(BaseModel):
    model_config = _RESPONSE_CONFIG

    input: str | None  # 사장님이 입력한 분위기 (없으면 null)
    ko: str | None  # input이 null이면 null
    en: str | None  # input이 null이면 null


class Brief(BaseModel):
    model_config = _RESPONSE_CONFIG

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
    model_config = _RESPONSE_CONFIG

    brief: Brief
    issues: list[IssueItem]
    meta: GenerationMeta


# ---------------------------------------------------------------------------
# 두 단계 흐름 2단계: 게시글 (POST /post, 2026-12-11)
#
# Backend가 보내는 것: 지금 사장님 입력(store·today) + /brief 기획서 + 엔진 결과(큰 글자·콘셉트) + SNS 완성 이미지
# 사실(가게·메뉴·장소·시간·프로모션)은 store·today에서, 매력은 brief에서 가져온다.
# Backend에 돌려주는 것: post, short_post, hashtags, landing_intro, issues, meta (필요한 칸만)
# LLM 출력 모양(PostDraft·PostJudgement·PostEditBatch)은 app/schemas.py에 있다.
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


# Backend에 주는 응답 (계약)
class CallMeta(BaseModel):
    model_config = _RESPONSE_CONFIG

    step: Literal["generate", "judge", "edit"]
    model: str
    elapsed_seconds: float
    input_tokens: int
    output_tokens: int


class PostResponse(BaseModel):
    model_config = _RESPONSE_CONFIG

    post: str  # 긴 게시글 본문 (편집 끝 + 친구 태그 줄). 가게 줄·메뉴·해시태그는 게시할 때 붙인다
    short_post: str  # 짧은 게시글 (캐러셀용)
    hashtags: list[str]
    landing_intro: str
    issues: list[IssueItem]
    meta: list[CallMeta]  # 실제로 부른 LLM 호출마다 하나 (생성·편집·심사 3개)
