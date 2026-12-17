"""Instagram 게시 클라이언트 (서비스 공식 비즈니스 계정).

1단계: Meta Graph API로 사진 1장 게시와 캐러셀 게시를 실제로 수행한다.
       캐러셀 게시글은 4단계부터 글 함수로만 받는다. 1단계(#67)에서 문자열로 받던 방식이 여기서 바뀌었다
       (app/에는 아직 post_carousel을 부르는 곳이 없다).
2단계: 남은 게시 한도 조회(get_publishing_limit).
4단계: 캐러셀 게시글은 '최종 포함 사진 위치 → 게시글' 함수(CaptionBuilder)로만 받는다. 사진을 뺀 뒤 남은 사진에
       맞춰 글을 만들어 빠진 사진의 가게 글이 남지 않는다. 문자열을 넘기면 요청을 보내기 전에 TypeError로 거부한다.
5단계: 캐러셀에서 사진 탓으로 준비되지 않은 이미지만 빼고 다시 묶으며, 게시 결과 불명은 상태 조회로 대조한다.
6단계(#74 합의): 준비와 게시를 나눈다. Backend가 그 사이에 계획과 전송 의도(sending)를 먼저 기록한다(#73).
  prepare           최종 컨테이너를 FINISHED까지 만들고 멈춘다. 게시 요청 없음. 끝 시각(최대 960초)에 감시 타이머가
                    연결을 닫는다. 결과·오류에 execution_finished_at.
  publish_prepared  계정·보조 잠금·컨테이너 상태를 확인하고 같은 컨테이너로 게시 요청을 많아야 한 번 보낸다.
                    published / already_published / uncertain, 보내기 전 중단(PublishNotSentError),
                    확인된 거절(PublishRejectedError).
  reconcile         계정을 확인하고 컨테이너 상태만 읽는다.
  post_image·post_carousel(준비부터 게시까지 한 번에)은 이전 흐름으로 남겨 둔다.

흐름 (Meta 문서 2026-12-09 확인, Graph API v27.0)
  사진 1장
    1. POST /{ig_user_id}/media          image_url, caption        → 컨테이너 ID
    2. GET  /{container_id}?fields=status_code  FINISHED가 될 때까지 확인
    3. POST /{ig_user_id}/media_publish  creation_id               → 게시물 ID
  캐러셀
    1. 사진마다 POST /media  image_url, is_carousel_item=true  → 사진 컨테이너 (모두 만든 뒤 한꺼번에 FINISHED 확인)
    2. POST /media  media_type=CAROUSEL, children=ID1,ID2,…, caption → 묶음 컨테이너 (FINISHED 확인)
    3. POST /media_publish  creation_id=묶음 컨테이너 ID      → 게시물 ID

지키는 것
- 토큰은 Authorization: Bearer 헤더로만 보낸다. URL에 넣지 않아 접속 기록·오류 메시지에 남지 않는다.
- 오류 메시지(str)에는 토큰·게시글·Meta 오류 원문을 넣지 않는다. 원문은 meta_message 속성에만 둔다.
- 게시 요청(media_publish)이 응답 없이 끊기거나, 서버 오류(5xx)로 끝나거나, 성공(2xx)인데 게시물 ID를
  읽을 수 없으면(빈 본문·HTML·배열 등) 올라갔는지 알 수 없다. 이때 다시 보내지 않고
  PublishUncertainError로 컨테이너 ID를 돌려준다 (중복 게시 방지). 명확한 거절(4xx)만 InstagramApiError다.
  컨테이너 상태로 대조하는 일은 5단계에서 한다.
- 게시 전 단계(컨테이너 만들기·상태 확인)는 실패해도 올라간 것이 없으므로 그대로 오류를 낸다.
- 게시 1건 전체 마감(total_timeout): Meta로 요청을 보낼 때마다 먼저 남은 시간을 확인하고,
  지났으면 보내지 않는다(DeadlineExceededError). 요청 하나의 타임아웃도 남은 시간을 넘지 않는다.
- 클라이언트가 직접 만든 HTTP 연결은 close() 또는 with 문으로 닫는다. 밖에서 넘긴 연결은 넘긴 쪽이 닫는다.
  닫기 실패는 InstagramCloseError다. with 블록 안에서 이미 오류가 났으면 그 오류를 덮지 않는다.

캐러셀에서 이미지를 빼는 기준 (#74 4·5절 합의, Meta 오류 코드 문서 2026-12-11 확인)
- 빼는 것은 사진 내용 문제가 Meta code로 확인된 경우 하나다.
  · 사진 컨테이너 만들기를 Meta가 사진 내용 문제(크기·형식·비율·종류)로 거절: HTTP 400이고 (code, subcode)
    짝이 문서와 같을 때(IMAGE_REJECTIONS). 일시 장애 표시(is_transient=true)가 붙은 거절은 빼지 않는다.
- 다음은 사진 탓인지 알 수 없으므로 빼지 않고 준비 전체를 멈춘다(PreparationStoppedError, 문제 사진 위치를 담음).
  · Meta가 사진을 가져오지 못함(IMAGE_FETCH_FAILURES): IMAGE_FETCH_FAILED. 주소 만료·전달 문제일 수 있다.
  · 사진 컨테이너 상태가 ERROR(원인 code 없음): IMAGE_CONTAINER_FAILED
  · 다른 사진은 FINISHED인데 이 사진만 max_wait가 지나도록 IN_PROGRESS: CONTAINER_NOT_READY
- 그 밖의 실패도 사진 탓이 아니다: 토큰·권한·호출 한도·게시 한도·계정 제한·Meta 일시 장애·네트워크·
  상태 조회 실패·처음 보는 상태값·준비된 사진 없이 시간 초과·전체 마감.
  이때는 남은 요청을 보내지 않고 원래 오류를 그대로 낸다. 게시 요청 전이라 올라간 것은 없다.

게시 요청 거절로 보는 code (#74 4절, 6단계 제안 — Backend 확인 필요)
- PUBLISH_LIMIT_REJECTIONS → PUBLISH_LIMIT_REACHED, PUBLISH_REJECTIONS → PUBLISH_REJECTED (publish_rejection_code).
  HTTP 400·일시 장애 표시 없음·짝 일치일 때만이다. 나머지 거절·5xx·처음 보는 code는 결과 불명이다.
- 묶는 순서는 받은 순서 그대로다. Meta 처리 속도에 따라 바뀌지 않는다.
- 한 장만 남으면 그 사진으로 단일 게시 컨테이너를 새로 만든다(캐러셀 사진 컨테이너는 혼자 게시할 수 없다).
- 게시글은 사진을 뺀 뒤 최종 포함 사진 위치로 글 함수를 불러 만든다(4단계). 빠진 사진의 가게 글은 남지 않는다.
"""

import os
import re
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import TypeVar

import httpx2

_T = TypeVar("_T")

# 공식 계정이 어느 로그인 방식으로 연결됐는지(토큰 종류)는 아직 확인 전이라 둘 다 허용한다.
#   graph.facebook.com : Instagram API with Facebook Login (페이지 토큰). 게시물 삭제 API는 이쪽만 있다.
#   graph.instagram.com: Instagram API with Instagram Login (인스타 사용자 토큰)
ALLOWED_HOSTS = ("graph.facebook.com", "graph.instagram.com")
DEFAULT_API_VERSION = "v27.0"

# Meta 권장: 컨테이너 상태는 1분에 한 번, 5분까지만 확인한다.
POLL_INTERVAL_SECONDS = 60.0
MAX_WAIT_SECONDS = 300.0

# 게시 1건 전체 마감 시간. 넘으면 게시 요청을 보내지 않고 멈춘다.
# 캐러셀 최악: 사진 대기 5분 + 묶음 대기 5분 + 요청 시간. 예약 작업 타임아웃과 맞출 값이다(인프라와 협의).
TOTAL_TIMEOUT_SECONDS = 900.0

CONNECT_TIMEOUT_SECONDS = 10.0
READ_TIMEOUT_SECONDS = 60.0

