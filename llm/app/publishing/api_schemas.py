"""인스타 게시 API(/instagram/*)의 요청·응답 Schema (#74 4절 합의 모양).

LLM 서비스 내부 전용이다. Backend만 부른다(서비스 토큰 검사는 api.py).
계약은 PR 2 이후 shared/contracts/instagram-publish.md로 옮긴다.
"""

import base64
import binascii
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from app.publishing.instagram import CAROUSEL_MAX
from app.publishing.sns_jpeg import MAX_SOURCE_BYTES

# 줄바꿈·겹친 띄어쓰기는 가게 줄을 만들 때 한 칸으로 줄인다. 여기서는 비어 있지 않은지만 본다.
_Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
# 해시태그 하나: #으로 시작하고 띄어쓰기·# 없이 한 단어 (예: #꿀떡트럭)
_Hashtag = Annotated[str, StringConstraints(pattern=r"^#[^\s#]+$")]
# Backend가 저장한 준비 요청 식별자. 로그에 남으므로 짧은 기호 문자열만 받는다.
_RequestId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._:-]{1,128}$")]
# Meta 계정·컨테이너 ID (숫자). 다른 값은 Meta 주소에 넣지 않는다.
_MetaId = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,32}$")]
# Backend가 sending에 커밋한 계획 해시. 모양은 Backend가 정하므로 짧은 기호 문자열만 본다.
_PlanHash = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._:+/=-]{1,256}$")]
_Sha256Hex = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
MAX_SOURCE_BASE64 = -(-MAX_SOURCE_BYTES // 3) * 4


class PrepareStore(BaseModel):
    """준비 요청의 가게 하나. images[i]와 stores[i]가 짝이다. 글은 사장님이 확인한 값 그대로다(LLM이 고치지 않음)."""

    model_config = ConfigDict(extra="forbid")

    name: _Text
    place: _Text
    start_at: AwareDatetime
    end_at: AwareDatetime
    post: _Text  # 가게 1곳 게시글 본문 (1장 게시, 캐러셀에서 1장만 남을 때)
    short_post: _Text | None = None  # 캐러셀용 짧은 게시글 (사진 2장 이상이면 필요)
    hashtags: list[_Hashtag] = Field(default_factory=list, max_length=5)  # 가게 1곳 게시용, 0~5개


class CaptionPreviewRequest(BaseModel):
    """One store, or a regional carousel of 2–10 stores, before approval."""

    model_config = ConfigDict(extra="forbid")

    store: PrepareStore | None = None
    stores: list[PrepareStore] | None = Field(default=None, min_length=2, max_length=CAROUSEL_MAX)
    region: _Text | None = None

    @model_validator(mode="after")
    def _one_mode(self) -> "CaptionPreviewRequest":
        if (self.store is None) == (self.stores is None):
            raise ValueError("Provide either store or stores")
        if self.stores is not None and self.region is None:
            raise ValueError("region is required for stores")
        if self.store is not None and self.region is not None:
            raise ValueError("region is only valid for stores")
        return self


class CaptionPreviewResponse(BaseModel):
    caption: str


class ConvertJpegRequest(BaseModel):
    """Confirmed SNS PNG bytes and expected SHA-256 for JPEG conversion."""

    model_config = ConfigDict(extra="forbid")

    png_base64: Annotated[str, Field(min_length=1, max_length=MAX_SOURCE_BASE64)]
    expected_png_sha256: _Sha256Hex

    @field_validator("png_base64")
    @classmethod
    def _check_base64(cls, value: str) -> str:
        try:
            decoded = base64.b64decode(value, validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("INVALID_BASE64") from None
        if not decoded:
            raise ValueError("EMPTY_IMAGE")
        return value


class ConvertJpegResponse(BaseModel):
    """Converted JPEG payload and integrity metadata for Backend R2 storage."""

    model_config = ConfigDict(extra="forbid")

    jpeg_base64: str
    jpeg_sha256: str
    width: int
    height: int
    byte_length: int
    source_png_sha256: str


class PrepareRequest(BaseModel):
    """POST /instagram/prepare 요청 (#74 4절 '준비 요청')."""

    model_config = ConfigDict(extra="forbid")

    request_id: _RequestId
    prepare_call_id: UUID  # 호출(attempt)마다 Backend가 새로 만든다. 대조용으로만 쓴다
    deadline_at: AwareDatetime  # LLM이 반드시 답할 시각
    images: list[str] = Field(min_length=1, max_length=CAROUSEL_MAX)  # 서명된 HTTPS 주소. 순서 = 캐러셀 순서
    url_expires_at: AwareDatetime  # 사진 주소 중 가장 먼저 끝나는 시각
    region: _Text | None = None  # 지역 캐러셀 해시태그용 (사진 2장 이상이면 필요)
    stores: list[PrepareStore] = Field(min_length=1, max_length=CAROUSEL_MAX)


class PrepareResponse(BaseModel):
    """POST /instagram/prepare 응답 (#74 4절 '준비 응답'). 사진은 위치(index)로만 가리킨다."""

    prepare_request_id: str
    outcome: Literal["PREPARED"] = "PREPARED"
    meta_attempted: Literal[True] = True
    meta_request_id: str | None = None
    error_code: None = None
    result: Literal["prepared"]
    request_id: str
    prepare_call_id: str
    account_id: str
    container_id: str
    included_indexes: list[int]
    excluded_images: list["ExcludedImage"]
    single_image_fallback: bool
    caption: str
    prepared_at: datetime
    execution_finished_at: datetime
    expires_at: datetime


class PublishRequest(BaseModel):
    """POST /instagram/publish 요청 (#74 4절 '게시 요청'). 네 값은 Backend가 sending에 커밋한 값이다.

    인증은 이 값들이 아니라 서비스 토큰으로 한다.
    """

    model_config = ConfigDict(extra="forbid")

    account_id: _MetaId
    container_id: _MetaId
    plan_hash: _PlanHash
    send_id: _RequestId


class PublishResponse(BaseModel):
    """POST /instagram/publish 응답 (#74 4절 '게시 응답'). 값이 없는 media_id는 응답에서 뺀다.

    result
      published          올라감. media_id 있음
      already_published  보내기 전에 보니 이미 PUBLISHED. 다시 보내지 않았고 게시물 ID는 모른다
      uncertain          보냈지만 결과를 모른다. /instagram/reconcile로 같은 컨테이너만 확인한다
    """

    result: Literal["published", "already_published", "uncertain"]
    account_id: str
    container_id: str
    media_id: str | None = None
    plan_hash: str
    send_id: str


class ReconcileRequest(BaseModel):
    """POST /instagram/reconcile 요청 (#74 3절). 상태를 읽기만 한다."""

    model_config = ConfigDict(extra="forbid")

    account_id: _MetaId
    container_id: _MetaId


class ReconcileResponse(BaseModel):
    """컨테이너 상태. PUBLISHED만 '게시됨(외부 ID 미확인)'이고, 그 밖의 상태로 미게시를 확정하지 않는다."""

    account_id: str
    container_id: str
    status_code: str


class LimitResponse(BaseModel):
    """GET /instagram/limit 응답. Meta가 직전 window_seconds 동안 센 값이다."""

    used: int  # 이미 쓴 게시 수 (캐러셀도 1건)
    total: int  # 한도
    window_seconds: int  # 세는 기간 (86400 = 24시간, 계속 움직이는 기간)
    remaining: int  # total - used, 0 아래로는 내려가지 않는다


class MetaErrorInfo(BaseModel):
    """Meta가 준 HTTP 상태·code·subcode. Meta 원문 메시지·fbtrace_id는 넣지 않는다."""

    http_status: int | None = None
    code: int | None = None
    subcode: int | None = None


class ExcludedImage(BaseModel):
    """준비에서 뺀 사진 하나. reason은 image_rejected 하나다(사진 내용 code로 거절됨)."""

    index: int  # 준비 요청 images의 위치 (0부터)
    reason: str
    http_status: int | None = None
    meta_code: int | None = None
    meta_subcode: int | None = None


class InstagramErrorDetail(BaseModel):
    code: str  # 4절 오류 표의 code (INVALID_REQUEST·UNAUTHORIZED·SERVICE_UNAVAILABLE·INTERNAL_ERROR 포함)
    message: str  # code마다 정해진 안내 문장. 토큰·사진 주소·Meta 원문은 넣지 않는다
    fields: list[str]  # 문제가 있는 요청 칸. 특정할 수 없으면 빈 목록
    meta: MetaErrorInfo | None = None  # Meta가 준 값이 있을 때만
    indexes: list[int] | None = None  # 준비를 멈추게 한 사진 위치 (IMAGE_FETCH_FAILED 등)
    excluded_images: list[ExcludedImage] | None = None  # 모든 사진이 빠졌을 때(IMAGES_REJECTED)


class InstagramErrorResponse(BaseModel):
    """/instagram/* 오류 응답. 값이 없는 칸은 응답에서 뺀다.

    식별자는 성공 응답과 같은 자리(맨 위)에 그대로 돌려준다. 요청을 해석하지 못한 오류(INVALID_REQUEST)와
    인증 오류에는 식별자·execution_finished_at을 지어내 채우지 않는다(#74 4절).
    """

    error: InstagramErrorDetail
    # 준비
    prepare_request_id: str | None = None
    outcome: Literal["PRECHECK_FAILED", "META_REJECTED", "META_UNKNOWN"] | None = None
    meta_attempted: bool | None = None
    meta_request_id: str | None = None
    error_code: str | None = None
    request_id: str | None = None
    prepare_call_id: str | None = None
    execution_finished_at: datetime | None = None
    # 게시·대조
    account_id: str | None = None
    container_id: str | None = None
    send_id: str | None = None
    plan_hash: str | None = None
    media_publish_sent: bool | None = None  # /instagram/publish 오류에만. 이번 호출이 게시 요청을 보냈는지


PrepareResponse.model_rebuild()  # ExcludedImage가 아래에 정의되어 있어 마지막에 연결한다
