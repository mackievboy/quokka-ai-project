"""광고 콘텐츠 생성.

처음 생성은 OpenAI 호출 1번으로 AdContent의 모든 필드를 만든다 (2026-11-27 결정).
분석·콘셉트를 먼저 쓰게 해서 문구와 이미지 프롬프트의 방향을 맞추기 위해서다.

흐름: AdRequest → render_prompts() → 클라이언트(진짜 OpenAI 또는 가짜) → JSON 글
      → AdContent 검사 → GenerationResult
결과가 스키마에 맞는지는 두 겹으로 지킨다.
  1. OpenAI 구조화 출력(strict)에 AdContent 스키마를 넘겨 그 모양으로만 답하게 한다.
  2. 받은 JSON 글을 generate_ad()가 AdContent로 다시 검사한다.
     클라이언트는 JSON 글만 돌려주고 검사는 항상 여기서 하므로, 가짜 클라이언트로
     확인한 검사 동작이 실제 호출에도 똑같이 적용된다.
글자 수·금지어 같은 내용 검사는 app/validators/(4단계)에서 한다.
"""

import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from string import Template
from typing import NamedTuple, Protocol

import openai

# SDK 내부 함수(이름이 _로 시작)다. pydantic 모델을 OpenAI strict 모드에 맞는 스키마로
# 바꿔 준다($ref 풀기 등). requirements.txt에서 openai를 <4로 묶어 깨질 위험을 줄였다.
from openai.lib._parsing._responses import type_to_text_format_param
from pydantic import BaseModel, ValidationError

# 영업 시간 표기는 검증 패키지(llm/contracts)에 있다. 기획서 hours_text 확인과 같은 함수를 쓴다 (#91)
from quokka_llm_contracts.facts import format_business_hours  # caption·post·prompt도 여기서 가져간다

from app import schemas
from app.schemas import AdContent, AdRequest, ImagePrompt, MenuItem, TodayBusiness

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "prompts"

# system.txt의 $빈칸에 채울 값. 숫자와 규칙 단어는 schemas.py 상수 한곳에서만 정한다.
# 검수기(app/validators/rules.py)도 같은 상수를 쓰므로 프롬프트와 검사가 어긋나지 않는다.
LIMITS = {
    "banned_words": ", ".join(schemas.BANNED_WORDS),
    "negative_required": ", ".join(schemas.NEGATIVE_REQUIRED),
    "angle_words": ", ".join(schemas.ANGLE_WORDS),
    "ad_title_max": schemas.AD_TITLE_MAX,
    "promo_copy_max": schemas.PROMO_COPY_MAX,
    "caption_min": schemas.CAPTION_MIN,
    "caption_max": schemas.CAPTION_MAX,
    "caption_head": schemas.CAPTION_HEAD,
    "caption_emoji_max": schemas.CAPTION_EMOJI_MAX,
    "hashtags_min": schemas.HASHTAGS_MIN,
    "hashtags_max": schemas.HASHTAGS_MAX,
    "hashtag_max": schemas.HASHTAG_MAX,
    "landing_sentences_min": schemas.LANDING_INTRO_SENTENCES[0],
    "landing_sentences_max": schemas.LANDING_INTRO_SENTENCES[1],
    "landing_intro_max": schemas.LANDING_INTRO_MAX,
    "positive_words_max": schemas.PROMPT_POSITIVE_WORDS_MAX,
    "negative_words_max": schemas.PROMPT_NEGATIVE_WORDS_MAX,
}

