"""Cost meter tests."""

from __future__ import annotations

import json
from pathlib import Path

from mobile_orchestrator.telemetry import CostMeter, from_anthropic_usage


def test_cost_meter_writes_jsonl(tmp_path: Path) -> None:
    meter = CostMeter(tmp_path, "MOB-1")
    row = meter.record(
        node="coder",
        iteration=1,
        model="claude-sonnet-4-6",
        input_tokens=1000,
        output_tokens=500,
    )
    assert row.cost_usd > 0
    lines = meter.path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    parsed = json.loads(lines[0])
    assert parsed["node"] == "coder" and parsed["iteration"] == 1


def test_cost_meter_total_sums_across_rows(tmp_path: Path) -> None:
    meter = CostMeter(tmp_path, "MOB-2")
    meter.record(
        node="router",
        iteration=0,
        model="claude-haiku-4-5-20251001",
        input_tokens=500,
        output_tokens=50,
    )
    meter.record(
        node="coder",
        iteration=1,
        model="claude-sonnet-4-6",
        input_tokens=2000,
        output_tokens=300,
    )
    total = meter.total()
    assert total > 0


def test_cost_meter_handles_unknown_model(tmp_path: Path) -> None:
    meter = CostMeter(tmp_path, "MOB-3")
    row = meter.record(
        node="coder",
        iteration=1,
        model="claude-unknown-future-model",
        input_tokens=1000,
        output_tokens=500,
    )
    assert row.cost_usd == 0.0


def test_from_anthropic_usage_from_dict() -> None:
    out = from_anthropic_usage(
        {
            "input_tokens": 100,
            "output_tokens": 50,
            "cache_read_input_tokens": 30,
            "cache_creation_input_tokens": 20,
        }
    )
    assert out == {
        "input_tokens": 100,
        "output_tokens": 50,
        "cache_read_tokens": 30,
        "cache_write_tokens": 20,
    }


def test_from_anthropic_usage_none() -> None:
    assert from_anthropic_usage(None) == {"input_tokens": 0, "output_tokens": 0}
