"""Quokka AI LLM service entry point.

POST /generate: 입력 검사 → 광고 생성 → 규칙 검사 → 결과와 문제 목록을 돌려준다.
요청·응답 모양은 LLM 쪽 초안이며 Backend와 shared/contracts/에서 합의한 뒤 맞춘다.
/instagram/*: 인스타 게시 API (app/publishing/api.py). 오류 처리는 그 경로 묶음 안에서 한다.
서비스 토큰: /brief·/post·/generate·/instagram/*은 `Authorization: Bearer <LLM_SERVICE_TOKEN>`이 맞아야 한다 (/health는 열어 둔다).

실행 (llm/에서): .venv\\Scripts\\python -m uvicorn app.main:app --host 127.0.0.1 --port 8001 --env-file .env
"""

import logging
from collections.abc import Callable
from functools import lru_cache
from typing import Annotated, cast

from fastapi import Depends, FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.routing import Match
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from quokka_llm_contracts import VERSION as CONTRACTS_VERSION

from app.generators.ad_copy import (
    AdClient,
    AdGenerationError,
    OpenAIAdClient,
    OpenAIStructuredClient,
    StructuredClient,
    generate_ad,
)
from app.generators.post import generate_post
from app.generators.prompt import build_brief, generate_brief
from app.publishing.api import router as instagram_router
from app.service_auth import service_token_status
from app.schemas import (
    AdRequest,
    BriefDraft,
    BriefRequest,
    BriefResponse,
    CallMeta,
    ErrorDetail,
    ErrorResponse,
    GenerateResponse,
    GenerationMeta,
    IssueItem,
    PostRequest,
    PostResponse,
)
from app.validators.brief import check_brief
from app.validators.rules import Issue, check_ad

logger = logging.getLogger(__name__)

app = FastAPI(title="Quokka AI LLM")

# 오류 응답은 Backend 공개 조회 상세안(PR #20 8.7절)의 후보를 따른다.
#   입력 오류 400 INVALID_REQUEST / 일시 장애 503 SERVICE_UNAVAILABLE / 내부 오류 500 INTERNAL_ERROR
# 생성 실패 종류(kind) → (HTTP 상태 코드, code)
# - api_error·incomplete·invalid_output: 다시 생성하면 성공할 수 있어 일시 장애로 본다.
# - refusal: 같은 입력이면 또 거절될 가능성이 커서 일시 장애로 보지 않는다.
_ERRORS: dict[str, tuple[int, str]] = {
    "config_error": (500, "INTERNAL_ERROR"),
    "api_error": (503, "SERVICE_UNAVAILABLE"),
    "incomplete": (503, "SERVICE_UNAVAILABLE"),
    "invalid_output": (503, "SERVICE_UNAVAILABLE"),
    "refusal": (500, "GENERATION_REFUSED"),
}
# code마다 정해진 안내 문장. 외부 오류 원문·설정 이름·사장님 입력은 응답에 넣지 않는다.
_MESSAGES: dict[str, str] = {
    "INVALID_REQUEST": "요청 내용을 확인해 주세요",
    "INTERNAL_ERROR": "서버 오류로 광고를 생성할 수 없습니다",
    "SERVICE_UNAVAILABLE": "광고 생성이 일시적으로 실패했습니다. 잠시 후 다시 시도해 주세요",
    "GENERATION_REFUSED": "이 입력으로는 광고를 생성할 수 없습니다. 입력 내용을 확인해 주세요",
    "UNAUTHORIZED": "서비스 인증이 필요합니다",
}


def _error(status: int, code: str, fields: list[str] | None = None) -> JSONResponse:
    body = ErrorResponse(error=ErrorDetail(code=code, message=_MESSAGES[code], fields=fields or []))
    return JSONResponse(status_code=status, content=body.model_dump())


def _field_path(loc: tuple) -> str:
    # ("body", "store", "menus", 0, "name") → "store.menus[0].name"
    # 칸 이름으로 시작하지 않으면(예: JSON 자체가 깨져 위치 숫자만 있음) 칸을 특정할 수 없어 빈 글자.
    parts = loc[1:] if loc and loc[0] == "body" else loc
    if not parts or not isinstance(parts[0], str):
        return ""
    path = ""
    for part in parts:
        path += f"[{part}]" if isinstance(part, int) else (f".{part}" if path else str(part))
    return path


