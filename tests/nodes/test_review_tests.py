"""Unit tests for the review_tests node — approved / rejected / budget paths."""

from __future__ import annotations

import time

import pytest
from langgraph.types import Command

from mobile_orchestrator.nodes.review_tests import _review_tests_impl


@pytest.mark.asyncio
async def test_review_tests_approved_routes_to_reset(frozen_state) -> None:
    state = frozen_state(human_decision_tests="approved", test_writer_iterations=1)
    out = await _review_tests_impl(state)
    assert isinstance(out, Command)
    assert out.goto == "reset"
    # Decision fields are cleared so a future gate-stop requires a fresh signal.
    assert out.update["human_decision_tests"] is None
    assert out.update["human_feedback_tests"] is None


@pytest.mark.asyncio
async def test_review_tests_rejected_routes_to_test_writer_with_feedback(
    frozen_state,
) -> None:
    state = frozen_state(
        human_decision_tests="rejected",
        human_feedback_tests="missing edge case for empty input",
        test_writer_iterations=1,
    )
    out = await _review_tests_impl(state)
    assert isinstance(out, Command)
    assert out.goto == "test_writer"
    assert "messages" in out.update
    assert "missing edge case" in out.update["messages"][0].content


@pytest.mark.asyncio
async def test_review_tests_none_decision_treated_as_rejected(frozen_state) -> None:
    """Resuming without setting human_decision_tests is a no-op rejection.

    The graph rebounds to test_writer for another draft. No messages are
    appended (no feedback to propagate).
    """
    state = frozen_state(test_writer_iterations=1)
    out = await _review_tests_impl(state)
    assert isinstance(out, Command)
    assert out.goto == "test_writer"
    assert "messages" not in out.update


@pytest.mark.asyncio
async def test_review_tests_bails_to_human_on_wall_clock_breach(
    frozen_state, settings_override
) -> None:
    state = frozen_state(
        human_decision_tests="rejected",
        run_started_at=time.time() - 99999,
        wall_clock_limit_seconds=10,
    )
    out = await _review_tests_impl(state)
    assert isinstance(out, Command)
    assert out.goto == "human_intervention"
    assert out.update.get("wall_clock_breached") is True


@pytest.mark.asyncio
async def test_review_tests_bails_to_human_on_budget_exhaustion(
    frozen_state, monkeypatch, settings_override
) -> None:
    monkeypatch.setenv("TEST_WRITER_MAX_ITERATIONS", "2")
    from mobile_orchestrator.config import get_settings

    get_settings.cache_clear()
    state = frozen_state(
        human_decision_tests="rejected",
        test_writer_iterations=2,
    )
    out = await _review_tests_impl(state)
    assert isinstance(out, Command)
    assert out.goto == "human_intervention"
