"""인스타 게시 HTTP API (/instagram/*, #74 4절). LLM 서비스 내부 전용이며 Backend만 부른다.

경로
  GET  /instagram/limit          남은 게시 한도 조회 (읽기만)
  POST /instagram/preview        게시용 단일 매장·지역 캐러셀 문구 미리보기 (Meta 호출 없음)
  POST /instagram/convert-jpeg   확정 SNS PNG 해시 검증 및 게시용 JPEG 변환 (Meta 호출 없음)
  POST /instagram/prepare    게시 준비: 최종 컨테이너를 FINISHED까지 만들고 멈춘다. 게시 요청은 보내지 않는다
  POST /instagram/publish    준비한 컨테이너 게시: 게시 요청을 많아야 한 번 보낸다. 오류에는 media_publish_sent
  POST /instagram/reconcile  결과 불명인 컨테이너 상태만 읽는다

서비스 토큰 (#74 4절 '서비스 인증', 전달 방식은 Infra와 확정 전까지 아래로 둔다)
- 환경변수 LLM_SERVICE_TOKEN(32자 이상)과 요청 헤더 `Authorization: Bearer <토큰>`을 같은 시간이 걸리는 비교로 맞춘다.
- 토큰이 설정되지 않았거나 32자보다 짧으면 /instagram/* 전체를 막는다(503 SERVICE_UNAVAILABLE).
- 토큰이 없거나 틀리면 401 UNAUTHORIZED. 요청 본문을 읽기 전에 검사하므로, 인증되지 않은 요청에는
  요청 식별자를 되돌려주지 않는다.
- Meta 호출이 필요한 경로는 Meta 설정(IG_USER_ID·IG_API_HOST·IG_ACCESS_TOKEN)이 없을 때 503 SERVICE_UNAVAILABLE이다.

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

import base64
import logging
from hashlib import sha256
from uuid import uuid4
from contextvars import ContextVar
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Annotated, TypeVar

from fastapi import APIRouter, Depends, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.generators.caption import (
    CaptionError,
    CarouselPost,
    PostStore,
    build_single_caption,
    carousel_caption_builder,
    region_hashtags,
)
from app.publishing.api_schemas import (
    CaptionPreviewRequest,
    CaptionPreviewResponse,
    ConvertJpegRequest,
    ConvertJpegResponse,
    ExcludedImage,
    InstagramErrorDetail,
    InstagramErrorResponse,
    LimitResponse,
    MetaErrorInfo,
    PrepareRequest,
    PrepareResponse,
    PrepareStore,
    PublishRequest,
    PublishResponse,
    ReconcileRequest,
    ReconcileResponse,
)
from app.publishing.checks import check_image_url
from app.publishing.sns_jpeg import JpegConversionError, convert_sns_png
from app.service_auth import SERVICE_TOKEN_ENV, SERVICE_TOKEN_MIN_LENGTH, service_token_status  # noqa: F401 (테스트가 이름을 쓴다)
from app.publishing.instagram import (
    CarouselImageFailure,
    CarouselPreparationError,
    ContainerNotReadyError,
    DeadlineExceededError,
    InstagramApiError,
    InstagramClient,
    InstagramCloseError,
    InstagramConfig,
    InstagramConfigError,
    InstagramNetworkError,
    PreparationRefusedError,
    PreparationStoppedError,
    PublishNotSentError,
    PublishRejectedError,
    is_caption_rejection,
    is_meta_unavailable,
)

logger = logging.getLogger(__name__)

_T = TypeVar("_T")

_prepare_context: ContextVar[str | None] = ContextVar("prepare_context", default=None)

PUBLISH_PATH = "/instagram/publish"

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
    "SOURCE_HASH_MISMATCH": (422, "원본 이미지 해시가 일치하지 않습니다"),
    "SOURCE_PNG_INVALID": (422, "올바른 PNG 이미지가 아닙니다"),
    "SOURCE_TOO_LARGE": (422, "이미지가 허용 크기 또는 해상도를 넘습니다"),
    "SOURCE_ALPHA_UNSUPPORTED": (422, "투명 배경이 있는 PNG는 변환할 수 없습니다"),
    "PUBLISH_IMAGE_UNSUPPORTED": (422, "이미지가 Instagram 게시 규격에 맞지 않습니다"),
    "JPEG_NOT_ELIGIBLE": (422, "변환된 JPEG가 Instagram 게시 규격에 맞지 않습니다"),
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
        content = body.model_dump(mode="json", exclude_none=True)
        if body.outcome is not None:
            for field in ("meta_request_id", "container_id", "meta_attempted"):
                content[field] = getattr(body, field)
        return JSONResponse(status_code=status, content=content, headers=headers)


def _check_service_token(authorization: str | None) -> None:
    status = service_token_status(authorization)
    if status == "not_configured":
        logger.warning("서비스 토큰이 설정되지 않았거나 짧아 /instagram/*을 막습니다")
        raise InstagramFailure("SERVICE_UNAVAILABLE")
    if status == "unauthorized":
        raise InstagramFailure("UNAUTHORIZED")


# 오류 fields에 쓸 수 있는 칸 이름: 요청 스키마에 정의된 이름뿐이다. 요청 키는 아무 글자나 될 수 있으므로
# (서명된 사진 주소·토큰도 키 이름으로 올 수 있다) 모르는 키 이름은 응답에 그대로 쓰지 않는다(#76 Backend 리뷰).
_KNOWN_FIELDS = frozenset(
    name
    for model in (
        CaptionPreviewRequest,
        ConvertJpegRequest,
        PrepareRequest,
        PrepareStore,
        PublishRequest,
        ReconcileRequest,
    )
    for name in model.model_fields
)


def _field_path(loc: tuple) -> str:
    """("body", "stores", 0, "name") → "stores[0].name".

    스키마에 있는 칸 이름과 배열 위치만 쓴다. 모르는 이름(추가 키, 내부 타입 표시 등)이 나오면 거기서 멈추고
    바로 위 칸까지만 돌려준다. 맨 위의 모르는 키처럼 위 칸이 없으면 빈 글자(칸을 특정할 수 없음).
    """
    parts = loc[1:] if loc and loc[0] == "body" else loc
    path = ""
    for part in parts:
        if isinstance(part, int) and not isinstance(part, bool) and path:
            path += f"[{part}]"
        elif isinstance(part, str) and part in _KNOWN_FIELDS:
            path += f".{part}" if path else part
        else:
            break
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
            token = _prepare_context.set(None)
            try:
                return await handle(request)
            finally:
                _prepare_context.reset(token)

        async def handle(request: Request) -> Response:
            if path == "/instagram/prepare":
                key = request.headers.get("Idempotency-Key")
                _prepare_context.set(sha256(("instagram/prepare:" + key).encode()).hexdigest() if key else str(uuid4()))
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
            if path == PUBLISH_PATH and failed.code != "INTERNAL_ERROR":
                # 인증·형식 오류 등 경로 함수 밖에서 멈춘 경우도 게시 요청은 보내지 않았다.
                # 예상 밖 오류(500)는 보냈는지 판별할 수 없어 넣지 않는다(Backend는 결과 불명으로 본다).
                failed.identifiers.setdefault("media_publish_sent", False)
            if path == "/instagram/prepare":
                failed.identifiers.setdefault("prepare_request_id", _prepare_context.get())
                failed.identifiers.setdefault("outcome", "META_UNKNOWN" if failed.code == "INTERNAL_ERROR" else "PRECHECK_FAILED")
                failed.identifiers.setdefault("meta_attempted", None if failed.code == "INTERNAL_ERROR" else False)
                failed.identifiers.setdefault("error_code", failed.code)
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


@router.post("/preview", response_model=CaptionPreviewResponse, responses=_ERROR_RESPONSES)
def preview_caption(request: CaptionPreviewRequest, response: Response) -> CaptionPreviewResponse:
    """Assemble the confirmed caption before approval, without creating a container."""
    items = request.stores if request.stores is not None else [request.store]
    stores = []
    for index, item in enumerate(items):
        assert item is not None
        try:
            stores.append(PostStore(item.name, item.place, item.start_at, item.end_at))
        except ValueError:
            field = f"stores[{index}].end_at" if request.stores is not None else "store.end_at"
            raise InstagramFailure("INVALID_REQUEST", fields=[field]) from None
    if request.stores is not None:
        if any(item.short_post is None for item in request.stores):
            raise InstagramFailure("INVALID_REQUEST", fields=[
                f"stores[{i}].short_post" for i, item in enumerate(request.stores) if item.short_post is None
            ])
        try:
            region_hashtags(request.region or "")
        except ValueError:
            raise InstagramFailure("INVALID_REQUEST", fields=["region"]) from None
    try:
        if request.stores is None:
            item = items[0]
            assert item is not None
            caption = build_single_caption(item.post, stores[0], item.hashtags)
        else:
            posts = [CarouselPost(store=store, short_post=item.short_post or "", post=item.post,
                                  hashtags=tuple(item.hashtags)) for store, item in zip(stores, request.stores)]
            caption = carousel_caption_builder(posts, request.region or "")(tuple(range(len(posts))))
    except CaptionError:
        raise InstagramFailure("CAPTION_INVALID") from None
    response.headers["Cache-Control"] = "no-store"
    return CaptionPreviewResponse(caption=caption)


@router.post("/convert-jpeg", response_model=ConvertJpegResponse, responses=_ERROR_RESPONSES)
def convert_jpeg(request: ConvertJpegRequest, response: Response) -> ConvertJpegResponse:
    """Verify the confirmed PNG SHA-256 and convert it into a publication JPEG without touching Meta."""
    raw = base64.b64decode(request.png_base64, validate=True)
    try:
        converted = convert_sns_png(raw, expected_png_sha256=request.expected_png_sha256)
    except JpegConversionError as error:
        code = str(error)
        if code == "JPEG_CONVERTER_UNAVAILABLE":
            raise InstagramFailure("SERVICE_UNAVAILABLE") from None
        if code in _ERRORS:
            raise InstagramFailure(code) from None
        raise InstagramFailure("INTERNAL_ERROR") from None
    response.headers["Cache-Control"] = "no-store"
    return ConvertJpegResponse(
        jpeg_base64=base64.b64encode(converted.body).decode("ascii"),
        jpeg_sha256=converted.jpeg_sha256,
        width=converted.width,
        height=converted.height,
        byte_length=len(converted.body),
        source_png_sha256=converted.source_png_sha256,
    )


# ---- POST /instagram/prepare ----


def _excluded(failures: tuple[CarouselImageFailure, ...]) -> list[ExcludedImage]:
    return [
        ExcludedImage(
            index=f.index,
            reason=f.reason,
            http_status=f.http_status,
            meta_code=f.meta_code,
            meta_subcode=f.meta_subcode,
        )
        for f in failures
    ]


def _caption_builder(request: PrepareRequest) -> Callable[[tuple[int, ...]], str]:
    """요청 검사를 통과한 뒤 글 함수를 만든다. 문제가 있으면 INVALID_REQUEST(칸 이름) 또는 CAPTION_INVALID.

    받은 글은 고치지 않고 가게 줄·해시태그만 붙인다(caption.py). '프로필 링크' 줄은 넣지 않는다(#74 정할 것 10).
    """
    fields: list[str] = []
    if len(request.stores) != len(request.images):
        fields.append("stores")
    fields += [f"images[{i}]" for i, url in enumerate(request.images) if check_image_url(url)]
    stores: list[PostStore] = []
    for i, item in enumerate(request.stores):
        try:
            stores.append(PostStore(item.name, item.place, item.start_at, item.end_at))
        except ValueError:  # 영업 끝 시각이 시작보다 앞섬
            fields.append(f"stores[{i}].end_at")
    carousel = len(request.images) >= 2
    if carousel:
        if request.region is None:
            fields.append("region")
        else:
            try:
                region_hashtags(request.region)
            except ValueError:  # 기호만 있어 해시태그를 만들 수 없음
                fields.append("region")
        fields += [f"stores[{i}].short_post" for i, item in enumerate(request.stores) if item.short_post is None]
    if fields:
        raise _prepare_failure(request, "INVALID_REQUEST", fields=fields)
    try:
        if not carousel:
            only, store = request.stores[0], stores[0]
            caption = build_single_caption(only.post, store, only.hashtags)
            return lambda _included: caption
        posts = [
            CarouselPost(store=store, short_post=item.short_post or "", post=item.post, hashtags=tuple(item.hashtags))
            for store, item in zip(stores, request.stores)
        ]
        return carousel_caption_builder(posts, request.region or "")
    except CaptionError:
        raise _prepare_failure(request, "CAPTION_INVALID") from None


def _prepare_failure(request: PrepareRequest, code: str, *, finished_at: datetime | None = None, **detail: object) -> InstagramFailure:
    """준비 오류. 요청 식별자와 execution_finished_at(Meta 요청이 모두 끝난 뒤의 LLM 서버 시각)을 함께 돌려준다."""
    return InstagramFailure(
        code,
        request_id=request.request_id,
        prepare_call_id=str(request.prepare_call_id),
        execution_finished_at=finished_at or datetime.now(timezone.utc),
        **detail,
    )


def _prepare_error(request: PrepareRequest, error: Exception) -> InstagramFailure:
    """InstagramClient.prepare의 오류를 #74 4절 '준비 단계 오류' code로 바꾼다. 어느 경우든 올라간 것은 없다."""
    finished_at = getattr(error, "execution_finished_at", None)

    def fail(code: str, **detail: object) -> InstagramFailure:
        return _prepare_failure(request, code, finished_at=finished_at, **detail)

    if isinstance(error, PreparationRefusedError):  # DEADLINE_TOO_CLOSE·IMAGE_URL_EXPIRING
        return fail(error.code)
    if isinstance(error, PreparationStoppedError):  # IMAGE_FETCH_FAILED·IMAGE_CONTAINER_FAILED·CONTAINER_NOT_READY
        meta = None
        if error.http_status is not None:
            meta = MetaErrorInfo(http_status=error.http_status, code=error.meta_code, subcode=error.meta_subcode)
        return fail(error.code, indexes=list(error.indexes), meta=meta)
    if isinstance(error, CarouselPreparationError):  # 모든 사진이 사진 내용 code로 빠짐
        return fail("IMAGES_REJECTED", excluded_images=_excluded(error.failures))
    if isinstance(error, CaptionError):
        return fail("CAPTION_INVALID")
    if isinstance(error, (ContainerNotReadyError, DeadlineExceededError)):
        # 정해진 시간 안에 준비되지 않음. 끝 시각(최대 960초)에 감시 타이머가 끊은 경우도 여기다(PR 2 제안)
        return fail("CONTAINER_NOT_READY")
    if isinstance(error, InstagramApiError) and is_caption_rejection(error):
        return fail("CAPTION_INVALID", meta=MetaErrorInfo(http_status=error.http_status, code=error.code, subcode=error.subcode))
    if isinstance(error, (InstagramNetworkError, InstagramApiError)):
        failure = _meta_failure(error)
        return fail(failure.code, meta=failure.meta)
    raise error


@router.post("/prepare", response_model=PrepareResponse, responses=_ERROR_RESPONSES)
def prepare(request: PrepareRequest, factory: ClientFactory) -> PrepareResponse:
    """게시 준비 (#74 2·4절). 최종 컨테이너를 FINISHED까지 만들고 멈춘다. 게시 요청은 보내지 않는다.

    받은 때부터 최대 960초(또는 deadline_at 중 이른 쪽) 안에 답한다. 사진 주소는 응답·로그에 넣지 않는다.
    """
    caption = _caption_builder(request)

    def work(client: InstagramClient) -> PrepareResponse:
        try:
            prepared = client.prepare(
                request.images, caption, deadline_at=request.deadline_at, url_expires_at=request.url_expires_at
            )
        except Exception as error:  # noqa: BLE001 - 아는 오류만 code로 바꾸고 나머지는 그대로 낸다
            try:
                failure = _prepare_error(request, error)
            except Exception:
                failure = _prepare_failure(request, "INTERNAL_ERROR")
            attempted = client.prepare_meta_attempted
            explicit = (
                isinstance(error, InstagramApiError) and not is_meta_unavailable(error) and error.code is not None
                or isinstance(error, CarouselPreparationError)
                or isinstance(error, PreparationStoppedError) and error.code == "IMAGE_FETCH_FAILED"
            )
            outcome = "META_UNKNOWN"
            if failure.code != "INTERNAL_ERROR":
                if attempted is False:
                    outcome = "PRECHECK_FAILED"
                elif attempted is True and explicit:
                    outcome = "META_REJECTED"
            failure.identifiers.update(
                outcome=outcome,
                meta_attempted=attempted,
                meta_request_id=client.prepare_meta_request_id,
                container_id=client.prepare_container_id,
            )
            raise failure from None
        return PrepareResponse(
            prepare_request_id=_prepare_context.get() or str(uuid4()),
            meta_request_id=client.prepare_meta_request_id,
            result="prepared",
            request_id=request.request_id,
            prepare_call_id=str(request.prepare_call_id),
            account_id=client.account_id,
            container_id=prepared.container_id,
            included_indexes=list(prepared.included_indexes),
            excluded_images=_excluded(prepared.excluded_images),
            single_image_fallback=prepared.single_image_fallback,
            caption=prepared.caption,
            prepared_at=prepared.prepared_at,
            execution_finished_at=prepared.execution_finished_at,
            expires_at=prepared.expires_at,
        )

    try:
        return _with_client(factory, work)
    except InstagramFailure as failure:
        if failure.code == "SERVICE_UNAVAILABLE" and "request_id" not in failure.identifiers:
            raise _prepare_failure(request, "SERVICE_UNAVAILABLE") from None  # 설정 없음: 식별자를 붙여 돌려준다
        raise


# ---- POST /instagram/publish · /instagram/reconcile ----


def _meta_info(error: PublishNotSentError | PublishRejectedError) -> MetaErrorInfo | None:
    if error.http_status is None:
        return None
    return MetaErrorInfo(http_status=error.http_status, code=error.meta_code, subcode=error.meta_subcode)


@router.post("/publish", response_model=PublishResponse, response_model_exclude_none=True, responses=_ERROR_RESPONSES)
def publish(request: PublishRequest, factory: ClientFactory) -> PublishResponse:
    """준비한 컨테이너 게시 (#74 2·4절). Backend가 sending을 커밋한 뒤 한 번만 부른다. 자동 재전송 금지.

    성공 응답과 경로 함수 안에서 난 오류에는 account_id·container_id·plan_hash·send_id를 그대로 돌려준다.
    토큰·형식 오류(400·401·토큰 미설정 503)와 예상 밖 오류(500)에는 돌려주지 않는다(계약 1.4).
    오류에는 media_publish_sent(이번 호출이 게시 요청을 보냈는지)를 넣는다. 500에는 넣지 않는다(보냈는지 모름).
    결과 불명은 200 uncertain이다.
    """
    echo = {
        "account_id": request.account_id,
        "container_id": request.container_id,
        "plan_hash": request.plan_hash,
        "send_id": request.send_id,
    }

    def work(client: InstagramClient) -> PublishResponse:
        try:
            outcome = client.publish_prepared(request.container_id, account_id=request.account_id)
        except PublishNotSentError as error:
            raise InstagramFailure(error.code, meta=_meta_info(error), media_publish_sent=False, **echo) from None
        except PublishRejectedError as error:
            raise InstagramFailure(error.code, meta=_meta_info(error), media_publish_sent=True, **echo) from None
        if outcome.result == "uncertain":
            logger.warning("instagram 게시 결과 불명: container_id=%s send_id=%s", request.container_id, request.send_id)
        return PublishResponse(result=outcome.result, media_id=outcome.media_id, **echo)  # type: ignore[arg-type]

    try:
        return _with_client(factory, work)
    except InstagramFailure as failure:
        if failure.code == "SERVICE_UNAVAILABLE" and "send_id" not in failure.identifiers:
            # 게시 설정 없음: 클라이언트를 만들지 못해 게시 요청을 보내지 않았다
            raise InstagramFailure("SERVICE_UNAVAILABLE", media_publish_sent=False, **echo) from None
        raise


@router.post("/reconcile", response_model=ReconcileResponse, responses=_ERROR_RESPONSES)
def reconcile(request: ReconcileRequest, factory: ClientFactory) -> ReconcileResponse:
    """결과 불명인 컨테이너 상태를 한 번 읽는다 (#74 3절). 게시 요청은 보내지 않으며 여러 번 불러도 안전하다."""
    echo = {"account_id": request.account_id, "container_id": request.container_id}

    def work(client: InstagramClient) -> ReconcileResponse:
        try:
            found = client.reconcile(request.container_id, account_id=request.account_id)
        except PublishNotSentError as error:  # ACCOUNT_MISMATCH: 조회하지 않았다
            raise InstagramFailure(error.code, **echo) from None
        except (InstagramNetworkError, DeadlineExceededError, InstagramApiError) as error:
            raise _meta_failure(error, **echo) from None
        return ReconcileResponse(status_code=found.status_code, **echo)

    try:
        return _with_client(factory, work)
    except InstagramFailure as failure:
        if failure.code == "SERVICE_UNAVAILABLE" and "container_id" not in failure.identifiers:
            raise InstagramFailure("SERVICE_UNAVAILABLE", **echo) from None
        raise
