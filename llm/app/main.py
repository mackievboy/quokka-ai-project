"""Quokka AI LLM service entry point.

POST /generate: 입력 검사 → 광고 생성 → 규칙 검사 → 결과와 문제 목록을 돌려준다.
요청·응답 모양은 LLM 쪽 초안이며 Backend와 shared/contracts/에서 합의한 뒤 맞춘다.

실행 (llm/에서): .venv\\Scripts\\python -m uvicorn app.main:app --host 127.0.0.1 --port 8001 --env-file .env
"""

from functools import lru_cache
from typing import Annotated

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse

from app.generators.ad_copy import AdClient, AdGenerationError, OpenAIAdClient, generate_ad
from app.schemas import (
    AdRequest,
    ErrorDetail,
    ErrorResponse,
    GenerateResponse,
    GenerationMeta,
    IssueItem,
)
from app.validators.rules import check_ad

app = FastAPI(title="Quokka AI LLM")

# 실패 종류(kind) → (HTTP 상태 코드, 다시 시도해도 되는지)
# refusal: 같은 입력이면 또 거절될 가능성이 커서 재시도 대상이 아니다.
_ERRORS: dict[str, tuple[int, bool]] = {
    "config_error": (500, False),
    "api_error": (502, True),
    "incomplete": (502, True),
    "invalid_output": (502, True),
    "refusal": (502, False),
}
# 서버 설정 문제는 호출하는 쪽에 자세히 알릴 필요가 없다 (어떤 설정인지는 서버 로그·관리자가 확인).
_CONFIG_ERROR_MESSAGE = "서버 설정 문제로 광고를 생성할 수 없습니다"


@lru_cache(maxsize=1)
def get_ad_client() -> AdClient:
    """실제 OpenAI 클라이언트를 한 번만 만들어 재사용한다.

    환경변수가 없으면 config_error를 낸다. 실패는 캐시되지 않으므로 설정을 고치면 다음 요청부터 동작한다.
    확인·테스트에서는 app.dependency_overrides로 가짜 클라이언트로 바꿔 끼운다.
    """
    return OpenAIAdClient()


# 클라이언트를 만들 때(설정 없음)와 생성 중 실패를 한곳에서 같은 모양으로 바꾼다.
@app.exception_handler(AdGenerationError)
def _error_response(_request: Request, error: AdGenerationError) -> JSONResponse:
    status, retryable = _ERRORS.get(error.kind, (500, False))
    message = _CONFIG_ERROR_MESSAGE if error.kind == "config_error" else str(error)
    body = ErrorResponse(error=ErrorDetail(kind=error.kind, message=message, retryable=retryable))
    return JSONResponse(status_code=status, content=body.model_dump())


@app.get("/health")
def health() -> dict[str, str]:
    """Return the service health status."""
    return {"status": "ok"}


@app.post(
    "/generate",
    response_model=GenerateResponse,
    responses={500: {"model": ErrorResponse}, 502: {"model": ErrorResponse}},
)
def generate(request: AdRequest, client: Annotated[AdClient, Depends(get_ad_client)]) -> GenerateResponse:
    """광고 콘텐츠를 생성하고 규칙 검사 결과(issues)와 함께 돌려준다.

    입력 형식이 틀리면 FastAPI가 422로 돌려준다. 입력·생성 결과 내용은 로그에 남기지 않는다.
    OpenAI 호출이 끝날 때까지 기다리는 동기 함수다 (FastAPI가 별도 스레드에서 실행).
    """
    result = generate_ad(request, client)  # 실패하면 AdGenerationError → _error_response
    issues = check_ad(request, result.content)
    return GenerateResponse(
        content=result.content,
        issues=[IssueItem(field=i.field, code=i.code, message=i.message) for i in issues],
        meta=GenerationMeta(
            model=result.model,
            elapsed_seconds=result.elapsed_seconds,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
        ),
    )
