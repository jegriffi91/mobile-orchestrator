"""Cost accounting for LLM invocations.

Every LLM call goes through the meter, which writes a JSONL row to
``${ARTIFACT_DIR}/${thread_id}/cost.jsonl``. Tail it offline to see per-iteration spend.

Prices are stored as USD-per-million-tokens. Update the table when Anthropic moves prices.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Approximate published USD-per-million-tokens. Cache-read and cache-write are estimated as
# fractions of input — update with concrete numbers when they're published for the 4.x line.
PRICE_TABLE: dict[str, dict[str, float]] = {
    "claude-haiku-4-5-20251001": {
        "input": 1.00,
        "output": 5.00,
        "cache_read": 0.10,
        "cache_write": 1.25,
    },
    "claude-sonnet-4-6": {
        "input": 3.00,
        "output": 15.00,
        "cache_read": 0.30,
        "cache_write": 3.75,
    },
    "claude-opus-4-7": {
        "input": 15.00,
        "output": 75.00,
        "cache_read": 1.50,
        "cache_write": 18.75,
    },
}


@dataclass
class CostRow:
    node: str
    iteration: int
    model: str
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float = field(default=0.0)
    ts: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def compute_cost(self) -> float:
        prices = PRICE_TABLE.get(self.model)
        if prices is None:
            return 0.0
        return (
            self.input_tokens * prices["input"]
            + self.output_tokens * prices["output"]
            + self.cache_read_tokens * prices["cache_read"]
            + self.cache_write_tokens * prices["cache_write"]
        ) / 1_000_000


class CostMeter:
    """Append-only JSONL writer scoped to one run."""

    def __init__(self, artifact_dir: Path, thread_id: str) -> None:
        self._dir = artifact_dir / thread_id
        self._dir.mkdir(parents=True, exist_ok=True)
        self._path = self._dir / "cost.jsonl"
        self._lock = threading.Lock()

    def record(
        self,
        *,
        node: str,
        iteration: int,
        model: str,
        input_tokens: int,
        output_tokens: int,
        cache_read_tokens: int = 0,
        cache_write_tokens: int = 0,
    ) -> CostRow:
        row = CostRow(
            node=node,
            iteration=iteration,
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_tokens=cache_read_tokens,
            cache_write_tokens=cache_write_tokens,
        )
        row.cost_usd = row.compute_cost()
        line = json.dumps(row.__dict__)
        with self._lock, self._path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
        return row

    def total(self) -> float:
        """Sum all recorded cost. Reads the JSONL fresh."""
        if not self._path.exists():
            return 0.0
        total = 0.0
        with self._path.open(encoding="utf-8") as f:
            for line in f:
                try:
                    total += float(json.loads(line).get("cost_usd", 0.0))
                except json.JSONDecodeError:
                    continue
        return total

    @property
    def path(self) -> Path:
        return self._path


def from_anthropic_usage(usage: Any) -> dict[str, int]:
    """Map an Anthropic SDK ``Usage`` (or dict) into the meter's keyword args."""
    if usage is None:
        return {"input_tokens": 0, "output_tokens": 0}
    get = usage.get if isinstance(usage, dict) else lambda k, d=0: getattr(usage, k, d)
    return {
        "input_tokens": int(get("input_tokens", 0) or 0),
        "output_tokens": int(get("output_tokens", 0) or 0),
        "cache_read_tokens": int(get("cache_read_input_tokens", 0) or 0),
        "cache_write_tokens": int(get("cache_creation_input_tokens", 0) or 0),
    }