# 게시 준비(prepare) 시간 (#74 4절 '시간 예산', 초기 검증값). Backend timeout 1,020초·lease 1,200초보다 짧다.
PREPARE_FINISH_SECONDS = 960.0  # 받은 때부터 반드시 답하는 시간 (Backend의 deadline_at이 더 이르면 그쪽)
NEW_REQUEST_MARGIN_SECONDS = 60.0  # 끝 시각 이 시간 전부터는 새 Meta 요청을 보내지 않는다
URL_MIN_REMAINING_SECONDS = 1200.0  # 시작 때 사진 주소가 이만큼(20분) 남아 있어야 시작한다
CONTAINER_LIFETIME = timedelta(hours=24)  # Meta 컨테이너는 만든 뒤 24시간이 지나면 만료된다

# 게시(publish_prepared)·대조(reconcile)·한도 조회 한 번의 LLM 쪽 상한. Backend 호출 timeout 180초(#74 4절)보다
# 짧게 둔다. 끝나면 감시 타이머가 연결을 닫는다. 게시 요청 도중 닫히면 결과 불명이다.
PUBLISH_FINISH_SECONDS = 150.0

# 캐러셀 사진 수. Meta 문서끼리 최대 10장/20장으로 어긋나서 작은 쪽(10장)을 쓴다.
CAROUSEL_MIN = 2
CAROUSEL_MAX = 10

# 캐러셀 게시글 함수: 최종 포함 이미지 위치(받은 순서) → 게시글. 4단계 caption.carousel_caption_builder가 만든다.
# 캐러셀 게시글은 이 함수로만 받는다. 문자열은 남은 사진에 맞춰 다시 만들 수 없어 요청 전에 TypeError로 거부한다.
CaptionBuilder = Callable[[tuple[int, ...]], str]

# 사진 컨테이너 만들기에서 "이 사진 때문"이라고 Meta가 알려 주는 거절: HTTP 400 + 문서의 (code, subcode) 짝.
# 짝이 문서와 다르거나, 일시 장애 표시(is_transient=true)가 붙었거나, 여기 없는 거절(토큰·권한·한도·
# 계정 제한·일시 장애·처음 보는 코드)은 사진 탓으로 보지 않는다.
IMAGE_REJECTIONS = frozenset(
    {
        (36000, 2207004),  # 이미지가 너무 큼 (8MiB)
        (36001, 2207005),  # 지원하지 않는 이미지 형식
        (36003, 2207009),  # 가로:세로 비율이 4:5 ~ 1.91:1 밖
        (100, 2207023),  # 미디어 종류를 알 수 없음
    }
)

# 사진 컨테이너 만들기에서 Meta가 사진을 가져오지 못했다는 거절 (HTTP 400 + 짝). 주소 만료·전달 문제일 수 있어
# 사진 탓으로 단정하지 않는다. 그 사진을 빼지 않고 준비 전체를 멈춘다(IMAGE_FETCH_FAILED, #74 4·5절).
# 일시 장애 표시가 있어도 멈춘다(멈추는 쪽이 안전하다).
IMAGE_FETCH_FAILURES = frozenset(
    {
        (9004, 2207052),  # 주소에서 미디어를 받지 못함 (주소가 틀렸거나 공개되지 않음)
        (24, 2207006),  # 미디어를 찾지 못함 (권한·토큰 문제일 수도 있음)
        (-2, 2207003),  # 미디어 내려받기 시간 초과
    }
)

# 최종 컨테이너 만들기에서 게시글이 너무 길다는 거절 (2,200자·해시태그·@태그). CAPTION_INVALID로 돌려준다.
CAPTION_REJECTIONS = frozenset({(36004, 2207010)})

# 게시 요청(media_publish)에 대한 거절 중 '올라가지 않았다'가 Meta 문서로 확인되는 것만 (HTTP 400 + 짝,
# 일시 장애 표시 없음). 여기 없는 code는 모두 결과 불명으로 본다(#74 4절 '게시 거절은 좁게 본다').
PUBLISH_LIMIT_REJECTIONS = frozenset({(9, 2207042)})  # 하루 게시 한도 초과 → PUBLISH_LIMIT_REACHED
PUBLISH_REJECTIONS = frozenset(  # → PUBLISH_REJECTED
    {
        (4, 2207051),  # 스팸으로 판단돼 게시가 막힘
        (25, 2207050),  # 인스타 계정 제한
        (9007, 2207027),  # 컨테이너가 아직 게시할 수 있는 상태가 아님
        (-2, 2207020),  # 컨테이너 만료
    }
)

_ID = re.compile(r"[0-9]{1,32}")
_VERSION = re.compile(r"v[0-9]{1,3}\.[0-9]{1,3}")


class InstagramError(Exception):
    """이 모듈이 내는 모든 오류의 부모."""


class InstagramConfigError(InstagramError):
    """환경변수 설정이 없거나 잘못됨. 값은 메시지에 넣지 않고 변수 이름만 넣는다."""


class InstagramNetworkError(InstagramError):
    """게시 전 단계에서 Meta에 닿지 못함(시간 초과·연결 실패). 올라간 것은 없다."""

    def __init__(self, step: str) -> None:
        super().__init__(f"{step}: Meta API에 연결하지 못했습니다")
        self.step = step


class InstagramApiError(InstagramError):
    """Meta가 오류로 답함, 또는 답의 모양이 예상과 다름."""

    def __init__(
        self,
        step: str,
        http_status: int,
        *,
        code: int | None = None,
        subcode: int | None = None,
        is_transient: bool | None = None,
        fbtrace_id: str | None = None,
        meta_message: str | None = None,
    ) -> None:
        super().__init__(f"{step}: HTTP {http_status}, code={code}, subcode={subcode}")
        self.step = step
        self.http_status = http_status
        self.code = code
        self.subcode = subcode
        self.is_transient = is_transient
        self.fbtrace_id = fbtrace_id
        self.meta_message = meta_message


class ContainerNotReadyError(InstagramError):
    """컨테이너가 게시할 수 있는 상태(FINISHED)가 되지 않았거나, 게시 1건 전체 마감 시간이 지남.

    어느 경우든 게시 요청은 보내지 않았다(올라간 것 없음).
    """

    def __init__(self, container_id: str, status_code: str, *, timed_out: bool = False) -> None:
        reason = "기다리는 시간이 지남" if timed_out else "게시할 수 없는 상태"
        super().__init__(f"컨테이너 {container_id}: {status_code} ({reason})")
        self.container_id = container_id
        self.status_code = status_code
        self.timed_out = timed_out


class DeadlineExceededError(InstagramError):
    """게시 1건 전체 마감 시간이 지나 다음 요청을 보내지 않고 멈춤.

    게시 요청(media_publish)은 보내지 않았다(올라간 것 없음). container_id는 그때까지 만든 컨테이너가 있으면 담는다.
    """

    def __init__(self, step: str, container_id: str | None = None) -> None:
        super().__init__(f"{step}: 게시 1건 전체 마감 시간이 지나 요청을 보내지 않았습니다")
        self.step = step
        self.container_id = container_id


class PublishUncertainError(InstagramError):
    """게시 요청을 보냈지만 올라갔는지 알 수 없음. 다시 보내지 말고 컨테이너 ID로 대조한다.

    캐러셀이면 그 게시 요청에 어느 이미지가 들어갔는지도 담는다(PublishResult와 같은 뜻).
    Backend가 매장별 게시 상태를 '확인 필요'와 '제외'로 나눠 적을 때 쓴다.
    """

    def __init__(
        self,
        container_id: str,
        reason: str,
        *,
        included_indexes: tuple[int, ...] = (),
        excluded_images: tuple["CarouselImageFailure", ...] = (),
        single_image_fallback: bool = False,
    ) -> None:
        super().__init__(f"컨테이너 {container_id}: 게시 여부 확인 필요 ({reason})")
        self.container_id = container_id
        self.reason = reason
        self.included_indexes = included_indexes
        self.excluded_images = excluded_images
        self.single_image_fallback = single_image_fallback


class PreparationStoppedError(InstagramError):
    """특정 사진 때문에 준비 전체를 멈춤. 그 사진을 빼지 않는다(#74 4·5절). 게시 요청 전이라 올라간 것은 없다.

    code
      IMAGE_FETCH_FAILED      Meta가 사진을 가져오지 못함 (IMAGE_FETCH_FAILURES). http_status·meta_code·meta_subcode를 담는다
      IMAGE_CONTAINER_FAILED  사진 컨테이너가 원인 code 없이 ERROR가 됨
      CONTAINER_NOT_READY     다른 사진은 준비됐는데 이 사진들만 max_wait가 지나도록 처리 중
    indexes: 문제 사진의 위치 (받은 순서, 0부터). 원인은 Backend가 판단한다.
    """

    def __init__(
        self,
        code: str,
        indexes: tuple[int, ...],
        *,
        http_status: int | None = None,
        meta_code: int | None = None,
        meta_subcode: int | None = None,
    ) -> None:
        super().__init__(f"{code}: 사진 {', '.join(map(str, indexes))} 때문에 준비를 멈췄습니다")
        self.code = code
        self.indexes = indexes
        self.http_status = http_status
        self.meta_code = meta_code
        self.meta_subcode = meta_subcode


