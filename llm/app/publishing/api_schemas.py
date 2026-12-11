"""인스타 게시 API(/instagram/*)의 요청·응답 Schema (#74 4절 합의 모양).

LLM 서비스 내부 전용이다. Backend만 부른다(서비스 토큰 검사는 api.py).
계약은 PR 2 이후 shared/contracts/instagram-publish.md로 옮긴다.
"""

from pydantic import BaseModel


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
    execution_finished_at: str | None = None
    # 게시·대조
    account_id: str | None = None
    container_id: str | None = None
    send_id: str | None = None
    plan_hash: str | None = None
    media_publish_sent: bool | None = None  # /instagram/publish 오류에만. 이번 호출이 게시 요청을 보냈는지
