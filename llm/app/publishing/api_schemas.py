"""인스타 게시 API(/instagram/*)의 요청·응답 Schema (#74 4절 합의 모양).

LLM 서비스 내부 전용이다. Backend만 부른다(서비스 토큰 검사는 api.py).
계약은 PR 2 이후 shared/contracts/instagram-publish.md로 옮긴다.
"""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from app.publishing.instagram import CAROUSEL_MAX

# 줄바꿈·겹친 띄어쓰기는 가게 줄을 만들 때 한 칸으로 줄인다. 여기서는 비어 있지 않은지만 본다.
_Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
# 해시태그 하나: #으로 시작하고 띄어쓰기·# 없이 한 단어 (예: #꿀떡트럭)
_Hashtag = Annotated[str, StringConstraints(pattern=r"^#[^\s#]+$")]
# Backend가 저장한 준비 요청 식별자. 로그에 남으므로 짧은 기호 문자열만 받는다.
_RequestId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._:-]{1,128}$")]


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
