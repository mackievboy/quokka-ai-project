"""인스타 게시 HTTP API (/instagram/*, #74 4절). LLM 서비스 내부 전용이며 Backend만 부른다.

경로
  GET  /instagram/limit      남은 게시 한도 조회 (읽기만)

서비스 토큰 (#74 4절 '서비스 인증', 전달 방식은 Infra와 확정 전까지 아래로 둔다)
- 환경변수 LLM_SERVICE_TOKEN(32자 이상)과 요청 헤더 `Authorization: Bearer <토큰>`을 같은 시간이 걸리는 비교로 맞춘다.
- 토큰이 설정되지 않았거나 32자보다 짧으면 /instagram/* 전체를 막는다(503 SERVICE_UNAVAILABLE).
- 토큰이 없거나 틀리면 401 UNAUTHORIZED. 요청 본문을 읽기 전에 검사하므로, 인증되지 않은 요청에는
  요청 식별자를 되돌려주지 않는다.
- Meta 설정(IG_USER_ID·IG_API_HOST·IG_ACCESS_TOKEN)이 없을 때도 503 SERVICE_UNAVAILABLE이다.

오류 응답 {"error": {code, message, fields, meta?, indexes?, excluded_images?}, 식별자…}
- HTTP 상태 번호(6단계 제안, Backend 확인 필요). /instagram/publish의 5xx는 Backend가 결과 불명으로 보므로,
  '보내지 않음'이나 '거절'이 확실한 오류에는 5xx를 쓰지 않는다.
    400 INVALID_REQUEST · 401 UNAUTHORIZED
    409 상태 때문에 진행하지 않음 · 422 사진·글 문제 · 424 Meta 쪽 거절·장애
    503 SERVICE_UNAVAILABLE(설정 없음) · 500 INTERNAL_ERROR(예상 밖 오류)
- 토큰·사진 주소·글·Meta 원문 메시지는 응답과 로그에 넣지 않는다. 로그에는 경로와 code만 남긴다.

Meta 클라이언트는 동기 방식이라 경로 함수를 일반 함수(def)로 둔다. FastAPI가 별도 스레드에서 실행한다.
감시 타이머가 연결을 닫으면 그 클라이언트는 다시 쓸 수 없으므로 호출마다 새 클라이언트를 만든다.
"""

import hmac
import logging
import os
from collections.abc import Callable
from typing import Annotated, TypeVar

from fastapi import APIRouter, Depends, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.publishing.api_schemas import (
    ExcludedImage,
    InstagramErrorDetail,
    InstagramErrorResponse,
    LimitResponse,
    MetaErrorInfo,
)
from app.publishing.instagram import (
    DeadlineExceededError,
    InstagramApiError,
    InstagramClient,
    InstagramCloseError,
    InstagramConfig,
    InstagramConfigError,
    InstagramNetworkError,
    is_meta_unavailable,
)

logger = logging.getLogger(__name__)

_T = TypeVar("_T")

SERVICE_TOKEN_ENV = "LLM_SERVICE_TOKEN"
SERVICE_TOKEN_MIN_LENGTH = 32

