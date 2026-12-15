"""Backend가 부르는 함수 (#91 3절).

validate_request(stage, payload) -> bool
validate_response(stage, request, response) -> bool
post_limits(request, response) -> bool

공통 규칙
- 동기 함수이고 부작용이 없다. 받은 dict는 고치지 않는다 (JSON으로 복사한 뒤 검사한다).
- True·False만 돌려준다. 입력이 이상해도 예외를 던지지 않는다.
- 왜 False인지는 explain_* 함수가 미리 정한 code 목록(codes.EXPLAIN_CODES)으로 알려 준다.
  validate_* 는 explain_* 가 빈 목록인지로 정하므로 두 함수의 답이 어긋나지 않는다.
"""

import json
from typing import Any

from pydantic import BaseModel, ValidationError

from quokka_llm_contracts import codes as C
from quokka_llm_contracts.facts import brief_fact_codes
from quokka_llm_contracts.limits import post_limit_codes
from quokka_llm_contracts.schemas import (
    BRIEF_VERSION,
    BriefRequest,
    BriefResponse,
    PostRequest,
    PostResponse,
)

_REQUEST_MODELS: dict[str, type[BaseModel]] = {"brief": BriefRequest, "post": PostRequest}
_RESPONSE_MODELS: dict[str, type[BaseModel]] = {"brief": BriefResponse, "post": PostResponse}
_POST_STEPS = ["generate", "edit", "judge"]


def _to_json(value: Any) -> str | None:
    """JSON 글로 바꾼다. JSON으로 나타낼 수 없는 값(날짜 객체, NaN 등)이면 None."""
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        return None


def _parse_request(stage: str, payload: Any) -> BaseModel | None:
    # LLM 서버(FastAPI)와 같은 방법: 본문 JSON을 읽은 dict를 모델로 검사한다 (보통 모드).
    # JSON으로 한 번 복사하므로 받은 dict는 바뀌지 않는다.
    text = _to_json(payload)
    if text is None or not isinstance(payload, dict):
        return None
    try:
        return _REQUEST_MODELS[stage].model_validate(json.loads(text))
    except ValidationError:
        return None


def _parse_response(stage: str, response: Any) -> BaseModel | None:
    # 응답은 LLM 서버가 만든 JSON이므로 JSON 엄격 모드로 본다 (예: 가격 "1000" 글이나 true를 숫자로 받지 않는다).
    text = _to_json(response)
    if text is None or not isinstance(response, dict):
        return None
    try:
        return _RESPONSE_MODELS[stage].model_validate_json(text, strict=True)
    except ValidationError:
        return None


def _safe(check: Any, *args: Any) -> list[str]:
    # 패키지 버그로 예외가 나도 밖으로 던지지 않고 check.error로 알린다
    try:
        return check(*args)
    except Exception:  # noqa: BLE001 - 계약: 어떤 입력에도 예외를 던지지 않는다
        return [C.CHECK_ERROR]


# ---------------------------------------------------------------------------
# explain_*: 실패 이유 code 목록 (빈 목록 = 통과)
# ---------------------------------------------------------------------------


def _explain_request(stage: Any, payload: Any) -> list[str]:
    if stage not in _REQUEST_MODELS:
        return [C.STAGE_UNKNOWN]
    if _parse_request(stage, payload) is None:
        return [C.REQUEST_SCHEMA]
    return []


def _explain_response(stage: Any, request: Any, response: Any) -> list[str]:
    if stage not in _REQUEST_MODELS:
        return [C.STAGE_UNKNOWN]
    parsed_request = _parse_request(stage, request)
    if parsed_request is None:
        return [C.REQUEST_SCHEMA]
    parsed = _parse_response(stage, response)
    if parsed is None:
        return [C.RESPONSE_SCHEMA]
    # issues는 칸 모양(field·code·message가 글)만 위 모양 검사에서 본다. 모르는 code도 통과다.
    if isinstance(parsed, BriefResponse):
        assert isinstance(parsed_request, BriefRequest)
        found: list[str] = []
        if parsed.brief.brief_version != BRIEF_VERSION:
            found.append(C.BRIEF_VERSION_MISMATCH)
        return found + brief_fact_codes(parsed_request, parsed.brief)
    assert isinstance(parsed, PostResponse)
    # /post 응답은 매장·메뉴·가격·시간을 다시 돌려주지 않으므로 사실 일치는 보지 않는다
    if [meta.step for meta in parsed.meta] != _POST_STEPS:
        return [C.POST_META_STEPS]
    return []


def _explain_post_limits(request: Any, response: Any) -> list[str]:
    if _parse_request("post", request) is None:
        return [C.REQUEST_SCHEMA]
    parsed = _parse_response("post", response)
    if parsed is None:
        return [C.RESPONSE_SCHEMA]
    assert isinstance(parsed, PostResponse)
    return post_limit_codes(parsed)


def explain_request(stage: Any, payload: Any) -> list[str]:
    """validate_request가 False인 이유. 통과면 빈 목록."""
    return _safe(_explain_request, stage, payload)


def explain_response(stage: Any, request: Any, response: Any) -> list[str]:
    """validate_response가 False인 이유. 통과면 빈 목록."""
    return _safe(_explain_response, stage, request, response)


def explain_post_limits(request: Any, response: Any) -> list[str]:
    """post_limits가 False인 이유. 통과면 빈 목록."""
    return _safe(_explain_post_limits, request, response)


# ---------------------------------------------------------------------------
# Backend가 부르는 함수 3개
# ---------------------------------------------------------------------------


def validate_request(stage: Any, payload: Any) -> bool:
    """LLM 서버가 이 요청을 받는가 (400 INVALID_REQUEST로 거절하지 않는가). stage: "brief" | "post"."""
    return not explain_request(stage, payload)


def validate_response(stage: Any, request: Any, response: Any) -> bool:
    """응답이 약속한 모양이고, /brief면 요청한 사실과 같은가. 요청이 틀리면 False."""
    return not explain_response(stage, request, response)


def post_limits(request: Any, response: Any) -> bool:
    """/post 응답이 게시에 꼭 지켜야 하는 제한(글자 수·이모지·해시태그)을 지켰는가."""
    return not explain_post_limits(request, response)
