"""인스타 게시 3단계: Meta로 보내기 전 검사.

Meta가 거절할 이미지·게시글을 미리 걸러서, 게시 한도(24시간 50건)와 컨테이너 한도(400개)를
헛되이 쓰지 않게 한다. 문제는 rules.py와 같은 Issue(field, code, message) 목록으로 돌려준다.
빈 목록이면 보내도 된다.

기준 (Meta ig-user/media 문서, 2026-12-09 확인)
- 이미지: JPEG만, 8MB 이하, 가로:세로 비율 4:5 ~ 1.91:1
  · 가로 320~1440px 밖이면 Meta가 크기를 맞춰 주므로 막지 않는다.
  · sRGB가 아니면 Meta가 바꿔 주므로 막지 않는다.
- 게시글: 2,200자 이하, 해시태그 5개 이하, @태그 20개 이하
  · 해시태그: Meta API 문서에는 아직 30개로 적혀 있지만, Instagram이 2025-12부터 게시물·릴스·캐러셀
    모두 게시물 하나에 5개로 줄였다. 작은 쪽(5개)을 쓴다. 캐러셀도 게시물 하나라 5개다.
- 이미지 주소: Meta가 직접 내려받으므로 https 공개 주소여야 한다.

게시글 검사(check_caption)는 4단계 조립(app/generators/caption.py)이 다 만든 글에 부른다.
"""

import re
from urllib.parse import urlsplit

from app.validators.rules import Issue

IMAGE_MAX_BYTES = 8_000_000  # 문서에 8MB/8MiB가 섞여 있어 작은 쪽
RATIO_MIN = (4, 5)  # 가로:세로 4:5 (세로로 긴 쪽 끝)
RATIO_MAX = (191, 100)  # 가로:세로 1.91:1 (가로로 긴 쪽 끝)
CAPTION_MAX = 2200
HASHTAGS_MAX = 5  # Instagram 2025-12 변경 (Meta API 문서는 아직 30개)
MENTIONS_MAX = 20

# 앞이 글자가 아닌 곳에서 시작하는 #태그·@태그 (이메일 a@b.com, 글 안의 C#은 세지 않는다)
_HASHTAG = re.compile(r"(?<![\w#])#\w+")
_MENTION = re.compile(r"(?<![\w@.])@[\w.]+")

# 크기 정보(가로·세로)가 들어 있는 JPEG 구간 표시 (SOF). C4·C8·CC는 다른 용도라 뺀다.
_SOF = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
# 길이 칸 없이 표시만 있는 구간
_NO_LENGTH = {0x01, *range(0xD0, 0xD8)}


def jpeg_size(data: bytes) -> tuple[int, int] | None:
    """JPEG 머리 부분에서 (가로, 세로)를 읽는다. JPEG가 아니거나 읽을 수 없으면 None.

    Pillow 없이 파일 머리만 본다. EXIF 회전 정보는 보지 않는다.
    """
    if not data.startswith(b"\xff\xd8"):
        return None
    i = 2
    n = len(data)
    while i + 4 <= n:
        if data[i] != 0xFF:
            return None
        marker = data[i + 1]
        if marker == 0xFF:  # 채움 바이트
            i += 1
            continue
        if marker in _NO_LENGTH:
            i += 2
            continue
        if marker == 0xDA:  # 이미지 본문 시작인데 크기 정보가 아직 없음
            return None
        length = int.from_bytes(data[i + 2 : i + 4], "big")
        if length < 2:
            return None
        if marker in _SOF:
            if i + 9 > n:
                return None
            height = int.from_bytes(data[i + 5 : i + 7], "big")
            width = int.from_bytes(data[i + 7 : i + 9], "big")
            return (width, height) if width and height else None
        i += 2 + length
    return None


def check_image(data: bytes, field: str = "image") -> list[Issue]:
    """이미지 파일 내용 검사: JPEG인지, 크기, 비율."""
    issues = []
    if len(data) > IMAGE_MAX_BYTES:
        issues.append(Issue(field, "image_too_large", f"이미지가 {IMAGE_MAX_BYTES:,}바이트를 넘습니다 ({len(data):,}바이트)"))
    size = jpeg_size(data)
    if size is None:
        issues.append(Issue(field, "image_not_jpeg", "JPEG 이미지가 아니거나 크기 정보를 읽을 수 없습니다"))
        return issues
    width, height = size
    # 정수로 비교한다: 4/5 <= 가로/세로 <= 1.91
    too_tall = width * RATIO_MIN[1] < height * RATIO_MIN[0]
    too_wide = width * RATIO_MAX[1] > height * RATIO_MAX[0]
    if too_tall or too_wide:
        issues.append(
            Issue(field, "image_ratio", f"가로:세로 비율이 4:5 ~ 1.91:1 밖입니다 ({width}x{height})")
        )
    return issues


def check_carousel_images(images: list[bytes], field: str = "images") -> list[Issue]:
    """캐러셀 각 이미지를 검사하고, 이미지끼리 가로세로 비율이 같은지 확인한다."""
    issues = [issue for i, data in enumerate(images) for issue in check_image(data, f"{field}[{i}]")]
    sizes = [jpeg_size(data) for data in images]
    valid_sizes = [(i, size) for i, size in enumerate(sizes) if size is not None]
    if len(valid_sizes) == len(images) and valid_sizes:
        first_width, first_height = valid_sizes[0][1]
        if any(width * first_height != first_width * height for _, (width, height) in valid_sizes[1:]):
            issues.append(Issue(field, "carousel_image_ratio_mismatch", "캐러셀 이미지의 가로:세로 비율이 서로 다릅니다"))
    return issues


def check_image_url(url: str, field: str = "image_url") -> list[Issue]:
    """Meta가 내려받을 주소인지 검사: https, 주소에 계정 정보(user:pass@) 없음."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return [Issue(field, "image_url_invalid", "이미지 주소를 읽을 수 없습니다")]
    if parts.scheme != "https" or not parts.hostname:
        return [Issue(field, "image_url_invalid", "이미지 주소는 https 공개 주소여야 합니다")]
    if parts.username or parts.password:
        return [Issue(field, "image_url_invalid", "이미지 주소에 계정 정보를 넣을 수 없습니다")]
    return []


def check_caption(caption: str, field: str = "caption") -> list[Issue]:
    """게시글 검사: 길이, 해시태그 수, @태그 수."""
    issues = []
    if len(caption) > CAPTION_MAX:
        issues.append(Issue(field, "caption_too_long", f"게시글이 {CAPTION_MAX}자를 넘습니다 ({len(caption)}자)"))
    hashtags = len(_HASHTAG.findall(caption))
    if hashtags > HASHTAGS_MAX:
        issues.append(Issue(field, "too_many_hashtags", f"해시태그가 {HASHTAGS_MAX}개를 넘습니다 ({hashtags}개)"))
    mentions = len(_MENTION.findall(caption))
    if mentions > MENTIONS_MAX:
        issues.append(Issue(field, "too_many_mentions", f"@태그가 {MENTIONS_MAX}개를 넘습니다 ({mentions}개)"))
    return issues
