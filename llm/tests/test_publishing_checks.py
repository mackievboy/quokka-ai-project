"""SNS 3단계 점검: Meta로 보내기 전 검사. 네트워크 호출 없음.

테스트용 JPEG는 머리 부분(크기 정보)만 있는 작은 바이트로 만든다.
"""

import pytest

from app.publishing.checks import (
    CAPTION_MAX,
    HASHTAGS_MAX,
    IMAGE_MAX_BYTES,
    check_caption,
    check_image,
    check_image_url,
    jpeg_size,
)


def fake_jpeg(width: int, height: int, *, sof: int = 0xC0, pad: int = 0, with_app: bool = True) -> bytes:
    """SOI + (APP0) + SOF(크기) + SOS 모양의 가짜 JPEG."""
    out = b"\xff\xd8"
    if with_app:
        app = b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
        out += b"\xff\xe0" + (len(app) + 2).to_bytes(2, "big") + app
    sof_body = b"\x08" + height.to_bytes(2, "big") + width.to_bytes(2, "big") + b"\x03" + b"\x00" * 9
    out += bytes([0xFF, sof]) + (len(sof_body) + 2).to_bytes(2, "big") + sof_body
    out += b"\xff\xda\x00\x02" + b"\x00" * pad
    return out


def codes(issues: list) -> list[str]:
    return [i.code for i in issues]


# ---- JPEG 크기 읽기 ----


@pytest.mark.parametrize("sof", [0xC0, 0xC2])  # 기본 JPEG, 프로그레시브 JPEG
def test_JPEG_크기를_읽는다(sof: int) -> None:
    assert jpeg_size(fake_jpeg(1080, 1350, sof=sof)) == (1080, 1350)


def test_채움_바이트가_있어도_읽는다() -> None:
    data = fake_jpeg(1080, 1080)
    data = data[:2] + b"\xff" + data[2:]  # 구간 표시 앞 채움 바이트
    assert jpeg_size(data) == (1080, 1080)


@pytest.mark.parametrize(
    "data",
    [
        b"\x89PNG\r\n\x1a\n" + b"\x00" * 20,  # PNG
        b"RIFF\x00\x00\x00\x00WEBP",  # WebP
        b"\xff\xd8\xff\xda\x00\x02",  # 크기 정보 없이 본문 시작
        b"\xff\xd8\xff\xc0\x00",  # 중간에 끊김
        b"",
    ],
    ids=["PNG", "WebP", "크기 정보 없음", "끊긴 파일", "빈 파일"],
)
def test_JPEG가_아니거나_읽을_수_없으면_None(data: bytes) -> None:
    assert jpeg_size(data) is None


# ---- 이미지 검사 ----


@pytest.mark.parametrize("size", [(1080, 1350), (1080, 1080), (1910, 1000), (320, 400)])
def test_허용_비율은_통과(size: tuple[int, int]) -> None:
    assert check_image(fake_jpeg(*size)) == []


@pytest.mark.parametrize("size", [(1080, 1920), (1080, 1351), (1911, 1000)])
def test_비율이_범위_밖이면_문제(size: tuple[int, int]) -> None:
    assert codes(check_image(fake_jpeg(*size))) == ["image_ratio"]


def test_JPEG가_아니면_문제() -> None:
    assert codes(check_image(b"\x89PNG\r\n\x1a\n" + b"\x00" * 20)) == ["image_not_jpeg"]


def test_8MB를_넘으면_문제() -> None:
    data = fake_jpeg(1080, 1350, pad=IMAGE_MAX_BYTES)
    assert codes(check_image(data)) == ["image_too_large"]


def test_8MB_딱_맞으면_통과() -> None:
    data = fake_jpeg(1080, 1350)
    data += b"\x00" * (IMAGE_MAX_BYTES - len(data))
    assert check_image(data) == []


# ---- 이미지 주소 ----


def test_https_공개_주소는_통과() -> None:
    assert check_image_url("https://pub.example.r2.dev/ads/1.jpg") == []


@pytest.mark.parametrize(
    "url",
    ["http://example.com/a.jpg", "file:///etc/passwd", "https:///a.jpg", "https://user:pw@example.com/a.jpg", "a.jpg"],
)
def test_https가_아니거나_계정_정보가_있으면_문제(url: str) -> None:
    assert codes(check_image_url(url)) == ["image_url_invalid"]


# ---- 게시글 ----


def test_게시글_한도_안이면_통과() -> None:
    caption = "오늘 영업합니다 " + " ".join(f"#태그{i}" for i in range(5)) + " @truck_a"
    assert check_caption(caption) == []


def test_게시글_길이() -> None:
    assert check_caption("가" * CAPTION_MAX) == []
    assert codes(check_caption("가" * (CAPTION_MAX + 1))) == ["caption_too_long"]


def test_해시태그는_게시물_하나에_5개까지() -> None:
    """Instagram 2025-12 변경: 게시물·릴스·캐러셀 모두 5개 (Meta API 문서는 아직 30개)."""
    assert HASHTAGS_MAX == 5
    assert check_caption(" ".join(f"#붕어{i}" for i in range(5))) == []
    assert codes(check_caption(" ".join(f"#붕어{i}" for i in range(6)))) == ["too_many_hashtags"]


def test_글_안의_샵과_이메일은_세지_않는다() -> None:
    caption = "C#" * 40 + " 문의 a@b.com " * 30 + " ##"
    assert check_caption(caption) == []


def test_at태그_21개는_문제() -> None:
    caption = " ".join(f"@truck_{i}" for i in range(21))
    assert codes(check_caption(caption)) == ["too_many_mentions"]


def test_여러_문제는_모두_알려준다() -> None:
    caption = "가" * CAPTION_MAX + " " + " ".join(f"#t{i}" for i in range(6))
    assert codes(check_caption(caption)) == ["caption_too_long", "too_many_hashtags"]
