"""인스타 게시 4단계: 최종 게시글 조립.

LLM이 만든 게시글·해시태그에 가게 정보(이름·장소·시간)를 붙여 인스타에 올릴 글 하나를 만든다.
다 만든 글은 3단계 검사(check_caption: 2,200자·해시태그 5개·@태그 20개)를 통과해야 하고,
통과하지 못하면 CaptionError를 낸다. 이때는 게시하지 않는다.

가게 1곳
    {게시글}
    (빈 줄)
    🚚 {가게 이름}
    📍 {장소}
    ⏰ {영업 시간}
    {가게 해시태그}

지역 캐러셀: 실제로 올라가는 사진의 가게만, 사진 순서대로
    {가게1 짧은 게시글}
    (빈 줄)
    🚚 / 📍 / ⏰ 가게1
    (빈 줄)
    {가게2 짧은 게시글}
    (빈 줄)
    🚚 / 📍 / ⏰ 가게2
    (빈 줄)
    #{지역} #{지역}푸드트럭 #푸드트럭 #{지역}맛집

- 캐러셀에서 사진이 한 장만 남으면 단일 게시가 되므로, 그 가게의 게시글·해시태그로 가게 1곳 글을 만든다.
- 가게별 짧은 게시글은 광고를 만들 때 LLM이 함께 쓴다(C안, 다음 작업). 여기서는 받은 글을 그대로 쓴다.
- "프로필 링크에서 확인하세요" 같은 안내 줄(link_line)은 팀 답(협의안 Q4) 전이라 기본으로 넣지 않는다.
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime

from app.generators.ad_copy import format_business_hours
from app.publishing.checks import check_caption
from app.validators.rules import Issue

STORE_MARK = "🚚"
PLACE_MARK = "📍"
TIME_MARK = "⏰"

# 지역 캐러셀 해시태그. 게시물 하나에 5개까지라 가게 이름·카테고리는 넣지 않는다(가게 이름은 가게 줄에 있다).
REGION_TAG_PATTERNS = ("#{region}", "#{region}푸드트럭", "#푸드트럭", "#{region}맛집")

_NOT_TAG_CHAR = re.compile(r"\W")  # 해시태그에 넣을 수 없는 글자 (띄어쓰기·기호·이모지)


class CaptionError(ValueError):
    """조립한 글이 3단계 검사를 통과하지 못함. 게시하지 않는다. issues에 문제 목록."""

    def __init__(self, issues: Sequence[Issue]) -> None:
        super().__init__("게시글이 인스타 한도를 넘어 게시하지 않습니다: " + ", ".join(i.code for i in issues))
        self.issues = tuple(issues)


@dataclass(frozen=True)
class PostStore:
    """게시글에 붙이는 가게 정보. Backend가 가진 원래 값을 그대로 받는다."""

    name: str
    place: str
    start_at: datetime
    end_at: datetime

    def __post_init__(self) -> None:
        # 가게 줄이 세 줄 모양을 지키도록 줄바꿈·겹친 띄어쓰기를 한 칸으로 줄인다
        object.__setattr__(self, "name", _one_line(self.name))
        object.__setattr__(self, "place", _one_line(self.place))
        if not self.name or not self.place:
            raise ValueError("가게 이름과 장소가 있어야 합니다")
        if self.start_at.tzinfo is None or self.end_at.tzinfo is None:
            raise ValueError("영업 시간은 시간대가 있는 시각이어야 합니다")
        if self.end_at <= self.start_at:
            raise ValueError("영업 끝 시각이 시작 시각보다 뒤여야 합니다")


@dataclass(frozen=True)
class CarouselPost:
    """캐러셀 사진 한 장에 해당하는 가게의 글. post_carousel에 넘기는 사진과 같은 순서로 둔다."""

    store: PostStore
    short_post: str  # 캐러셀용 짧은 게시글
    post: str  # 그 가게의 게시글 (사진이 한 장만 남아 단일 게시가 될 때 쓴다)
    hashtags: tuple[str, ...]  # 그 가게의 해시태그 (단일 게시가 될 때 쓴다)


def store_lines(store: PostStore) -> str:
    """🚚 가게 이름 / 📍 장소 / ⏰ 영업 시간, 세 줄."""
    return "\n".join(
        (
            f"{STORE_MARK} {store.name}",
            f"{PLACE_MARK} {store.place}",
            f"{TIME_MARK} {format_business_hours(store.start_at, store.end_at)}",
        )
    )


def region_hashtags(region: str) -> list[str]:
    """지역 캐러셀 해시태그 4개. 지역 이름의 띄어쓰기·기호는 뺀다 (예: "홍대 입구" → #홍대입구)."""
    name = _NOT_TAG_CHAR.sub("", region)
    if not name:
        raise ValueError("지역 이름으로 해시태그를 만들 수 없습니다")
    return [pattern.format(region=name) for pattern in REGION_TAG_PATTERNS]


def build_single_caption(
    post: str, store: PostStore, hashtags: Sequence[str], *, link_line: str | None = None
) -> str:
    """가게 1곳 게시글: 게시글 + 빈 줄 + 가게 줄 + 해시태그."""
    lines = [post.strip(), "", store_lines(store)]
    if link_line:
        lines.append(link_line)
    if hashtags:
        lines.append(" ".join(hashtags))
    return _checked("\n".join(lines))


def build_carousel_caption(
    posts: Sequence[CarouselPost], region: str, *, link_line: str | None = None
) -> str:
    """지역 캐러셀 게시글: 가게마다 (짧은 게시글 + 빈 줄 + 가게 줄), 사이에 빈 줄, 끝에 빈 줄 + 지역 해시태그."""
    if len(posts) < 2:
        raise ValueError("캐러셀 게시글은 가게가 2곳 이상이어야 합니다 (1곳이면 build_single_caption)")
    blocks = [f"{item.short_post.strip()}\n\n{store_lines(item.store)}" for item in posts]
    tail = [link_line] if link_line else []
    tail.append(" ".join(region_hashtags(region)))
    return _checked("\n\n".join(blocks) + "\n\n" + "\n".join(tail))


def carousel_caption_builder(
    posts: Sequence[CarouselPost], region: str, *, link_line: str | None = None
) -> Callable[[tuple[int, ...]], str]:
    """post_carousel에 넘길 '최종 포함 사진 위치 → 게시글' 함수.

    게시 클라이언트가 실패한 사진을 뺀 뒤에 부르므로, 빠진 사진의 가게는 글에도 들어가지 않는다.
    한 장만 남으면 그 가게 1곳 글을 만든다. 사진을 하나도 빼지 않은 글은 만들 때 미리 검사해서,
    처음부터 한도를 넘으면 Meta로 아무것도 보내기 전에 CaptionError를 낸다.
    """
    posts = tuple(posts)

    def build(included: tuple[int, ...]) -> str:
        chosen = [posts[index] for index in included]
        if len(chosen) == 1:
            only = chosen[0]
            return build_single_caption(only.post, only.store, only.hashtags, link_line=link_line)
        return build_carousel_caption(chosen, region, link_line=link_line)

    build(tuple(range(len(posts))))
    return build


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _checked(text: str) -> str:
    issues = check_caption(text)
    if issues:
        raise CaptionError(issues)
    return text