# code → (HTTP 상태, 안내 문장). 안내 문장에는 요청 값·Meta 원문을 넣지 않는다.
_ERRORS: dict[str, tuple[int, str]] = {
    "INVALID_REQUEST": (400, "요청 내용을 확인해 주세요"),
    "UNAUTHORIZED": (401, "서비스 인증이 필요합니다"),
    # 409 상태 때문에 진행하지 않음
    "DEADLINE_TOO_CLOSE": (409, "마감 시각이 가까워 준비를 시작하지 않았습니다"),
    "IMAGE_URL_EXPIRING": (409, "사진 주소의 남은 시간이 부족합니다"),
    "ACCOUNT_MISMATCH": (409, "게시 계정이 이 서버의 계정과 다릅니다"),
    "CONTAINER_EXPIRED": (409, "컨테이너가 만료되었거나 오류 상태입니다"),
    "CONTAINER_NOT_READY": (409, "컨테이너가 게시할 수 있는 상태가 아닙니다"),
    "PUBLISH_IN_PROGRESS": (409, "같은 컨테이너의 게시가 진행 중입니다"),
    # 422 사진·글 문제
    "CAPTION_INVALID": (422, "게시글이 인스타 한도를 넘습니다"),
    "IMAGES_REJECTED": (422, "게시할 수 있는 사진이 남지 않았습니다"),
    "IMAGE_FETCH_FAILED": (422, "Meta가 사진을 가져오지 못했습니다"),
    "IMAGE_CONTAINER_FAILED": (422, "사진 컨테이너가 오류 상태가 되었습니다"),
    # 424 Meta 쪽 거절·장애
    "META_REJECTED": (424, "Meta가 요청을 거절했습니다"),
    "META_UNAVAILABLE": (424, "Meta에 일시적으로 연결할 수 없습니다"),
    "PUBLISH_REJECTED": (424, "Meta가 게시를 거절했습니다"),
    "PUBLISH_LIMIT_REACHED": (424, "게시 한도에 도달했습니다"),
    # 서버
    "SERVICE_UNAVAILABLE": (503, "게시 기능이 설정되지 않았습니다"),
    "INTERNAL_ERROR": (500, "서버 오류로 요청을 처리할 수 없습니다"),
}


class InstagramFailure(Exception):
    """/instagram/* 오류 응답 하나. 경로 함수가 내면 라우트가 JSON 오류 응답으로 바꾼다."""

    def __init__(
        self,
        code: str,
        *,
        fields: list[str] | None = None,
        meta: MetaErrorInfo | None = None,
        indexes: list[int] | None = None,
        excluded_images: list[ExcludedImage] | None = None,
        **identifiers: object,
    ) -> None:
        super().__init__(code)
        if code not in _ERRORS:
            raise ValueError(f"정해지지 않은 오류 code: {code}")
        self.code = code
        self.fields = fields or []
        self.meta = meta
        self.indexes = indexes
        self.excluded_images = excluded_images
        self.identifiers = identifiers

    def response(self) -> JSONResponse:
        status, message = _ERRORS[self.code]
        body = InstagramErrorResponse(
            error=InstagramErrorDetail(
                code=self.code,
                message=message,
                fields=self.fields,
                meta=self.meta,
                indexes=self.indexes,
                excluded_images=self.excluded_images,
            ),
            **self.identifiers,
        )
        headers = {"WWW-Authenticate": "Bearer"} if status == 401 else None
        return JSONResponse(status_code=status, content=body.model_dump(exclude_none=True), headers=headers)


def _check_service_token(authorization: str | None) -> None:
    expected = os.environ.get(SERVICE_TOKEN_ENV, "").strip()
    if len(expected) < SERVICE_TOKEN_MIN_LENGTH:
        logger.warning("서비스 토큰이 설정되지 않았거나 짧아 /instagram/*을 막습니다")
        raise InstagramFailure("SERVICE_UNAVAILABLE")
    scheme, _, given = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(given.strip().encode(), expected.encode()):
        raise InstagramFailure("UNAUTHORIZED")


def _field_path(loc: tuple) -> str:
    # ("body", "stores", 0, "name") → "stores[0].name". 칸 이름으로 시작하지 않으면 칸을 특정할 수 없어 빈 글자.
    parts = loc[1:] if loc and loc[0] == "body" else loc
    if not parts or not isinstance(parts[0], str):
        return ""
    path = ""
    for part in parts:
        path += f"[{part}]" if isinstance(part, int) else (f".{part}" if path else str(part))
    return path


