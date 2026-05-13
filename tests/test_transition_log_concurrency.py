"""C4: ``_TRANSITION_LOG`` is per-task (ContextVar-isolated), not global.

The original implementation kept the log in a module-level list. Two concurrent
``ainvoke`` calls (the design's headline parallelism feature) would cross-pollute
each other's recorded transitions and break the e2e coverage assertion. After C4
the log lives in a ``ContextVar`` so each asyncio task / thread gets its own.
"""

from __future__ import annotations

import asyncio

import pytest

from mobile_orchestrator.graph import (
    route_by_category,
    start_transition_log,
    stop_transition_log,
)


@pytest.mark.asyncio
async def test_transition_log_isolated_across_concurrent_tasks() -> None:
    """Two concurrent runners must each see only their own transitions."""

    async def runner(category: str) -> list[tuple[str, str]]:
        start_transition_log()
        # Force interleaving with the sibling task so any shared-mutable-state bug
        # has a chance to leak.
        await asyncio.sleep(0)
        route_by_category({"category": category})
        await asyncio.sleep(0)
        return stop_transition_log()

    ui_log, na_log = await asyncio.gather(
        runner("ui"),
        runner("non_actionable"),
    )

    assert ("router", "ast_context") in ui_log
    assert ("router", "human_intervention") not in ui_log

    assert ("router", "human_intervention") in na_log
    assert ("router", "ast_context") not in na_log


@pytest.mark.asyncio
async def test_transition_log_stopped_outside_task_returns_empty() -> None:
    """Stopping in a task that never started returns an empty list (not the
    sibling task's log)."""

    async def runner_that_starts() -> None:
        start_transition_log()
        route_by_category({"category": "ui"})

    async def runner_that_only_stops() -> list[tuple[str, str]]:
        return stop_transition_log()

    _, captured = await asyncio.gather(runner_that_starts(), runner_that_only_stops())
    assert captured == []


def test_transition_log_default_is_inert_outside_a_started_scope() -> None:
    """Without ``start_transition_log``, recording is a no-op even if calls happen."""
    # Ensure no residual log from any prior test.
    stop_transition_log()
    route_by_category({"category": "ui"})
    captured = stop_transition_log()
    assert captured == []