class PreparationRefusedError(InstagramError):
    """준비를 시작하지 않거나, 사진 주소를 Meta에 넘기기 전에 멈춤. 사진 탓이 아니다. 올라간 것은 없다.

    code
      DEADLINE_TOO_CLOSE  받았을 때 새 요청 마감(끝 시각 60초 전)이 이미 지남. Meta를 부르지 않았다
      IMAGE_URL_EXPIRING  시작 때 사진 주소가 20분 미만 남음(컨테이너를 만들기 전), 또는 준비 도중 주소가 만료됨
    """

    def __init__(self, code: str) -> None:
        super().__init__(f"{code}: 준비를 진행하지 않았습니다")
        self.code = code


class PublishNotSentError(InstagramError):
    """게시 요청(media_publish)을 보내기 전에 멈춤. 이번 호출은 게시 요청을 보내지 않았다(media_publish_sent=false).

    '이번 호출'에만 해당한다. 같은 계획을 전에 보냈는지는 Backend 기록으로 판단한다(#74 4절).
    code
      ACCOUNT_MISMATCH     Backend가 준 account_id가 이 서버의 게시 계정과 다름
      CONTAINER_EXPIRED    보내기 전 확인에서 컨테이너가 EXPIRED·ERROR
      CONTAINER_NOT_READY  보내기 전 확인에서 컨테이너가 아직 FINISHED가 아님(IN_PROGRESS·처음 보는 상태)
      PUBLISH_IN_PROGRESS  이 프로세스에서 같은 컨테이너의 게시가 이미 진행 중 (보조 잠금)
      META_REJECTED        보내기 전 확인에서 토큰·권한 등 Meta 거절
      META_UNAVAILABLE     보내기 전 확인에서 Meta 일시 장애·연결 실패·시간 초과
    """

    def __init__(
        self,
        code: str,
        *,
        status_code: str | None = None,
        http_status: int | None = None,
        meta_code: int | None = None,
        meta_subcode: int | None = None,
    ) -> None:
        super().__init__(f"{code}: 게시 요청을 보내지 않았습니다")
        self.code = code
        self.status_code = status_code
        self.http_status = http_status
        self.meta_code = meta_code
        self.meta_subcode = meta_subcode


class PublishRejectedError(InstagramError):
    """게시 요청을 보냈고, Meta가 '올라가지 않음'이 확인되는 code로 거절함(media_publish_sent=true).

    code: PUBLISH_LIMIT_REACHED(하루 게시 한도) 또는 PUBLISH_REJECTED. 자동으로 다시 게시하지 않는다.
    """

    def __init__(self, code: str, container_id: str, *, http_status: int, meta_code: int, meta_subcode: int) -> None:
        super().__init__(f"{code}: 컨테이너 {container_id} 게시가 거절됐습니다")
        self.code = code
        self.container_id = container_id
        self.http_status = http_status
        self.meta_code = meta_code
        self.meta_subcode = meta_subcode


class CarouselPreparationError(InstagramError):
    """캐러셀에 쓸 이미지를 준비하지 못해 게시하지 않음."""

    def __init__(self, failures: Sequence["CarouselImageFailure"]) -> None:
        super().__init__("캐러셀 이미지가 남지 않아 게시하지 않았습니다")
        self.failures = tuple(failures)


class InstagramCloseError(InstagramError):
    """직접 만든 HTTP 연결을 닫지 못함. 게시 실패가 아니다.

    게시를 마친 뒤 연결 정리만 실패한 경우다. 이 오류로 게시를 다시 보내면 중복 게시가 된다.
    다른 오류(예: PublishUncertainError)가 이미 났으면 이 오류로 덮지 않고 원래 오류를 그대로 낸다.
    """

    def __init__(self) -> None:
        super().__init__("HTTP 연결을 닫지 못했습니다 (게시 결과와는 별개이므로 다시 게시하지 않습니다)")


@dataclass(frozen=True)
class InstagramConfig:
    user_id: str
    host: str
    access_token: str = field(repr=False)
    api_version: str = DEFAULT_API_VERSION

    def __post_init__(self) -> None:
        if not _ID.fullmatch(self.user_id):
            raise InstagramConfigError("IG_USER_ID는 숫자로 된 계정 ID여야 합니다")
        if self.host not in ALLOWED_HOSTS:
            raise InstagramConfigError(f"IG_API_HOST는 {', '.join(ALLOWED_HOSTS)} 중 하나여야 합니다")
        if not self.access_token.strip():
            raise InstagramConfigError("IG_ACCESS_TOKEN이 비어 있습니다")
        if not _VERSION.fullmatch(self.api_version):
            raise InstagramConfigError("IG_API_VERSION은 v27.0 같은 모양이어야 합니다")

    @property
    def base_url(self) -> str:
        return f"https://{self.host}/{self.api_version}"

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "InstagramConfig":
        """llm/.env에서 읽는다: IG_USER_ID, IG_API_HOST, IG_ACCESS_TOKEN, (선택) IG_API_VERSION."""
        env = os.environ if env is None else env
        missing = [n for n in ("IG_USER_ID", "IG_API_HOST", "IG_ACCESS_TOKEN") if not env.get(n)]
        if missing:
            raise InstagramConfigError(f"환경변수가 없습니다: {', '.join(missing)}")
        return cls(
            user_id=env["IG_USER_ID"].strip(),
            host=env["IG_API_HOST"].strip(),
            access_token=env["IG_ACCESS_TOKEN"].strip(),
            api_version=(env.get("IG_API_VERSION") or DEFAULT_API_VERSION).strip(),
        )


@dataclass(frozen=True)
class PublishResult:
    media_id: str  # 인스타에 올라간 게시물 ID (Backend가 이력에 남길 외부 식별자)
    container_id: str  # 게시에 쓴 컨테이너 ID (대조용)
    # 아래는 캐러셀일 때만 채운다. 위치는 post_carousel에 넘긴 image_urls의 순서(0부터)다.
    included_indexes: tuple[int, ...] = ()  # 게시물에 들어간 이미지 (받은 순서)
    excluded_images: tuple["CarouselImageFailure", ...] = ()  # 뺀 이미지와 이유 (위치 순서)
    single_image_fallback: bool = False  # 한 장만 남아 단일 게시로 바꿈


@dataclass(frozen=True)
class PreparedPost:
    """게시 준비 결과 (#74 4절 '준비 응답'). 최종 컨테이너가 FINISHED이고, 게시 요청은 아직 보내지 않았다.

    위치(index)는 prepare에 넘긴 image_urls의 순서(0부터)다. 시각은 모두 UTC다.
    """

    container_id: str  # 게시할 최종 컨테이너 (Backend가 sending에 기록하고 게시 때 그대로 넘긴다)
    included_indexes: tuple[int, ...]  # 게시물에 들어갈 사진 (받은 순서)
    excluded_images: tuple["CarouselImageFailure", ...]  # 뺀 사진과 이유 (사진 내용 code만)
    single_image_fallback: bool  # 2장 이상이었는데 한 장만 남아 단일 게시로 바꿈
    caption: str  # 실제로 올릴 최종 게시글 전체
    prepared_at: datetime  # 최종 컨테이너를 만든 시각
    expires_at: datetime  # prepared_at + 24시간 (Meta 만료). 승인 기한은 Backend가 따로 비교한다
    execution_finished_at: datetime  # 이 호출이 보낸 Meta 요청이 모두 끝난 뒤의 LLM 서버 시각


