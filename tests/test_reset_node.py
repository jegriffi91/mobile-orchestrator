"""Reset node tests — every ephemeral key is cleared; nothing else is touched."""

from __future__ import annotations

import pytest

from mobile_orchestrator.nodes.reset import reset_node
from mobile_orchestrator.state import (
    ACCUMULATING_KEYS,
    EPHEMERAL_KEYS,
    PERSISTENT_KEYS,
)


@pytest.mark.asyncio
async def test_reset_clears_all_ephemerals(frozen_state) -> None:
    state = frozen_state(
        current_diff="some diff",
        current_diff_path="/tmp/diff.patch",
        build_log_path="/tmp/build.log",
        build_success=False,
        last_failures=[{"name": "t", "file": "f.swift", "line": 1}],
        test_log_path="/tmp/test.log",
        test_success=False,
        ui_validation_ok=False,
        scratchpad="prior error",
        figma_refs={"url": "..."},
    )
    delta = await reset_node(state)
    for key in EPHEMERAL_KEYS:
        assert key in delta, f"reset should produce key {key!r}"
        assert delta[key] is None, f"reset should null key {key!r}, got {delta[key]!r}"


@pytest.mark.asyncio
async def test_reset_does_not_touch_persistent_or_accumulating(frozen_state) -> None:
    state = frozen_state(
        category="logic",
        seen_diff_hashes=["abc"],
        error_signature_history=["sig1"],
        stuck_counter=1,
        iteration_count=2,
        commit_history=[{"sha": "deadbeef", "branch": "x", "iteration": 1, "message": "m"}],
    )
    delta = await reset_node(state)
    for key in PERSISTENT_KEYS | ACCUMULATING_KEYS:
        assert key not in delta, (
            f"reset must not touch {key!r}; its absence from the delta lets reducers preserve it"
        )


@pytest.mark.asyncio
async def test_reset_preserves_ast_context(frozen_state) -> None:
    """Per Risk #1: ``ast_context`` is intentionally preserved across iterations."""
    state = frozen_state(ast_context={"snippets": [{"file": "x.swift"}]})
    delta = await reset_node(state)
    assert "ast_context" not in delta
    assert state["ast_context"] is not None