class InstagramRoute(APIRoute):
    """/instagram/* 경로 공통 처리.

    1. 요청 본문을 읽기 전에 서비스 토큰을 검사한다.
    2. 입력 형식 오류·InstagramFailure·예상 밖 오류를 이 API의 오류 모양으로 바꾼다.
       입력 값·검증 메시지 원문은 넣지 않고 문제 칸 이름만 돌려준다(사진 주소가 섞일 수 있음).
    """

    def get_route_handler(self) -> Callable:
        original = super().get_route_handler()
        path = self.path

        async def handler(request: Request) -> Response:
            try:
                _check_service_token(request.headers.get("authorization"))
                return await original(request)
            except InstagramFailure as failure:
                failed = failure
            except RequestValidationError as error:
                fields = list(dict.fromkeys(_field_path(tuple(e.get("loc", ()))) for e in error.errors()))
                failed = InstagramFailure("INVALID_REQUEST", fields=[f for f in fields if f])
            except StarletteHTTPException as error:
                if error.status_code != 400:  # 본문 JSON을 읽지 못함만 INVALID_REQUEST로 바꾼다
                    raise
                failed = InstagramFailure("INVALID_REQUEST")
            except Exception as error:  # noqa: BLE001 - 원문이 로그에 남지 않게 종류 이름만 남긴다
                logger.error("instagram %s 예상 밖 오류: %s", path, type(error).__name__)
                failed = InstagramFailure("INTERNAL_ERROR")
            logger.warning("instagram %s 오류: %s", path, failed.code)
            return failed.response()

        return handler


router = APIRouter(prefix="/instagram", route_class=InstagramRoute)

_ERROR_RESPONSES: dict[int | str, dict] = {
    status: {"model": InstagramErrorResponse} for status in sorted({s for s, _ in _ERRORS.values()})
}


def _new_client() -> InstagramClient:
    return InstagramClient(InstagramConfig.from_env())


def get_instagram_client_factory() -> Callable[[], InstagramClient]:
    """호출마다 새 Meta 클라이언트를 만드는 함수를 넘긴다. 테스트에서는 dependency_overrides로 가짜를 끼운다."""
    return _new_client


ClientFactory = Annotated[Callable[[], InstagramClient], Depends(get_instagram_client_factory)]


def _with_client(factory: Callable[[], InstagramClient], work: Callable[[InstagramClient], _T]) -> _T:
    """클라이언트를 만들어 work를 하고 닫는다. 설정이 없으면 SERVICE_UNAVAILABLE.

    닫기 실패는 결과와 상관없으므로 로그만 남긴다(게시 결과를 덮으면 Backend가 잘못 판단한다).
    """
    try:
        client = factory()
    except InstagramConfigError:
        logger.warning("인스타 게시 설정(IG_*)이 없거나 잘못되었습니다")
        raise InstagramFailure("SERVICE_UNAVAILABLE") from None
    try:
        return work(client)
    finally:
        try:
            client.close()
        except InstagramCloseError:
            logger.warning("Meta HTTP 연결을 닫지 못했습니다")


def _meta_failure(error: Exception, **identifiers: object) -> InstagramFailure:
    """Meta에 닿지 못함·끝 시각에 끊김은 META_UNAVAILABLE, Meta 오류는 일시 장애/거절로 나눈다."""
    if isinstance(error, (InstagramNetworkError, DeadlineExceededError)):
        return InstagramFailure("META_UNAVAILABLE", **identifiers)
    if isinstance(error, InstagramApiError):
        return InstagramFailure(
            "META_UNAVAILABLE" if is_meta_unavailable(error) else "META_REJECTED",
            meta=MetaErrorInfo(http_status=error.http_status, code=error.code, subcode=error.subcode),
            **identifiers,
        )
    raise TypeError(type(error).__name__)


@router.get("/limit", response_model=LimitResponse, responses=_ERROR_RESPONSES)
def get_limit(factory: ClientFactory) -> LimitResponse:
    """남은 게시 한도 조회. 게시 한도를 쓰지 않는 읽기 요청이다. 게시를 막을지·미룰지는 Backend가 정한다."""
    try:
        limit = _with_client(factory, lambda client: client.get_publishing_limit())
    except (InstagramNetworkError, DeadlineExceededError, InstagramApiError) as error:
        raise _meta_failure(error) from None
    return LimitResponse(
        used=limit.used, total=limit.total, window_seconds=limit.window_seconds, remaining=limit.remaining
    )