@dataclass(frozen=True)
class PublishOutcome:
    """준비된 컨테이너 게시 결과 (#74 4절 '게시 응답'). 거절·미전송은 오류(PublishRejectedError·PublishNotSentError)다.

    result
      published          올라감. media_id 있음
      already_published  보내기 전에 보니 이미 PUBLISHED. 다시 보내지 않았고 게시물 ID는 모른다
      uncertain          게시 요청을 보냈지만 결과를 모른다. 같은 컨테이너로 대조만 한다
    """

    result: str
    container_id: str
    media_id: str | None = None
    reason: str | None = None  # uncertain일 때 사람이 읽을 이유 (Meta 원문·토큰 없음)

    @property
    def media_publish_sent(self) -> bool:
        """이번 호출이 게시 요청을 보냈는지. already_published만 보내지 않았다."""
        return self.result != "already_published"


@dataclass(frozen=True)
class _BuiltContainer:
    """_build_final_container 결과 (내부용)."""

    container_id: str
    included_indexes: tuple[int, ...]
    excluded_images: tuple["CarouselImageFailure", ...]
    single_image_fallback: bool
    caption: str
    created_at: datetime
    image_container: bool = False  # 최종 컨테이너가 사진 1장 컨테이너인지 (ERROR면 그 사진 문제로 멈춘다)


@dataclass(frozen=True)
class PublishingLimit:
    """지금 계정의 게시 한도. Meta가 직전 window_seconds(보통 24시간) 동안 센 값이다."""

    used: int  # 이미 쓴 게시 수 (캐러셀도 1건)
    total: int  # 한도 (문서상 50 또는 100이라 어긋나서, 실제 값은 이것으로 확인한다)
    window_seconds: int  # 세는 기간 (86400 = 24시간, 고정 시각이 아니라 계속 움직이는 기간)

    @property
    def remaining(self) -> int:
        return max(self.total - self.used, 0)


@dataclass(frozen=True)
class CarouselImageFailure:
    """캐러셀에서 뺀 이미지 하나.

    reason
      image_rejected  사진 컨테이너 만들기를 Meta가 사진 내용 문제로 거절 (http_status·meta_code·meta_subcode)
    사진을 빼는 경우는 이것 하나다. 사진을 가져오지 못함·ERROR 상태·이 사진만 늦음은 빼지 않고
    준비 전체를 멈춘다(PreparationStoppedError, #74 4·5절).
    """

    index: int
    reason: str
    http_status: int | None = None
    meta_code: int | None = None
    meta_subcode: int | None = None


@dataclass(frozen=True)
class PublishReconciliation:
    """게시 결과 불명을 컨테이너 상태로 대조한 결과.

    published
      True  상태가 PUBLISHED: 게시물이 올라갔다.
      None  그 밖의 상태(FINISHED·IN_PROGRESS·ERROR·EXPIRED 등): 올라가지 않았다고 단정하지 않는다.
            다시 게시할지는 Backend가 정한다(이 클라이언트는 자동으로 다시 게시하지 않는다).
    게시물 ID(media_id)는 이 대조로 알 수 없다. Meta 컨테이너 조회 결과(id·status_code·status 등)에는
    게시물 ID가 없다. published=True여도 Backend는 '게시됨·외부 ID 미확인'으로 적고, 외부 ID는 따로 확인한다.
    """

    container_id: str
    status_code: str

    @property
    def published(self) -> bool | None:
        return True if self.status_code == "PUBLISHED" else None


