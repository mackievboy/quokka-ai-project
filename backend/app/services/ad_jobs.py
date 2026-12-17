"""Durable owner admission. No paid calls, background task, queue or retry."""
from dataclasses import dataclass
import math


@dataclass(repr=False)
class OwnerRuntime:
    verifier: object
    repository: object
    deadline_seconds: float = 12.0
    mock_image_handoff: object | None = None

    def __post_init__(self):
        if (type(self.deadline_seconds) not in (int,float) or not math.isfinite(self.deadline_seconds)
                or not 0<self.deadline_seconds<=12):
            raise ValueError('A bounded owner request deadline is required.')