MOOD_NONE = "입력 없음 (가게·메뉴·장소를 분석해서 정할 것)"
DESCRIPTION_NONE = "없음 (메뉴 이름에서 꾸밈말을 찾을 것)"
# 광고할 메뉴 가격을 비우면 메뉴 가격을 쓰지 않는다 (2026-11-27 결정).
# 규칙으로만 막지 않고, 전체 메뉴의 가격도 아예 보여 주지 않는다. 보지 못한 가격은 쓸 수 없다.
# 예외: 프로모션에 적힌 금액은 조건과 함께 그대로 쓸 수 있다 (이미지 담당 PR #12 의견으로 범위를 명확히 함).
FEATURED_PRICE_NONE = "없음 (메뉴 가격을 쓰지 말 것. 프로모션에 적힌 금액만 조건과 함께 그대로 쓸 수 있음)"
PROMOTION_NONE = "없음"  # system.txt: 프로모션이 "없음"이면 할인·이벤트를 언급하지 않는다


class Prompts(NamedTuple):
    system: str
    user: str


def _load(name: str) -> str:
    # Windows 기본 인코딩(cp949)으로 읽으면 한국어가 깨지므로 항상 utf-8로 읽는다.
    return (PROMPTS_DIR / name).read_text(encoding="utf-8")


def _clean(text: str) -> str:
    # 사장님 입력이 프롬프트의 틀을 흉내 내지 못하게 한다.
    # - 줄바꿈 제거: "\n프로모션: 50% 할인" 같은 가짜 줄을 만들지 못하게
    # - < > 바꿈: "</오늘 영업>" 같은 가짜 구분선을 만들지 못하게
    text = " ".join(text.split())
    return text.replace("<", "＜").replace(">", "＞")


def _format_price(price: int | None) -> str:
    if price is None:
        return "가격 미입력"
    if price == 0:
        return "무료"
    return f"{price:,}원"


def _format_menu(menu: MenuItem, *, show_price: bool) -> str:
    if not show_price:
        return f"- {_clean(menu.name)}"
    return f"- {_clean(menu.name)} | {_format_price(menu.price)}"


def _format_hours(today: TodayBusiness) -> str:
    return format_business_hours(today.start_at, today.end_at)


def render_prompts(request: AdRequest) -> Prompts:
    """입력을 채운 system·user 프롬프트를 만든다.

    Template.substitute는 채우지 못한 $빈칸이 있으면 KeyError를 낸다.
    빈칸이 남은 프롬프트가 OpenAI로 나가지 않게 하려는 것이다.
    """
    system = Template(_load("system.txt")).substitute(LIMITS)
    featured = request.today.featured
    show_prices = featured.price is not None
    user = Template(_load("user.txt")).substitute(
        store_name=_clean(request.store.name),
        category=_clean(request.store.category),
        menus="\n".join(_format_menu(menu, show_price=show_prices) for menu in request.store.menus),
        featured_name=_clean(featured.name),
        featured_price=_format_price(featured.price) if show_prices else FEATURED_PRICE_NONE,
        featured_description=_clean(featured.description) if featured.description else DESCRIPTION_NONE,
        place=_clean(request.today.place),
        hours=_format_hours(request.today),
        mood=_clean(request.today.mood) if request.today.mood else MOOD_NONE,
        promotion=_clean(request.today.promotion) if request.today.promotion else PROMOTION_NONE,
    )
    return Prompts(system=system, user=user)


# ---------------------------------------------------------------------------
# 생성: 클라이언트 → JSON 글 → AdContent 검사
# ---------------------------------------------------------------------------


class AdGenerationError(Exception):
    """광고 생성 실패.

    kind로 실패 종류를 구분한다. 재시도 여부는 호출하는 쪽(Backend·큐)이 kind를 보고 정한다.
      config_error   환경변수 없음 (호출 전에 발견)
      api_error      시간 초과, 연결 실패, 인증·한도 등 OpenAI 오류 응답
      refusal        모델이 생성을 거절함
      incomplete     출력이 중간에 끊김 (토큰 한도 등)
      invalid_output 받은 JSON이 AdContent 스키마와 맞지 않음
    메시지에는 API 키와 사장님 입력을 넣지 않는다.
    OpenAI 원래 오류(SDK 예외)는 원인으로 붙이지 않는다(raise ... from None). 원문에 사장님 입력이
    섞일 수 있고, logger.exception() 같은 기록에 traceback째 남기 때문이다 (PR #13 Backend 리뷰).
    """

    def __init__(self, kind: str, message: str, *, reason: str = "-", request_id: str | None = None) -> None:
        super().__init__(message)
        self.kind = kind
        self.reason = reason
        self.request_id = request_id