class InstagramClient:
    """http_client·sleep·clock은 확인용으로 가짜 네트워크·가짜 대기·가짜 시계를 끼울 때만 넘긴다.

    http_client를 넘기지 않으면 이 클래스가 연결을 직접 만들고, close() 또는 with 문으로 닫는다.
        with InstagramClient(config) as client:
            client.post_image(url, caption)
    """

    def __init__(
        self,
        config: InstagramConfig,
        *,
        http_client: httpx2.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        poll_interval: float = POLL_INTERVAL_SECONDS,
        max_wait: float = MAX_WAIT_SECONDS,
        total_timeout: float = TOTAL_TIMEOUT_SECONDS,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        timer: Callable[[float, Callable[[], None]], threading.Timer] = threading.Timer,
    ) -> None:
        self._config = config
        self._owns_http = http_client is None  # 직접 만든 연결만 close()에서 닫는다
        self._http = http_client or httpx2.Client(
            timeout=httpx2.Timeout(READ_TIMEOUT_SECONDS, connect=CONNECT_TIMEOUT_SECONDS)
        )
        self._sleep = sleep
        self._clock = clock
        self._poll_interval = poll_interval
        self._max_wait = max_wait
        self._total_timeout = total_timeout
        self._now = now  # 실제 시각 (deadline_at·주소 만료와 비교, 결과 시각). clock은 경과 시간용이다
        self.prepare_meta_attempted: bool | None = False
        self.prepare_meta_request_id = None
        self.prepare_container_id = None
        self._tracking_prepare = False
        self._timer = timer  # prepare의 끝 시각 감시 타이머 (확인용으로 가짜 타이머를 끼울 수 있다)
        self._aborted = False  # 감시 타이머가 연결을 닫았으면 True. 그 뒤로는 요청을 보내지 않는다

    @property
    def account_id(self) -> str:
        """이 서버가 게시하는 계정 ID (IG_USER_ID). 준비 응답의 account_id로 돌려준다."""
        return self._config.user_id

    # ---- 연결 정리 ----

    def close(self) -> None:
        """직접 만든 HTTP 연결을 닫는다. 밖에서 넘긴 연결은 넘긴 쪽이 닫으므로 건드리지 않는다.

        닫다가 실패하면 InstagramCloseError. 원래 예외 원문은 넣지 않는다(이 모듈 오류 규칙과 같음).
        """
        if self._owns_http:
            try:
                self._http.close()
            except Exception:
                raise InstagramCloseError() from None

    def __enter__(self) -> "InstagramClient":
        return self

    def __exit__(self, exc_type: object, exc: BaseException | None, tb: object) -> None:
        if exc is None:
            self.close()  # 원래 오류가 없을 때만 정리 실패를 알린다
            return
        # 블록 안에서 이미 오류가 났다. 정리 실패가 그 오류(예: 게시 확인 필요 + container_id)를 덮지 않게 한다.
        try:
            self.close()
        except InstagramCloseError:
            pass

    # ---- 게시 (밖에서 부르는 곳) ----

    def post_image(self, image_url: str, caption: str) -> PublishResult:
        """사진 1장 게시."""
        deadline = self._clock() + self._total_timeout
        container_id = self.create_image_container(image_url, caption=caption, deadline=deadline)
        self.wait_until_ready(container_id, deadline=deadline)
        return self.publish(container_id, deadline=deadline)

    def post_carousel(self, image_urls: Sequence[str], caption: CaptionBuilder) -> PublishResult:
        """사진 2~10장을 묶어 게시한다. 사진 탓으로 준비되지 않은 사진은 빼고 결과에 적는다(모듈 설명의 5단계 기준).

        caption은 글 함수만 받는다(caption.carousel_caption_builder). 사진을 뺀 뒤 최종 포함 사진 위치로 불러 글을 만든다.
        문자열은 요청을 보내기 전에 TypeError로 거부한다. 1단계(#67)의 문자열 방식에서 바뀌었고, app/에는 아직 부르는 곳이 없다.
        """
        return self.post_carousel_with_partial_failures(image_urls, caption)

    def post_carousel_with_partial_failures(
        self, image_urls: Sequence[str], caption: CaptionBuilder
    ) -> PublishResult:
        """사진 탓으로 실패한 이미지를 빼고 다시 묶고, 1장만 남으면 단일 게시로 바꾼다.

        - caption: '최종 포함 이미지 위치 → 게시글' 함수(4단계 caption.carousel_caption_builder)만 받는다.
          사진을 뺀 뒤에 불러서, 빠진 사진의 가게가 글에 남지 않는다. 함수가 오류를 내면 묶음·게시 요청을
          보내지 않는다(올라간 것 없음). 문자열은 남은 사진에 맞춰 다시 만들 수 없으므로 요청을 보내기 전에
          TypeError로 거부한다.
        - 사진 탓이 아닌 실패는 남은 요청을 보내지 않고 원래 오류를 그대로 낸다(올라간 것 없음).
        - 모든 사진이 사진 탓으로 빠지면 CarouselPreparationError (failures에 위치별 이유).
        - 게시 요청이 불명확하면 PublishUncertainError에 포함·제외 이미지를 담아 낸다. 다시 게시하지 않는다.
        """
        if not CAROUSEL_MIN <= len(image_urls) <= CAROUSEL_MAX:
            raise ValueError(f"캐러셀 사진은 {CAROUSEL_MIN}~{CAROUSEL_MAX}장이어야 합니다 (받은 수: {len(image_urls)})")
        if not callable(caption):
            raise TypeError("캐러셀 게시글은 글 함수로 넘겨야 합니다 (caption.carousel_caption_builder)")
        deadline = self._clock() + self._total_timeout
        built = self._build_final_container(image_urls, caption, deadline=deadline)
        self.wait_until_ready(built.container_id, deadline=deadline)
        included, excluded, single = built.included_indexes, built.excluded_images, built.single_image_fallback
        try:
            result = self.publish(built.container_id, deadline=deadline)
        except PublishUncertainError as error:
            # 이 게시 요청에 어느 이미지가 들어갔는지 Backend가 매장별로 적을 수 있게 함께 넘긴다
            raise PublishUncertainError(
                error.container_id,
                error.reason,
                included_indexes=included,
                excluded_images=excluded,
                single_image_fallback=single,
            ) from None
        return PublishResult(result.media_id, result.container_id, included, excluded, single)

    def prepare(
        self,
        image_urls: Sequence[str],
        caption: CaptionBuilder,
        *,
        deadline_at: datetime,
        url_expires_at: datetime,
    ) -> "PreparedPost":
        """게시 준비 (#74 2·4절). 최종 컨테이너를 FINISHED까지 만들고 멈춘다. 게시 요청(media_publish)은 보내지 않는다.

        - image_urls: 1장이면 가게 1곳 게시, 2~10장이면 지역 캐러셀. caption은 '최종 포함 위치 → 글' 함수다
          (1장이면 (0,)으로 부른다). 사진을 빼는 기준은 모듈 설명과 같다.
        - deadline_at: Backend가 정한 '반드시 답할 시각'(UTC 포함 시각). 받은 때 + 960초보다 늦으면 960초를 쓴다.
          · 받았을 때 새 요청 마감(끝 시각 60초 전)이 이미 지났으면 Meta를 부르지 않고 DEADLINE_TOO_CLOSE.
          · 새 Meta 요청은 끝 시각 60초 전까지만 보낸다. 그 뒤면 DeadlineExceededError(보내지 않음).
          · 끝 시각이 되면 감시 타이머가 이 클라이언트의 HTTP 연결을 닫아, 진행 중 요청도 그 자리에서 끝낸다
            (DeadlineExceededError). 연결이 닫히므로 이 클라이언트는 준비 한 번에만 쓴다.
        - url_expires_at: 사진 주소 중 가장 먼저 끝나는 시각. 시작 때 20분 미만 남았거나, 사진을 Meta에 넘기기
          직전에 이미 지났으면 IMAGE_URL_EXPIRING(PreparationRefusedError).
        - 성공·실패 모두 execution_finished_at을 남긴다: 이 호출이 보낸 Meta 요청이 모두 끝나거나 끊긴 뒤의 시각.
          실패면 예외의 execution_finished_at 속성에 둔다. 이미 만든 Meta 컨테이너는 지울 수 없고 24시간 뒤 만료된다.
        """
        self.prepare_meta_attempted = False
        self.prepare_meta_request_id = None
        self.prepare_container_id = None
        self._tracking_prepare = True
        try:
            return self._prepare(image_urls, caption, deadline_at=deadline_at, url_expires_at=url_expires_at)
        except Exception as error:
            error.execution_finished_at = self._now()  # type: ignore[attr-defined]
            raise
        finally:
            self._tracking_prepare = False

    def _prepare(
        self, image_urls: Sequence[str], caption: CaptionBuilder, *, deadline_at: datetime, url_expires_at: datetime
    ) -> "PreparedPost":
        if not 1 <= len(image_urls) <= CAROUSEL_MAX:
            raise ValueError(f"사진은 1~{CAROUSEL_MAX}장이어야 합니다 (받은 수: {len(image_urls)})")
        if not callable(caption):
            raise TypeError("게시글은 글 함수로 넘겨야 합니다 (caption.carousel_caption_builder 등)")
        for name, value in (("deadline_at", deadline_at), ("url_expires_at", url_expires_at)):
            if not isinstance(value, datetime) or value.utcoffset() is None:
                raise ValueError(f"{name}은 시간대가 있는 시각이어야 합니다")
        received_wall, received = self._now(), self._clock()
        # 반드시 끝낼 시각: Backend가 준 시각과 받은 때 + 960초 중 이른 쪽 (#74 4절 '마감 시각')
        finish_in = min((deadline_at - received_wall).total_seconds(), PREPARE_FINISH_SECONDS)
        if finish_in - NEW_REQUEST_MARGIN_SECONDS <= 0:
            raise PreparationRefusedError("DEADLINE_TOO_CLOSE")
        if (url_expires_at - received_wall).total_seconds() < URL_MIN_REMAINING_SECONDS:
            raise PreparationRefusedError("IMAGE_URL_EXPIRING")
        request_deadline = received + finish_in - NEW_REQUEST_MARGIN_SECONDS  # 새 Meta 요청 마감 (clock 기준)

        def check_url() -> None:  # Meta가 사진 주소를 가져가는 요청 직전마다 본다
            if self._now() >= url_expires_at:
                raise PreparationRefusedError("IMAGE_URL_EXPIRING")

        def build() -> _BuiltContainer:
            built = self._build_final_container(image_urls, caption, deadline=request_deadline, check_url=check_url)
            self.prepare_container_id = built.container_id
            self._wait_final(built, deadline=request_deadline)
            return built

        built = self._with_watchdog(finish_in - (self._clock() - received), build)
        # 마지막 응답과 감시 타이머가 겹치면 응답은 받았어도 끝 시각을 넘겼을 수 있다. 끝 시각을 넘긴 준비는 성공으로
        # 답하지 않는다(#75 Backend 리뷰). 준비는 게시하지 않으므로 올라간 것은 없고, 컨테이너는 24시간 뒤 만료된다.
        # 게시·대조·한도에는 넣지 않는다: 이미 받은 게시물 ID를 실패로 바꾸면 안 된다.
        # 끝난 시각은 한 번만 읽어 마감 비교와 응답에 같이 쓴다. 두 번 읽으면 비교는 마감 안, 응답은 마감 뒤일 수 있다(#75 Infra 리뷰).
        finished_at = self._now()
        if self._aborted or finished_at > received_wall + timedelta(seconds=finish_in):
            raise DeadlineExceededError("준비 마감", built.container_id)
        return PreparedPost(
            container_id=built.container_id,
            included_indexes=built.included_indexes,
            excluded_images=built.excluded_images,
            single_image_fallback=built.single_image_fallback,
            caption=built.caption,
            prepared_at=built.created_at,
            expires_at=built.created_at + CONTAINER_LIFETIME,
            execution_finished_at=finished_at,
        )

    def _with_watchdog(self, seconds: float, work: Callable[[], "_T"]) -> "_T":
        """seconds 뒤에 HTTP 연결을 닫는 감시 타이머를 켜고 work를 한다. 끝나면 타이머를 멈추고,
        연결 닫기가 진행 중이면 끝날 때까지 기다린다(그 뒤에 끝난 시각을 적을 수 있다)."""
        watchdog = self._timer(seconds, self._abort)
        watchdog.start()
        try:
            return work()
        finally:
            watchdog.cancel()
            watchdog.join()

    def _abort(self) -> None:
        """끝 시각에 감시 타이머가 부른다. HTTP 연결을 닫아 진행 중 요청을 끝내고, 새 요청도 막는다."""
        self._aborted = True
        try:
            self._http.close()
        except Exception:
            pass  # 닫기 실패는 진행 중 요청의 오류로 드러나거나, 다음 요청 전 _aborted 확인으로 막힌다

    def _wait_final(self, built: "_BuiltContainer", *, deadline: float) -> None:
        """최종 컨테이너가 FINISHED가 될 때까지 기다린다. 사진 1장 게시의 ERROR는 그 사진 문제로 멈춘다."""
        try:
            self.wait_until_ready(built.container_id, deadline=deadline)
        except ContainerNotReadyError as error:
            if built.image_container and error.status_code == "ERROR" and not error.timed_out:
                raise PreparationStoppedError("IMAGE_CONTAINER_FAILED", built.included_indexes) from None
            raise

    def _build_final_container(
        self,
        image_urls: Sequence[str],
        caption: CaptionBuilder,
        *,
        deadline: float,
        check_url: Callable[[], None] = lambda: None,
    ) -> "_BuiltContainer":
        """사진 컨테이너 → 사진 빼기 → 글 → 최종 컨테이너까지 만든다. FINISHED 확인과 게시는 부르는 쪽이 한다.

        사진이 1장이면 그 사진으로 단일 컨테이너를 바로 만든다(준비 전용, post_carousel은 2장 이상만 넘긴다).
        """
        if len(image_urls) == 1:
            text = caption((0,))
            check_url()
            try:
                container_id = self.create_image_container(image_urls[0], caption=text, deadline=deadline)
            except InstagramApiError as error:
                failure = self._image_failure(0, error)
                raise CarouselPreparationError((failure,)) from None
            return _BuiltContainer(container_id, (0,), (), False, text, self._now(), image_container=True)

        failures: list[CarouselImageFailure] = []
        pending: dict[str, tuple[int, str]] = {}
        for index, url in enumerate(image_urls):
            check_url()
            try:
                child = self.create_image_container(url, carousel_item=True, deadline=deadline)
            except InstagramApiError as error:
                failures.append(self._image_failure(index, error))
                continue
            pending[child] = (index, url)

        prepared: list[tuple[int, str, str]] = []
        started = self._clock()
        while pending:
            still: dict[str, tuple[int, str]] = {}
            for child, (index, url) in pending.items():
                status = self.get_status(child, deadline=deadline)  # 조회 실패는 사진 탓이 아니므로 그대로 낸다
                if status == "FINISHED":
                    prepared.append((index, url, child))
                elif status == "IN_PROGRESS":
                    still[child] = (index, url)
                elif status == "ERROR":  # 원인 code 없이 처리 실패: 사진 탓인지 알 수 없어 준비 전체를 멈춘다
                    raise PreparationStoppedError("IMAGE_CONTAINER_FAILED", (index,))
                else:  # EXPIRED·PUBLISHED·처음 보는 값: 방금 만든 사진 컨테이너에서 나올 상태가 아니다
                    raise ContainerNotReadyError(child, status)
            if not still:
                break
            wake = self._clock() + self._poll_interval
            waited_too_long = wake - started > self._max_wait
            if wake > deadline or (waited_too_long and not prepared):
                # 전체 마감이거나 준비된 사진이 하나도 없으면 사진 탓이 아니라 게시 1건의 시간 초과다
                raise ContainerNotReadyError(next(iter(still)), "IN_PROGRESS", timed_out=True)
            if waited_too_long:  # 다른 사진은 준비됐는데 이 사진들만 남음: 원인을 알 수 없어 빼지 않고 멈춘다
                raise PreparationStoppedError("CONTAINER_NOT_READY", tuple(sorted(i for i, _ in still.values())))
            pending = still
            self._sleep(self._poll_interval)

        excluded = tuple(sorted(failures, key=lambda failure: failure.index))
        if not prepared:
            raise CarouselPreparationError(excluded)
        prepared.sort(key=lambda item: item[0])  # 처리가 끝난 순서가 아니라 받은 순서대로 묶는다
        included = tuple(index for index, _, _ in prepared)
        single = len(prepared) == 1
        text = caption(included)  # 최종 포함 사진에 맞춘 게시글
        if single:
            # 캐러셀 사진 컨테이너는 혼자 게시할 수 없고 게시글도 붙일 수 없어, 그 사진으로 새로 만든다
            # (Meta가 주소에서 사진을 다시 가져간다)
            index, url, _ = prepared[0]
            check_url()
            try:
                container_id = self.create_image_container(url, caption=text, deadline=deadline)
            except InstagramApiError as error:
                if _is_fetch_failure(error):
                    raise self._fetch_stop(index, error) from None
                raise
        else:
            children = [child for _, _, child in prepared]
            container_id = self.create_carousel_container(children, text, deadline=deadline)
        return _BuiltContainer(container_id, included, excluded, single, text, self._now(), image_container=single)

    def _image_failure(self, index: int, error: InstagramApiError) -> CarouselImageFailure:
        """사진 컨테이너 만들기 거절을 나눈다: 사진 내용 문제면 뺄 항목을, 아니면 오류를 낸다."""
        if _is_fetch_failure(error):
            # 사진을 가져오지 못함: 주소·전달 문제일 수 있어 빼지 않고 준비 전체를 멈춘다
            raise self._fetch_stop(index, error) from None
        if not _is_image_rejection(error):
            raise error  # 토큰·권한·한도·일시 장애 등: 남은 사진도 같은 이유로 실패하므로 여기서 멈춘다
        return CarouselImageFailure(
            index, "image_rejected", http_status=error.http_status, meta_code=error.code, meta_subcode=error.subcode
        )

    @staticmethod
    def _fetch_stop(index: int, error: InstagramApiError) -> PreparationStoppedError:
        return PreparationStoppedError(
            "IMAGE_FETCH_FAILED", (index,), http_status=error.http_status, meta_code=error.code, meta_subcode=error.subcode
        )

    def publish_prepared(self, container_id: str, *, account_id: str) -> PublishOutcome:
        """준비해 둔 컨테이너를 게시한다 (#74 2·4절 '게시'). 게시 요청은 많아야 한 번 보낸다.

        Backend가 sending을 커밋한 뒤 한 번만 부른다. 글·순서·사진은 다시 만들지 않는다.
        보내기 전에 확인한다: account_id가 이 서버의 게시 계정과 같은지, 같은 프로세스에서 같은 컨테이너 게시가
        진행 중이 아닌지(보조 잠금), 컨테이너가 FINISHED인지. 하나라도 아니면 보내지 않는다(PublishNotSentError).
        - 컨테이너가 이미 PUBLISHED: 보내지 않고 already_published
        - 보냄 → 게시물 ID 받음: published
        - 보냄 → 확인된 거절 code(publish_rejection_code): PublishRejectedError
        - 보냄 → 그 밖(응답 없음·5xx·처음 보는 code·끝 시각에 끊김 등): uncertain
        이 장치들로도 정확히 한 번 게시를 보장하지는 않는다. 중복을 막는 기준은 Backend 기록이다.
        """
        _check_id(container_id)
        if account_id != self._config.user_id:
            raise PublishNotSentError("ACCOUNT_MISMATCH")
        lock = _container_lock(container_id)
        if not lock.acquire(blocking=False):
            raise PublishNotSentError("PUBLISH_IN_PROGRESS")
        try:
            return self._with_watchdog(PUBLISH_FINISH_SECONDS, lambda: self._publish_once(container_id))
        finally:
            lock.release()

    def _publish_once(self, container_id: str) -> PublishOutcome:
        deadline = self._clock() + PUBLISH_FINISH_SECONDS
        try:
            status = self.get_status(container_id, deadline=deadline)
        except (InstagramNetworkError, DeadlineExceededError):
            raise PublishNotSentError("META_UNAVAILABLE") from None
        except InstagramApiError as error:
            raise PublishNotSentError(
                "META_UNAVAILABLE" if is_meta_unavailable(error) else "META_REJECTED",
                http_status=error.http_status,
                meta_code=error.code,
                meta_subcode=error.subcode,
            ) from None
        if status == "PUBLISHED":
            return PublishOutcome("already_published", container_id)
        if status in ("EXPIRED", "ERROR"):
            raise PublishNotSentError("CONTAINER_EXPIRED", status_code=status)
        if status != "FINISHED":
            raise PublishNotSentError("CONTAINER_NOT_READY", status_code=status)
        try:
            result = self.publish(container_id, deadline=deadline)
        except PublishUncertainError as error:
            return PublishOutcome("uncertain", container_id, reason=error.reason)
        except DeadlineExceededError:
            # 상태 확인 뒤 남은 시간이 없어 게시 요청을 보내지 않았다
            raise PublishNotSentError("META_UNAVAILABLE") from None
        except InstagramApiError as error:
            code = publish_rejection_code(error)
            if code is None:  # 확인되지 않은 거절은 올라갔을 수도 있다고 본다
                return PublishOutcome("uncertain", container_id, reason=f"HTTP {error.http_status}, 확인되지 않은 code")
            raise PublishRejectedError(
                code,
                container_id,
                http_status=error.http_status,
                meta_code=error.code,  # type: ignore[arg-type]
                meta_subcode=error.subcode,  # type: ignore[arg-type]
            ) from None
        return PublishOutcome("published", container_id, media_id=result.media_id)

    def reconcile(self, container_id: str, *, account_id: str) -> PublishReconciliation:
        """결과 불명인 컨테이너 상태를 한 번 조회한다 (#74 3절). 읽기만 하므로 여러 번 불러도 안전하다.

        account_id가 이 서버의 게시 계정과 다르면 조회하지 않는다(PublishNotSentError ACCOUNT_MISMATCH).
        """
        _check_id(container_id)
        if account_id != self._config.user_id:
            raise PublishNotSentError("ACCOUNT_MISMATCH")
        return self._with_watchdog(
            PUBLISH_FINISH_SECONDS,
            lambda: PublishReconciliation(
                container_id=container_id,
                status_code=self.get_status(container_id, deadline=self._clock() + PUBLISH_FINISH_SECONDS),
            ),
        )

    def reconcile_publish(self, container_id: str) -> PublishReconciliation:
        """게시 결과 불명인 컨테이너의 상태를 한 번 조회한다. 게시 요청은 다시 보내지 않는다.

        상태 조회로는 게시물 ID(media_id)를 알 수 없다(PublishReconciliation 설명).
        """
        return PublishReconciliation(container_id=container_id, status_code=self.get_status(container_id))

    # ---- 단계별 호출 (deadline: 게시 1건 전체 마감 시각, clock 기준. None이면 마감 없음) ----

    def create_image_container(
        self,
        image_url: str,
        *,
        caption: str | None = None,
        carousel_item: bool = False,
        deadline: float | None = None,
    ) -> str:
        data = {"image_url": image_url}
        if carousel_item:
            data["is_carousel_item"] = "true"  # 캐러셀 사진에는 게시글을 붙일 수 없다
        elif caption:
            data["caption"] = caption
        body = self._request(
            "컨테이너 만들기", "POST", f"/{self._config.user_id}/media", deadline=deadline, data=data
        )
        value = self._take_id("컨테이너 만들기", body)
        if self._tracking_prepare and not carousel_item:
            self.prepare_container_id = value
        return value

    def create_carousel_container(
        self, children: Sequence[str], caption: str, *, deadline: float | None = None
    ) -> str:
        for child in children:
            _check_id(child)
        data = {"media_type": "CAROUSEL", "children": ",".join(children)}
        if caption:
            data["caption"] = caption
        body = self._request(
            "캐러셀 묶기", "POST", f"/{self._config.user_id}/media", deadline=deadline, data=data
        )
        value = self._take_id("캐러셀 묶기", body)
        if self._tracking_prepare:
            self.prepare_container_id = value
        return value

    def get_status(self, container_id: str, *, deadline: float | None = None) -> str:
        _check_id(container_id)
        body = self._request(
            "상태 확인", "GET", f"/{container_id}",
            deadline=deadline, container_id=container_id, params={"fields": "status_code"},
        )
        status = body.get("status_code")
        if not isinstance(status, str):
            raise InstagramApiError("상태 확인", 200, meta_message="status_code 없음")
        return status

    def wait_until_ready(self, *container_ids: str, deadline: float | None = None) -> None:
        """모든 컨테이너가 FINISHED가 되면 돌아간다.

        처음엔 바로 확인하고, 아직 처리 중인 것만 poll_interval마다 다시 확인한다.
        max_wait 또는 deadline(전체 마감 시각)을 넘기게 되면 기다리지 않고 멈춘다.
        확인 요청마다 deadline을 다시 보므로, 확인 중에 마감이 지나면 DeadlineExceededError다.
        """
        started = self._clock()
        pending = list(container_ids)
        while True:
            still = []
            for container_id in pending:
                status = self.get_status(container_id, deadline=deadline)
                if status == "FINISHED":
                    continue
                if status != "IN_PROGRESS":  # ERROR, EXPIRED, PUBLISHED(이미 게시됨) 등
                    raise ContainerNotReadyError(container_id, status)
                still.append(container_id)
            if not still:
                return
            wake = self._clock() + self._poll_interval
            if wake - started > self._max_wait or (deadline is not None and wake > deadline):
                raise ContainerNotReadyError(still[0], "IN_PROGRESS", timed_out=True)
            pending = still
            self._sleep(self._poll_interval)

    def publish(self, container_id: str, *, deadline: float | None = None) -> PublishResult:
        """게시 요청. 한 번만 보낸다.

        - 마감이 이미 지났으면 보내지 않는다: DeadlineExceededError (올라간 것 없음)
        - 명확한 거절(4xx): InstagramApiError
        - 그 밖에 게시물 ID를 확인하지 못하면(응답 없음·시간 초과·5xx·2xx인데 본문을 못 읽음): PublishUncertainError
        """
        _check_id(container_id)
        timeout = self._timeout("게시", deadline, container_id)
        path = f"/{self._config.user_id}/media_publish"
        marker = _SendMarker()
        try:
            response = self._http.post(
                self._config.base_url + path,
                data={"creation_id": container_id},
                headers=self._headers(),
                timeout=timeout,
                auth=marker,
            )
        except httpx2.DecodingError:
            raise PublishUncertainError(container_id, "응답 본문 해석 실패") from None
        except httpx2.TransportError:
            raise PublishUncertainError(container_id, "응답 없음") from None
        except RuntimeError:
            if not marker.entered and self._aborted:
                # 남은 시간 확인과 보내기 사이에 감시 타이머가 연결을 닫음: httpx2가 닫힌 연결 확인에서 멈췄다(보내지 않음)
                raise DeadlineExceededError("게시", container_id) from None
            # 보내기 단계에 들어간 뒤의 오류(응답 읽기 중 RuntimeError·StreamClosed 등)는 보냈는지 알 수 없다(#75 Infra 리뷰)
            raise PublishUncertainError(container_id, "응답 읽기 실패") from None
        if 400 <= response.status_code < 500:
            self._parse("게시", response)  # 명확한 거절: 4xx는 _parse가 항상 InstagramApiError를 낸다
        media_id = _media_id(response)
        if media_id is None:
            raise PublishUncertainError(container_id, f"HTTP {response.status_code}, 게시물 ID 확인 못 함")
        return PublishResult(media_id=media_id, container_id=container_id)

    def get_publishing_limit(self) -> PublishingLimit:
        """남은 게시 한도 조회 (2단계). 게시 한도를 쓰지 않는 읽기 요청이다.

        GET /{ig_user_id}/content_publishing_limit?fields=quota_usage,config
        → {"data": [{"quota_usage": 2, "config": {"quota_total": 50, "quota_duration": 86400}}]}
        한도가 남았는지 보고 게시를 막을지·미룰지는 Backend가 정한다. 여기서는 값만 돌려준다.
        PUBLISH_FINISH_SECONDS(150초)가 지나면 감시 타이머가 연결을 닫는다(DeadlineExceededError).
        """
        step = "한도 조회"
        deadline = self._clock() + PUBLISH_FINISH_SECONDS
        body = self._with_watchdog(
            PUBLISH_FINISH_SECONDS,
            lambda: self._request(
                step,
                "GET",
                f"/{self._config.user_id}/content_publishing_limit",
                deadline=deadline,
                params={"fields": "quota_usage,config"},
            ),
        )
        data = body.get("data")
        item = data[0] if isinstance(data, list) and data and isinstance(data[0], dict) else {}
        conf = item.get("config") if isinstance(item.get("config"), dict) else {}
        used = _int_or_none(item.get("quota_usage"))
        total = _int_or_none(conf.get("quota_total"))
        window = _int_or_none(conf.get("quota_duration"))
        if used is None or total is None or window is None or min(used, total, window) < 0:
            raise InstagramApiError(step, 200, meta_message="한도 값이 없거나 숫자가 아님")
        return PublishingLimit(used=used, total=total, window_seconds=window)

    # ---- 내부 ----

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._config.access_token}"}

    def _timeout(self, step: str, deadline: float | None, container_id: str | None) -> httpx2.Timeout:
        """요청 직전에 남은 시간을 확인한다. 지났으면 보내지 않고, 남았으면 요청 타임아웃을 그 안으로 줄인다."""
        if self._aborted:  # prepare의 끝 시각이 지나 연결을 닫았다
            raise DeadlineExceededError(step, container_id)
        if deadline is None:
            return httpx2.Timeout(READ_TIMEOUT_SECONDS, connect=CONNECT_TIMEOUT_SECONDS)
        remaining = deadline - self._clock()
        if remaining <= 0:
            raise DeadlineExceededError(step, container_id)
        return httpx2.Timeout(min(READ_TIMEOUT_SECONDS, remaining), connect=min(CONNECT_TIMEOUT_SECONDS, remaining))

    def _prepare_send_trace(self, method: str) -> Callable[[str, dict], None]:
        method_bytes = method.encode("ascii")
        writing_meta_headers = False

        def trace(event: str, info: dict) -> None:
            nonlocal writing_meta_headers
            _, _, action = event.partition(".")
            if action == "send_request_headers.started":
                # A proxy CONNECT is transport setup, so count only the actual request method.
                writing_meta_headers = getattr(info.get("request"), "method", None) == method_bytes
            elif action == "send_request_headers.complete" and writing_meta_headers:
                self.prepare_meta_attempted = True
            elif action == "receive_response_headers.complete" and writing_meta_headers:
                # Capture headers before httpx2 reads the body, which may fail.
                self.prepare_meta_attempted = True
                headers = info["return_value"][-1]
                for name, value in headers:
                    if name.lower() == b"x-fb-request-id" and value:
                        self.prepare_meta_request_id = value.decode("latin-1")

        return trace

    def _request(
        self,
        step: str,
        method: str,
        path: str,
        *,
        deadline: float | None = None,
        container_id: str | None = None,
        **kwargs: object,
    ) -> dict:
        timeout = self._timeout(step, deadline, container_id)
        if self._tracking_prepare:
            # Preserve proof from earlier requests. Before a write is confirmed, the result can be unknown.
            if self.prepare_meta_attempted is False:
                self.prepare_meta_attempted = None
            kwargs["extensions"] = {"trace": self._prepare_send_trace(method)}
        try:
            response = self._http.request(
                method, self._config.base_url + path, headers=self._headers(), timeout=timeout, **kwargs
            )
        except httpx2.TransportError:
            if self._aborted:  # prepare 끝 시각에 감시 타이머가 연결을 닫아 끊김
                raise DeadlineExceededError(step, container_id) from None
            raise InstagramNetworkError(step) from None
        except RuntimeError as error:
            # 남은 시간 확인과 보내기 사이에 감시 타이머가 연결을 닫으면 httpx2가 RuntimeError를 낸다(보내지 않음).
            # 응답 스트림 오류(StreamError)는 연결 실패와 같이 본다. 이 함수는 게시 요청에는 쓰지 않는다.
            if self._aborted:
                raise DeadlineExceededError(step, container_id) from None
            if isinstance(error, httpx2.StreamError):
                raise InstagramNetworkError(step) from None
            raise
        if self._tracking_prepare:
            self.prepare_meta_attempted = True
            received_id = response.headers.get("x-fb-request-id")
            if received_id:
                self.prepare_meta_request_id = received_id
        return self._parse(step, response)

    @staticmethod
    def _parse(step: str, response: httpx2.Response) -> dict:
        try:
            body = response.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise InstagramApiError(step, response.status_code, meta_message="JSON이 아닌 응답")
        error = body.get("error")
        if response.status_code >= 400 or error is not None:
            error = error if isinstance(error, dict) else {}
            raise InstagramApiError(
                step,
                response.status_code,
                code=_int_or_none(error.get("code")),
                subcode=_int_or_none(error.get("error_subcode")),
                is_transient=error.get("is_transient") if isinstance(error.get("is_transient"), bool) else None,
                fbtrace_id=error.get("fbtrace_id") if isinstance(error.get("fbtrace_id"), str) else None,
                meta_message=error.get("message") if isinstance(error.get("message"), str) else None,
            )
        return body

    @staticmethod
    def _take_id(step: str, body: dict) -> str:
        value = body.get("id")
        if not isinstance(value, str) or not _ID.fullmatch(value):
            raise InstagramApiError(step, 200, meta_message="컨테이너 ID 없음")
        return value