@lru_cache(maxsize=1)
def get_ad_client() -> AdClient:
    """실제 OpenAI 클라이언트를 한 번만 만들어 재사용한다.

    환경변수가 없으면 config_error를 낸다. 실패는 캐시되지 않으므로 설정을 고치면 다음 요청부터 동작한다.
    """
    return OpenAIAdClient()


def get_ad_client_factory() -> Callable[[], AdClient]:
    """클라이언트 대신 "클라이언트를 만드는 함수"를 넘긴다.

    FastAPI는 요청 본문을 검사하기 전에 의존성을 먼저 실행한다. 여기서 바로 클라이언트를 만들면
    설정이 없을 때 잘못된 요청도 400이 아니라 500(config_error)이 된다.
    그래서 generate()가 입력 검사를 통과한 뒤에 이 함수를 불러 클라이언트를 만든다.
    확인·테스트에서는 app.dependency_overrides로 가짜 클라이언트를 돌려주는 함수로 바꿔 끼운다.
    """
    return get_ad_client


@lru_cache(maxsize=1)
def get_structured_client() -> StructuredClient:
    """두 단계 흐름(/brief, /post)이 함께 쓰는 실제 OpenAI 클라이언트. 만드는 규칙은 get_ad_client()와 같다."""
    return OpenAIStructuredClient()


def get_structured_client_factory() -> Callable[[], StructuredClient]:
    """get_ad_client_factory()와 같은 이유로 클라이언트 대신 만드는 함수를 넘긴다."""
    return get_structured_client


def _issue_items(issues: list[Issue]) -> list[IssueItem]:
    # 검사기는 소문자 code를 쓰고, API 응답에서는 오류 code와 같은 대문자 표기로 바꾼다.
    return [IssueItem(field=i.field, code=i.code.upper(), message=i.message) for i in issues]


# 클라이언트를 만들 때(설정 없음)와 생성 중 실패를 한곳에서 같은 모양으로 바꾼다.
@app.exception_handler(AdGenerationError)
def _generation_error(_request: Request, error: AdGenerationError) -> JSONResponse:
    status, code = _ERRORS.get(error.kind, (500, "INTERNAL_ERROR"))
    return _error(status, code)


# 입력 형식 오류: FastAPI 기본 422 대신 400 INVALID_REQUEST. 이때 생성을 하지 않는다.
# 문제 칸 이름만 돌려주고, 입력값·검증 메시지 원문은 넣지 않는다 (사장님 입력이 섞일 수 있음).
@app.exception_handler(RequestValidationError)
def _invalid_request(_request: Request, error: RequestValidationError) -> JSONResponse:
    fields = list(dict.fromkeys(_field_path(tuple(e.get("loc", ()))) for e in error.errors()))
    return _error(400, "INVALID_REQUEST", [f for f in fields if f])


# 본문 JSON을 읽지 못한 경우(예: 잘못된 UTF-8)는 FastAPI가 RequestValidationError가 아니라
# HTTPException(400)으로 낸다. 400만 같은 INVALID_REQUEST 모양으로 바꾸고 칸은 특정하지 않는다.
# 404(없는 주소)·405 등 다른 HTTP 오류는 FastAPI 기본 처리를 그대로 쓴다.
@app.exception_handler(StarletteHTTPException)
async def _http_error(request: Request, error: StarletteHTTPException) -> JSONResponse:
    if error.status_code == 400:
        return _error(400, "INVALID_REQUEST")
    return await http_exception_handler(request, error)


