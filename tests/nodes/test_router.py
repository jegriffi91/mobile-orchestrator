"""Unit tests for the Router node — category extraction + fallback handling."""

from __future__ import annotations

import pytest

from mobile_orchestrator.nodes.router import _router_impl


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "raw, expected",
    [
        ("ui", "ui"),
        ("logic", "logic"),
        ("networking", "networking"),
        ("docs", "docs"),
        ("non_actionable", "non_actionable"),
        ("UI", "ui"),
        (" logic\n", "logic"),
        # Prompt is strict: anything that doesn't start with a valid category word
        # falls through to unknown. This is intentional — we don't want the model
        # narrating into a category that wasn't meant.
        ("This is a UI ticket", "unknown"),
        ("garbage value", "unknown"),
        ("", "unknown"),
    ],
)
async def test_router_normalizes_category(frozen_state, fake_llm, raw, expected) -> None:
    fake_llm.responses = [raw]
    state = frozen_state()
    delta = await _router_impl(state, llm=fake_llm)
    assert delta["category"] == expected