# 같은 프로세스 안의 컨테이너별 게시 잠금 (#74 4절 '보조 수단'). 여러 프로세스·서버나 재시작은 막지 못한다.
_PUBLISH_LOCKS: dict[str, threading.Lock] = {}
_PUBLISH_LOCKS_GUARD = threading.Lock()


def _container_lock(container_id: str) -> threading.Lock:
    with _PUBLISH_LOCKS_GUARD:
        return _PUBLISH_LOCKS.setdefault(container_id, threading.Lock())


class _SendMarker(httpx2.Auth):
    """게시 요청이 보내기 단계에 들어갔는지 표시한다. 요청은 바꾸지 않는다.

    httpx2는 '닫힌 연결' 확인을 통과한 뒤에 auth 흐름을 시작하고, 그다음 전송한다. 그래서 entered가 False면
    닫힌 연결 확인에서 멈춘 것(확실히 안 보냄)이고, True면 보냈을 수 있다(보냈는지 모름).
    """

    def __init__(self) -> None:
        self.entered = False

    def auth_flow(self, request: httpx2.Request) -> Iterator[httpx2.Request]:
        self.entered = True
        yield request


def _media_id(response: httpx2.Response) -> str | None:
    """게시 응답에서 게시물 ID를 꺼낸다. 2xx이고 JSON 객체에 숫자 id가 있을 때만 돌려주고, 아니면 None."""
    if not 200 <= response.status_code < 300:
        return None
    try:
        body = response.json()
    except ValueError:  # 빈 본문·HTML 등
        return None
    if not isinstance(body, dict) or body.get("error") is not None:
        return None
    media_id = body.get("id")
    return media_id if isinstance(media_id, str) and _ID.fullmatch(media_id) else None


