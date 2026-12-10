"""인스타 게시 4단계 점검: 최종 게시글 조립. 네트워크·AI 호출 없음."""

from datetime import datetime

import pytest

from app.generators.caption import (
    CaptionError,
    CarouselPost,
    PostStore,
    build_carousel_caption,
    build_single_caption,
    carousel_caption_builder,
    region_hashtags,
)
from app.schemas import KST


def at(hour: int, day: int = 16) -> datetime:
    return datetime(2026, 12, day, hour, 0, tzinfo=KST)


KKUL = PostStore("꿀떡트럭", "망원한강공원 주차장 입구", at(17), at(22))
BUNG = PostStore("바삭붕어", "합정역 7번 출구 앞", at(15), at(21))
TACO = PostStore("문어대장", "망원시장 입구", at(16), at(20))
KKUL_TAGS = ("#꿀떡트럭", "#망원한강공원", "#분식", "#떡볶이", "#푸드트럭")


def carousel_post(store: PostStore, short_post: str, post: str = "가게 게시글", tags: tuple[str, ...] = ()) -> CarouselPost:
    return CarouselPost(store=store, short_post=short_post, post=post, hashtags=tags or (f"#{store.name}",))


POSTS = [
    carousel_post(KKUL, "치즈 불닭 떡볶이를 들고 왔어요.", "꿀떡트럭 게시글이에요.", KKUL_TAGS),
    carousel_post(BUNG, "갓 구운 팥붕어빵이 있어요."),
    carousel_post(TACO, "겉바속촉 타코야키예요."),
]


# ---- 가게 1곳 ----


def test_가게_1곳_글_모양() -> None:
    text = build_single_caption("국내산 쌀떡으로 만든 치즈 불닭 떡볶이를 들고 왔어요.", KKUL, KKUL_TAGS)
    assert text == (
        "국내산 쌀떡으로 만든 치즈 불닭 떡볶이를 들고 왔어요.\n"
        "\n"
        "🚚 꿀떡트럭\n"
        "📍 망원한강공원 주차장 입구\n"
        "⏰ 12월 16일(수) 17:00~22:00\n"
        "#꿀떡트럭 #망원한강공원 #분식 #떡볶이 #푸드트럭"
    )


def test_자정을_넘는_영업은_다음_날까지_적는다() -> None:
    late = PostStore("꿀떡트럭", "망원한강공원 주차장 입구", at(22), at(2, day=17))
    assert "⏰ 12월 16일(수) 22:00 ~ 12월 17일(목) 02:00" in build_single_caption("글", late, KKUL_TAGS)


def test_안내_줄은_넣을_때만_해시태그_앞에_들어간다() -> None:
    assert "프로필" not in build_single_caption("글", KKUL, KKUL_TAGS)
    text = build_single_caption("글", KKUL, KKUL_TAGS, link_line="프로필 링크에서 확인하세요")
    assert text.endswith("⏰ 12월 16일(수) 17:00~22:00\n프로필 링크에서 확인하세요\n" + " ".join(KKUL_TAGS))
    text = build_carousel_caption(POSTS[:2], "마포구", link_line="프로필 링크에서 확인하세요")
    assert text.endswith("⏰ 12월 16일(수) 15:00~21:00\n\n프로필 링크에서 확인하세요\n#마포구 #마포구푸드트럭 #푸드트럭 #마포구맛집")


# ---- 지역 캐러셀 ----


def test_지역_캐러셀_글_모양() -> None:
    text = build_carousel_caption(POSTS[:2], "마포구")
    assert text == (
        "치즈 불닭 떡볶이를 들고 왔어요.\n"
        "\n"
        "🚚 꿀떡트럭\n"
        "📍 망원한강공원 주차장 입구\n"
        "⏰ 12월 16일(수) 17:00~22:00\n"
        "\n"
        "갓 구운 팥붕어빵이 있어요.\n"
        "\n"
        "🚚 바삭붕어\n"
        "📍 합정역 7번 출구 앞\n"
        "⏰ 12월 16일(수) 15:00~21:00\n"
        "\n"
        "#마포구 #마포구푸드트럭 #푸드트럭 #마포구맛집"
    )


def test_지역_해시태그는_4개이고_띄어쓰기_기호는_뺀다() -> None:
    assert region_hashtags("홍대 입구!") == ["#홍대입구", "#홍대입구푸드트럭", "#푸드트럭", "#홍대입구맛집"]
    with pytest.raises(ValueError):
        region_hashtags(" !! ")


def test_캐러셀_글은_가게가_2곳_이상이어야_한다() -> None:
    with pytest.raises(ValueError):
        build_carousel_caption(POSTS[:1], "마포구")


# ---- 사진을 뺀 뒤 글 만들기 ----


def test_빠진_사진의_가게는_글에_넣지_않는다() -> None:
    build = carousel_caption_builder(POSTS, "마포구")
    text = build((0, 2))
    assert "꿀떡트럭" in text and "문어대장" in text
    assert "바삭붕어" not in text and "팥붕어빵" not in text
    assert text.index("꿀떡트럭") < text.index("문어대장")  # 사진 순서대로


def test_한_장만_남으면_그_가게_1곳_글로_만든다() -> None:
    text = carousel_caption_builder(POSTS, "마포구")((0,))
    assert text == build_single_caption("꿀떡트럭 게시글이에요.", KKUL, KKUL_TAGS)
    assert "#마포구" not in text


def test_처음부터_한도를_넘으면_만들_때_바로_알린다() -> None:
    long_posts = [carousel_post(KKUL, "가" * 800), carousel_post(BUNG, "나" * 800), carousel_post(TACO, "다" * 800)]
    with pytest.raises(CaptionError) as info:
        carousel_caption_builder(long_posts, "마포구")
    assert [issue.code for issue in info.value.issues] == ["caption_too_long"]


# ---- 마지막 검사 (3단계 check_caption) ----


def test_해시태그가_5개를_넘으면_게시하지_않는다() -> None:
    with pytest.raises(CaptionError) as info:
        build_single_caption("글", KKUL, (*KKUL_TAGS, "#여섯번째"))
    assert [issue.code for issue in info.value.issues] == ["too_many_hashtags"]


def test_본문에_섞인_해시태그도_합쳐서_센다() -> None:
    with pytest.raises(CaptionError):
        build_single_caption("오늘도 #영업중", KKUL, KKUL_TAGS)


def test_2200자를_넘으면_게시하지_않는다() -> None:
    with pytest.raises(CaptionError) as info:
        build_single_caption("가" * 2200, KKUL, KKUL_TAGS)
    assert [issue.code for issue in info.value.issues] == ["caption_too_long"]


# ---- 가게 정보 ----


def test_가게_이름과_장소의_줄바꿈은_한_칸으로_줄인다() -> None:
    store = PostStore(" 꿀떡\n트럭 ", "망원한강공원\r\n주차장  입구", at(17), at(22))
    assert (store.name, store.place) == ("꿀떡 트럭", "망원한강공원 주차장 입구")


@pytest.mark.parametrize(
    "name,place,start,end",
    [
        ("", "망원", at(17), at(22)),
        ("꿀떡트럭", "  ", at(17), at(22)),
        ("꿀떡트럭", "망원", datetime(2026, 12, 16, 17), at(22)),
        ("꿀떡트럭", "망원", at(22), at(17)),
    ],
    ids=["이름 없음", "장소 없음", "시간대 없는 시각", "끝이 시작보다 앞"],
)
def test_가게_정보가_틀리면_오류(name: str, place: str, start: datetime, end: datetime) -> None:
    with pytest.raises(ValueError):
        PostStore(name, place, start, end)
