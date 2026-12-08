"""1단계: 디자인 엔진에 넘길 광고 기획서(Brief) 생성 (2026-12-08).

흐름: BriefRequest(사장님 입력 + 원본 사진) → render_brief_prompts() → 클라이언트 → JSON 글 → Brief 검사
기획서는 Backend가 보관해 디자인 엔진(이미지 담당)에 넘기고, appeal·experience는 2단계 글에도 다시 넘긴다.
엔진용 프롬프트 글로 바꾸는 일은 이미지 담당 쪽에서 한다 (2026-12-08 결정, 협의 필요).
"""

from string import Template

from app.generators.ad_copy import (
    GenerationResult,
    VisionClient,
    VisionPrompts,
    _load,
    business_fields,
    generate_vision,
)
from app.schemas import Brief, BriefRequest


def render_brief_prompts(request: BriefRequest) -> VisionPrompts:
    """입력을 채운 1단계 프롬프트와 원본 사진을 만든다. 채우지 못한 $빈칸이 있으면 KeyError."""
    user = Template(_load("brief_user.txt")).substitute(business_fields(request.store, request.today))
    return VisionPrompts(system=_load("brief_system.txt"), user=user, image=request.photo)


def generate_brief(request: BriefRequest, client: VisionClient) -> GenerationResult:
    """원본 사진과 사장님 입력으로 기획서를 만들고, Brief 스키마에 맞는지 검사해 돌려준다."""
    return generate_vision(render_brief_prompts(request), client, Brief)
