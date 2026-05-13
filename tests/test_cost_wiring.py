"""S2: every LLM call writes a row to ``${ARTIFACT_DIR}/${thread_id}/cost.jsonl``.

The CostMeter module was unit-tested but never invoked from any node. Without
this wiring the cost-control story is half-built — Sonnet-vs-Opus opt-in via env
exists but engineers can't see what a run actually spent.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage

from mobile_orchestrator.nodes.coder import _coder_impl
from mobile_orchestrator.nodes.router import _router_impl
from mobile_orchestrator.state import NOCHANGE_SENTINEL


class _UsageLLM:
    """Stub that sets ``usage_metadata`` on its response so the meter records non-zero."""

    def __init__(self, content: str, *, input_tokens: int = 100, output_tokens: int = 50) -> None:
        self.content = content
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens

    async def ainvoke(self, _messages, **_):
        return AIMessage(
            content=self.content,
            id="usage-llm",
            usage_metadata={
                "input_tokens": self.input_tokens,
                "output_tokens": self.output_tokens,
                "total_tokens": self.input_tokens + self.output_tokens,
            },
        )


def _read_cost_rows(artifact_dir: Path, thread_id: str) -> list[dict]:
    path = artifact_dir / thread_id / "cost.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


@pytest.mark.asyncio
async def test_router_records_cost_row(frozen_state, temp_artifact_dir) -> None:
    state = frozen_state(thread_id="COST-ROUTER-1")
    llm = _UsageLLM("logic", input_tokens=120, output_tokens=10)
    await _router_impl(state, llm=llm)
    rows = _read_cost_rows(temp_artifact_dir, "COST-ROUTER-1")
    assert len(rows) == 1
    assert rows[0]["node"] == "router"
    assert rows[0]["input_tokens"] == 120
    assert rows[0]["output_tokens"] == 10
    assert rows[0]["cost_usd"] > 0


@pytest.mark.asyncio
async def test_coder_records_cost_row(frozen_state, temp_artifact_dir) -> None:
    state = frozen_state(thread_id="COST-CODER-1", iteration_count=1)
    llm = _UsageLLM(NOCHANGE_SENTINEL, input_tokens=2000, output_tokens=8)
    await _coder_impl(state, llm=llm)
    rows = _read_cost_rows(temp_artifact_dir, "COST-CODER-1")
    assert len(rows) == 1
    assert rows[0]["node"] == "coder"
    assert rows[0]["iteration"] == 1
    assert rows[0]["input_tokens"] == 2000


@pytest.mark.asyncio
async def test_cost_records_with_missing_usage(frozen_state, temp_artifact_dir) -> None:
    """When the response lacks ``usage_metadata`` (e.g., the basic FakeChatModel),
    the meter records a row with zeros — the wiring is intact even if numbers
    aren't useful."""
    from tests.conftest import FakeChatModel

    state = frozen_state(thread_id="COST-EMPTY-1")
    llm = FakeChatModel(responses=["logic"])
    await _router_impl(state, llm=llm)
    rows = _read_cost_rows(temp_artifact_dir, "COST-EMPTY-1")
    assert len(rows) == 1
    assert rows[0]["input_tokens"] == 0
    assert rows[0]["output_tokens"] == 0
