"""Step-by-step record of what the agent did for one message, and with which engine."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Step:
    stage: str          # read | understand | extract | match | rules | reply | guard | approval
    engine: str         # e.g. "SIE score · BAAI/bge-reranker-v2-m3" or "offline · regex"
    summary: str
    sie: bool = False
    fallback_reason: str | None = None
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class Trace:
    steps: list[Step] = field(default_factory=list)

    def sie(self, stage: str, endpoint: str, model: str, summary: str, **data: Any) -> None:
        self.steps.append(Step(stage, f"SIE {endpoint} · {model}", summary, True, None, data))

    def local(self, stage: str, method: str, summary: str, *, fallback_reason: str | None = None,
              **data: Any) -> None:
        self.steps.append(Step(stage, f"local · {method}", summary, False, fallback_reason, data))

    def to_list(self) -> list[dict[str, Any]]:
        return [asdict(s) for s in self.steps]