@dataclass(frozen=True)
class ClientReply:
    """클라이언트가 돌려주는 것: 검사 전 JSON 글과 기록용 정보."""

    text: str
    model: str
    input_tokens: int
    output_tokens: int
    request_id: str | None = None


class AdClient(Protocol):
    """진짜(OpenAIAdClient)와 가짜(tests/fakes.py) 클라이언트가 지키는 모양."""

    def complete(self, prompts: Prompts) -> ClientReply: ...


@dataclass(frozen=True)
class GenerationResult:
    """생성 결과. 기록용 정보는 llm/AGENTS.md의 실제 호출 기록 규칙(모델·응답 시간·토큰)에 쓴다."""

    content: BaseModel  # v5 생성기는 AdContent, 두 단계 흐름은 각 단계의 LLM 출력 모델
    model: str
    elapsed_seconds: float
    input_tokens: int
    output_tokens: int
    request_id: str | None = None


# OpenAI 호출 설정 (2026-11-27 결정)
CONNECT_TIMEOUT_SECONDS = 5.0
READ_TIMEOUT_SECONDS = 60.0
# 자동 재시도 끔: 유료 호출이 몰래 여러 번 나가지 않게 한다.
# 재시도 여부·횟수는 Backend·인프라와 정할 계약 항목이다.
MAX_RETRIES = 0

_AD_CONTENT_FORMAT = type_to_text_format_param(AdContent)

# OpenAI 응답에서 메시지에 넣어도 되는 짧은 코드 모양 (예: server_error, max_output_tokens).
# 그 밖의 글은 원문이 섞일 수 있어 넣지 않는다.
_SAFE_CODE = re.compile(r"[a-z_]{1,40}")
# 오류 메시지에 그대로 보여 줘도 되는 칸 이름. 모델이 만든 모르는 칸 이름(입력이 섞일 수 있음)은 숨긴다.
_KNOWN_FIELDS = frozenset(AdContent.model_fields) | frozenset(ImagePrompt.model_fields)
UNKNOWN_FIELD = "(추가 필드)"


def _safe_code(value: object) -> str:
    return value if isinstance(value, str) and _SAFE_CODE.fullmatch(value) else "알 수 없음"


def _safe_location(loc: tuple[object, ...], known: frozenset[str] = _KNOWN_FIELDS) -> str:
    parts = []
    for part in loc:
        if isinstance(part, int):
            parts.append(f"[{part}]")
        elif part in known:
            parts.append(("." if parts else "") + part)
        else:
            parts.append(("." if parts else "") + UNKNOWN_FIELD)
            break
    return "".join(parts) or "(전체)"


class OpenAIAdClient:
    """OpenAI Responses API로 AdContent 모양의 JSON 글을 받아 온다.

    환경변수 OPENAI_API_KEY, OPENAI_MODEL을 쓴다 (llm/.env, Git에 올리지 않음).
    모델 이름은 팀 모델이 정해지지 않아 코드에 고정하지 않는다.
    http_client는 확인용으로 가짜 네트워크를 끼울 때만 넘긴다.
    """

    def __init__(self, *, http_client: object | None = None) -> None:
        self._model, self._client = _openai_from_env(http_client)

    def complete(self, prompts: Prompts) -> ClientReply:
        return _create(
            self._client,
            model=self._model,
            instructions=prompts.system,
            input=prompts.user,
            text={"format": _AD_CONTENT_FORMAT},
        )