class _UnexpectedErrorMiddleware:
    """처리하지 못한 예외를 500 INTERNAL_ERROR JSON으로 바꾼다.

    FastAPI의 exception_handler(Exception)는 응답을 보낸 뒤 예외를 다시 던져서, 서버 로그에
    예외 메시지 원문이 그대로 찍힌다. 원문에 사장님 입력이나 설정값이 섞일 수 있으므로
    여기서 예외를 잡아 로그에는 예외 종류 이름만 남긴다.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def send_tracking(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, send_tracking)
        except Exception as error:  # noqa: BLE001 - 모든 예상 밖 예외를 같은 응답으로 바꾼다
            logger.error("unexpected error: %s", type(error).__name__)
            if started:  # 응답을 이미 보내기 시작했으면 바꿀 수 없다. 연결만 끝낸다.
                return
            await _error(500, "INTERNAL_ERROR")(scope, receive, send)


# 서비스 토큰이 필요한 생성 경로. 모델을 불러 비용이 드는 경로라 Backend만 부르게 한다.
_TOKEN_PATHS = frozenset({"/brief", "/post", "/generate"})


def _needs_service_token(scope: Scope) -> bool:
    """라우터가 이 요청을 생성 경로로 보낼지, 라우터와 같은 방법(route.matches)으로 판단한다.

    주소 글자만 비교하면 앞 경로(root_path, 예: /llm/brief)가 붙었을 때 라우터는 /brief를 실행하는데
    토큰 확인은 건너뛸 수 있다 (#95 리뷰). 라우터가 쓰는 판단을 그대로 쓰면 둘이 어긋나지 않는다.
    메서드만 다른 경우(PARTIAL, 예: GET /brief)도 확인한다. 끝에 /가 붙은 주소는 라우터가 실행하지 않고
    307로 돌려보내므로 여기서 막지 않는다.
    """
    for route in app.router.routes:
        if getattr(route, "path", None) in _TOKEN_PATHS and route.matches(scope)[0] is not Match.NONE:
            return True
    return False


class _ServiceTokenMiddleware:
    """생성 경로(/brief·/post·/generate)에서 요청 본문을 읽기 전에 서비스 토큰을 확인한다.

    - 토큰이 없거나 틀리면 401 UNAUTHORIZED. 본문 검사·모델 호출을 하지 않는다.
    - 서버에 토큰이 설정되지 않았거나 짧으면 500 INTERNAL_ERROR. OpenAI 키가 없을 때(config_error)와 같은
      서버 설정 오류로 본다. 이때도 경로를 열어 두지 않는다.
    - Authorization 헤더가 두 개 이상이면 어느 것을 믿을지 정할 수 없으므로 401로 막는다.
    - 토큰 값은 응답·로그에 넣지 않는다. /instagram/*은 그 경로 묶음(app/publishing/api.py)이 따로 확인한다.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not _needs_service_token(scope):
            await self.app(scope, receive, send)
            return
        values = [value for name, value in scope["headers"] if name == b"authorization"]
        authorization = values[0].decode("latin-1") if len(values) == 1 else None
        status = service_token_status(authorization)
        if status == "ok":
            await self.app(scope, receive, send)
            return
        if status == "not_configured":
            logger.warning("서비스 토큰이 설정되지 않았거나 짧아 생성 경로를 막습니다")
            response = _error(500, "INTERNAL_ERROR")
        else:
            response = _error(401, "UNAUTHORIZED")
            response.headers["WWW-Authenticate"] = "Bearer"
        await response(scope, receive, send)


app.add_middleware(_UnexpectedErrorMiddleware)
app.add_middleware(_ServiceTokenMiddleware)  # 나중에 더한 것이 바깥이라, 토큰을 가장 먼저 확인한다
app.include_router(instagram_router)


@app.get("/health")
def health() -> dict[str, str]:
    """서버가 켜졌는지 확인한다. 인증 없이 부른다.

    contracts_version: 이 서버가 쓰는 검증 패키지(llm/contracts) 버전 (#91 10번).
    Backend가 설치한 패키지 버전과 같은지 보는 진단용이다. 인증이나 배포 파일이 맞다는 증명이 아니다.
    """
    return {"status": "ok", "contracts_version": CONTRACTS_VERSION}


@app.post(
    "/generate",
    response_model=GenerateResponse,
    responses={
        400: {"model": ErrorResponse},
        401: {"model": ErrorResponse},
        # FastAPI가 422를 자동으로 명세에 넣어 지울 수 없다. 실제로는 나오지 않는다고 설명만 바꾼다.
        422: {"description": "사용하지 않음: 입력 오류는 400 INVALID_REQUEST로 돌려준다"},
        500: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def generate(
    request: AdRequest,
    client_factory: Annotated[Callable[[], AdClient], Depends(get_ad_client_factory)],
) -> GenerateResponse:
    """광고 콘텐츠를 생성하고 규칙 검사 결과(issues)와 함께 돌려준다.

    입력 형식이 틀리면 400 INVALID_REQUEST로 돌려준다. 입력·생성 결과 내용은 로그에 남기지 않는다.
    OpenAI 호출이 끝날 때까지 기다리는 동기 함수다 (FastAPI가 별도 스레드에서 실행).
    """
    client = client_factory()  # 입력 검사를 통과한 뒤에 만든다. 설정이 없으면 config_error → 500
    result = generate_ad(request, client)  # 실패하면 AdGenerationError → _generation_error
    issues = check_ad(request, result.content)
    return GenerateResponse(
        content=result.content,
        # 검사기는 소문자 code를 쓰고, API 응답에서는 오류 code와 같은 대문자 표기로 바꾼다.
        issues=[IssueItem(field=i.field, code=i.code.upper(), message=i.message) for i in issues],
        meta=GenerationMeta(
            model=result.model,
            elapsed_seconds=result.elapsed_seconds,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
        ),
    )


@app.post(
    "/brief",
    response_model=BriefResponse,
    responses={
        400: {"model": ErrorResponse},
        401: {"model": ErrorResponse},
        422: {"description": "사용하지 않음: 입력 오류는 400 INVALID_REQUEST로 돌려준다"},
        500: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def brief(
    request: BriefRequest,
    client_factory: Annotated[Callable[[], StructuredClient], Depends(get_structured_client_factory)],
) -> BriefResponse:
    """두 단계 흐름 1단계: 사장님 입력으로 이미지 엔진에 넘길 광고 기획서를 만든다.

    LLM은 사진·장소·시간·프로모션을 보지 않는다. 장소·시간·프로모션·메뉴판과 규칙 줄은 코드가 붙인다.
    오류 응답·로그 규칙은 /generate와 같다. 규칙 위반(issues)이 있어도 200으로 돌려준다.
    """
    client = client_factory()  # 입력 검사를 통과한 뒤에 만든다
    result = generate_brief(request, client)
    draft = cast(BriefDraft, result.content)  # generate_structured()가 BriefDraft 모양을 이미 검사했다
    return BriefResponse(
        brief=build_brief(request, draft),
        issues=_issue_items(check_brief(request, draft)),
        meta=GenerationMeta(
            model=result.model,
            elapsed_seconds=result.elapsed_seconds,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
        ),
    )


@app.post(
    "/post",
    response_model=PostResponse,
    responses={
        400: {"model": ErrorResponse},
        401: {"model": ErrorResponse},
        422: {"description": "사용하지 않음: 입력 오류는 400 INVALID_REQUEST로 돌려준다"},
        500: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def post(
    request: PostRequest,
    client_factory: Annotated[Callable[[], StructuredClient], Depends(get_structured_client_factory)],
) -> PostResponse:
    """두 단계 흐름 2단계: 기획서·엔진 결과·SNS 완성 이미지로 게시글·짧은 게시글·랜딩 소개 글·해시태그를 만든다.

    생성 → 코드 검사(찾은 곳) → 편집 → 심사 (LLM 호출 3번). 어느 호출이든 실패하면 /generate와 같은 오류 응답.
    돌려주는 것은 Backend에 필요한 칸뿐이다. 가게 줄·메뉴 줄·해시태그는 게시할 때 붙인다.
    """
    client = client_factory()  # 입력 검사를 통과한 뒤에 만든다
    result = generate_post(request, client)
    return PostResponse(
        post=result.post,
        short_post=result.short_post,
        hashtags=result.hashtags,
        landing_intro=result.landing_intro,
        issues=_issue_items(result.issues),
        meta=[
            CallMeta(
                step=step,
                model=call.model,
                elapsed_seconds=call.elapsed_seconds,
                input_tokens=call.input_tokens,
                output_tokens=call.output_tokens,
            )
            for step, call in result.calls
        ],
    )
