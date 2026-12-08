"""2단계: 완성 이미지에 맞춘 인스타그램 게시글·랜딩 소개·해시태그 생성 (2026-12-08).

흐름: PostRequest(사장님 입력 + 완성 이미지 + 기획서의 appeal·조각) → render_post_prompts()
      → 클라이언트 → JSON 글 → PostContent 검사
모델은 image_read(이미지 글자·장면·메시지)를 먼저 쓰고 그에 맞춰 글을 쓴다.
"""

from string import Template

from app.generators.ad_copy import (
    GenerationResult,
    VisionClient,
    VisionPrompts,
    _clean,
    _load,
    business_fields,
    generate_vision,
)
from app.schemas import PostContent, PostRequest

FRAGMENT_SEPARATOR = " / "


def render_post_prompts(request: PostRequest) -> VisionPrompts:
    """입력을 채운 2단계 프롬프트와 완성 이미지를 만든다. 채우지 못한 $빈칸이 있으면 KeyError."""
    # appeal·조각은 1단계 모델이 만든 글이지만 Backend를 거쳐 다시 들어오므로 사장님 입력처럼 정리한다.
    experience = request.experience
    fields = business_fields(request.store, request.today) | {
        "appeal": _clean(request.appeal),
        "exp_when": FRAGMENT_SEPARATOR.join(_clean(x) for x in experience.when),
        "exp_who": FRAGMENT_SEPARATOR.join(_clean(x) for x in experience.who),
        "exp_feeling": FRAGMENT_SEPARATOR.join(_clean(x) for x in experience.feeling),
    }
    user = Template(_load("post_user.txt")).substitute(fields)
    return VisionPrompts(system=_load("post_system.txt"), user=user, image=request.image)


def generate_post(request: PostRequest, client: VisionClient) -> GenerationResult:
    """완성 이미지와 입력으로 게시글·랜딩·해시태그를 만들고, PostContent 스키마에 맞는지 검사해 돌려준다."""
    return generate_vision(render_post_prompts(request), client, PostContent)
