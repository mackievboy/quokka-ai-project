"""지역별 Instagram 캐러셀 본문 생성."""

import json
import time
from dataclasses import dataclass
from pathlib import Path
from string import Template
from typing import Protocol

from pydantic import ValidationError

from app.generators.ad_copy import AdGenerationError, ClientReply, Prompts
from app.schemas import CarouselCaptionContent, CarouselCaptionRequest


class CarouselCaptionClient(Protocol):
    def complete_carousel(self, prompts: Prompts) -> ClientReply: ...


@dataclass(frozen=True)
class CarouselGenerationResult:
    content: CarouselCaptionContent
    model: str
    elapsed_seconds: float
    input_tokens: int
    output_tokens: int


PROMPTS_DIR = Path(__file__).resolve().parents[1] / "prompts"


def render_carousel_prompts(request: CarouselCaptionRequest) -> Prompts:
    data = json.dumps(
        {"region": request.region, "items": [item.model_dump(mode="json") for item in request.items]},
        ensure_ascii=False,
    )
    system = (PROMPTS_DIR / "carousel_caption_system.txt").read_text(encoding="utf-8")
    user = Template((PROMPTS_DIR / "carousel_caption_user.txt").read_text(encoding="utf-8")).substitute(
        carousel_data=data
    )
    return Prompts(system=system, user=user)


def generate_carousel_caption(
    request: CarouselCaptionRequest, client: CarouselCaptionClient
) -> CarouselGenerationResult:
    prompts = render_carousel_prompts(request)
    started = time.perf_counter()
    reply = client.complete_carousel(prompts)
    elapsed = time.perf_counter() - started
    try:
        content = CarouselCaptionContent.model_validate_json(reply.text)
    except ValidationError as error:
        fields = sorted({"caption" if err["loc"][:1] == ("caption",) else "(전체)" for err in error.errors()})
        raise AdGenerationError("invalid_output", f"캐러셀 출력 형식이 올바르지 않습니다: {', '.join(fields)}") from None
    return CarouselGenerationResult(
        content=content,
        model=reply.model,
        elapsed_seconds=round(elapsed, 2),
        input_tokens=reply.input_tokens,
        output_tokens=reply.output_tokens,
    )