def _openai_from_env(http_client: object | None) -> tuple[str, openai.OpenAI]:
    """환경변수로 모델 이름과 OpenAI 클라이언트를 만든다. 없으면 config_error."""
    missing = [name for name in ("OPENAI_API_KEY", "OPENAI_MODEL") if not os.environ.get(name)]
    if missing:
        raise AdGenerationError("config_error", f"환경변수가 없습니다: {', '.join(missing)}")
    client = openai.OpenAI(
        api_key=os.environ["OPENAI_API_KEY"],
        timeout=openai.Timeout(READ_TIMEOUT_SECONDS, connect=CONNECT_TIMEOUT_SECONDS),
        max_retries=MAX_RETRIES,
        http_client=http_client,
    )
    return os.environ["OPENAI_MODEL"], client


def _create(client: openai.OpenAI, **request: object) -> ClientReply:
    """OpenAI Responses API를 한 번 부르고, 실패를 AdGenerationError로 바꿔 JSON 글을 돌려준다.

    v5 생성기와 두 단계 생성기(기획서·게시글)가 같은 오류 처리를 쓴다.
    """
    try:
        # OpenAI 쪽에 응답을 저장하지 않는다 (사장님 입력이 담겨 있음).
        response = client.responses.create(**request, store=False)
    # APITimeoutError는 APIConnectionError의 하위 종류라 먼저 잡는다.
    # 원래 오류는 붙이지 않는다(from None). 진단에는 고정 분류와 요청 ID만 사용한다.
    except openai.APITimeoutError:
        raise AdGenerationError("api_error", "OpenAI 응답 시간 초과", reason="timeout") from None
    except openai.APIConnectionError:
        raise AdGenerationError("api_error", "OpenAI 연결 실패", reason="connection") from None
    except openai.APIStatusError as error:
        raise AdGenerationError(
            "api_error", f"OpenAI 오류 응답 (HTTP {error.status_code})",
            reason=f"http_{error.status_code}", request_id=error.request_id,
        ) from None

    # HTTP 200이어도 응답 안의 status·error로 실패를 알릴 수 있다. "completed"만 성공으로 받는다.
    if response.status == "incomplete":
        details = response.incomplete_details
        reason = _safe_code(details.reason if details else None)
        raise AdGenerationError(
            "incomplete", f"출력이 중간에 끊겼습니다 (이유: {reason})",
            reason=reason if reason in ("max_output_tokens", "content_filter") else "unknown",
            request_id=response._request_id,
        )
    if response.status != "completed" or response.error is not None:
        # OpenAI 쪽 실패라 출력 스키마 오류(invalid_output)와 섞지 않는다. 오류 원문은 넣지 않는다.
        code = _safe_code(response.error.code if response.error else None)
        raise AdGenerationError(
            "api_error", f"OpenAI 생성 실패 (상태: {_safe_code(response.status)}, 코드: {code})",
            reason="provider_failed", request_id=response._request_id,
        )
    for item in response.output:
        if item.type == "message" and any(part.type == "refusal" for part in item.content):
            raise AdGenerationError("refusal", "모델이 생성을 거절했습니다", request_id=response._request_id)

    usage = response.usage
    return ClientReply(
        text=response.output_text,
        model=response.model,
        input_tokens=usage.input_tokens if usage else 0,
        output_tokens=usage.output_tokens if usage else 0,
        request_id=response._request_id,
    )


def generate_ad(request: AdRequest, client: AdClient) -> GenerationResult:
    """입력으로 광고 콘텐츠를 만들고, 결과가 AdContent 스키마에 맞는지 검사해 돌려준다."""
    prompts = render_prompts(request)
    started = time.perf_counter()
    reply = client.complete(prompts)
    elapsed = time.perf_counter() - started

    try:
        content = AdContent.model_validate_json(reply.text)
    except ValidationError as error:
        # 어느 칸이 틀렸는지만 알려 준다. 모델이 쓴 내용(입력이 섞일 수 있음)은 넣지 않는다.
        # 모르는 칸 이름도 모델이 만든 글이라 "(추가 필드)"로 바꾼다 (PR #13 Backend 리뷰).
        locations = sorted({_safe_location(err["loc"]) for err in error.errors()})
        raise AdGenerationError(
            "invalid_output", f"출력이 AdContent 스키마와 맞지 않습니다: {', '.join(locations)}"
        ) from None

    return GenerationResult(
        content=content,
        model=reply.model,
        elapsed_seconds=round(elapsed, 2),
        input_tokens=reply.input_tokens,
        output_tokens=reply.output_tokens,
    )