def _check_id(value: str) -> None:
    """URL 경로에 넣는 ID는 숫자만 허용한다 (경로 조작 방지)."""
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError("Instagram ID는 숫자여야 합니다")


def _int_or_none(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _is_image_rejection(error: InstagramApiError) -> bool:
    """Meta가 이 사진 때문이라고 알려 준 거절인지.

    일시 장애 표시(is_transient=true)가 붙으면 다시 하면 될 수도 있으므로 사진 탓으로 보지 않는다.
    그 밖에는 HTTP 400이고 (code, subcode) 짝이 문서와 같을 때(IMAGE_REJECTIONS)만 사진 탓이다.
    """
    if error.is_transient:
        return False
    return error.http_status == 400 and (error.code, error.subcode) in IMAGE_REJECTIONS


def _is_fetch_failure(error: InstagramApiError) -> bool:
    """Meta가 사진을 가져오지 못했다는 거절인지 (IMAGE_FETCH_FAILURES). 일시 장애 표시와 상관없이 멈춘다."""
    return error.http_status == 400 and (error.code, error.subcode) in IMAGE_FETCH_FAILURES


def is_caption_rejection(error: InstagramApiError) -> bool:
    """최종 컨테이너 만들기에서 게시글이 한도를 넘었다는 거절인지 (CAPTION_REJECTIONS → CAPTION_INVALID)."""
    return error.http_status == 400 and (error.code, error.subcode) in CAPTION_REJECTIONS


def is_meta_unavailable(error: InstagramApiError) -> bool:
    """Meta 오류가 일시 장애(META_UNAVAILABLE)인지. 아니면 토큰·권한 등 거절(META_REJECTED)이다.

    일시 장애 표시가 있거나, 5xx이거나, 오류가 아닌 상태 번호인데 답의 모양이 이상한 경우(예: 200인데 JSON이 아님)다.
    """
    return bool(error.is_transient) or error.http_status >= 500 or error.http_status < 400


def publish_rejection_code(error: InstagramApiError) -> str | None:
    """게시 요청 거절이 '올라가지 않음'으로 확인되면 우리 오류 code를, 아니면 None(결과 불명)을 돌려준다.

    HTTP 400이고 일시 장애 표시가 없으며 (code, subcode) 짝이 목록에 있을 때만 거절이다.
    짝이 다르거나 처음 보는 code·5xx·일시 장애 표시는 모두 None이다(#74 4절).
    """
    if error.is_transient or error.http_status != 400:
        return None
    pair = (error.code, error.subcode)
    if pair in PUBLISH_LIMIT_REJECTIONS:
        return "PUBLISH_LIMIT_REACHED"
    if pair in PUBLISH_REJECTIONS:
        return "PUBLISH_REJECTED"
    return None