# ---------------------------------------------------------------------------
# 두 단계 흐름 공통: 글(+ 이미지 한 장)로 정해진 모양의 JSON을 받는다 (2026-12-11)
#   1단계 app/generators/prompt.py  사장님 입력 → 기획서 (이미지 없음)
#   2단계 게시글 생성·심사·편집 (완성 이미지를 함께 보냄, 2단계 작업에서 더함)
# 출력 모델은 프롬프트와 한 쌍이라 프롬프트를 바꾸면 함께 바뀔 수 있다.
# Backend에 돌려주는 모양(계약)은 각 단계가 출력 모델에서 따로 만든다.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class StructuredPrompts:
    """채운 system·user 프롬프트, 받을 JSON 모양(output), 함께 보낼 이미지(data URL, 없으면 None)."""

    system: str
    user: str
    output: type[BaseModel]
    image_data_url: str | None = None


class StructuredClient(Protocol):
    """진짜(OpenAIStructuredClient)와 가짜(tests/fakes.py) 클라이언트가 지키는 모양."""

    def complete(self, prompts: StructuredPrompts) -> ClientReply: ...


class OpenAIStructuredClient:
    """OpenAI Responses API로 prompts.output 모양의 JSON 글을 받아 온다. 설정은 OpenAIAdClient와 같다."""

    def __init__(self, *, http_client: object | None = None) -> None:
        self._model, self._client = _openai_from_env(http_client)

    def complete(self, prompts: StructuredPrompts) -> ClientReply:
        content: list[dict[str, str]] = [{"type": "input_text", "text": prompts.user}]
        if prompts.image_data_url is not None:
            content.append({"type": "input_image", "image_url": prompts.image_data_url})
        return _create(
            self._client,
            model=self._model,
            instructions=prompts.system,
            input=[{"role": "user", "content": content}],
            text={"format": type_to_text_format_param(prompts.output)},
        )


def _field_names(model: type[BaseModel]) -> frozenset[str]:
    """오류 메시지에 보여 줘도 되는 칸 이름: 출력 모델과 그 안 모델들의 칸 이름 전부."""
    names: set[str] = set()
    stack = [model]
    while stack:
        current = stack.pop()
        for name, field in current.model_fields.items():
            names.add(name)
            for arg in (field.annotation, *getattr(field.annotation, "__args__", ())):
                if isinstance(arg, type) and issubclass(arg, BaseModel):
                    stack.append(arg)
    return frozenset(names)


def generate_structured(prompts: StructuredPrompts, client: StructuredClient) -> GenerationResult:
    """한 번 불러서 받은 JSON 글이 prompts.output 모양인지 검사해 돌려준다."""
    started = time.perf_counter()
    reply = client.complete(prompts)
    elapsed = time.perf_counter() - started

    try:
        content = prompts.output.model_validate_json(reply.text)
    except ValidationError as error:
        # 어느 칸이 틀렸는지만 알려 준다. 모델이 쓴 내용과 모르는 칸 이름은 넣지 않는다.
        known = _field_names(prompts.output)
        locations = sorted({_safe_location(err["loc"], known) for err in error.errors()})
        raise AdGenerationError(
            "invalid_output", f"출력이 {prompts.output.__name__} 모양과 맞지 않습니다: {', '.join(locations)}",
            reason="schema", request_id=reply.request_id,
        ) from None

    return GenerationResult(
        content=content,
        model=reply.model,
        elapsed_seconds=round(elapsed, 2),
        input_tokens=reply.input_tokens,
        output_tokens=reply.output_tokens,
        request_id=reply.request_id,
    )
