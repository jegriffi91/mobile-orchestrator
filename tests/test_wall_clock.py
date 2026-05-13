"""Wall-clock cap: hard ceiling on run duration.

The cap is checked at every retry gate in ``_retry_or_giveup``. When breached
the loop routes to ``human_intervention`` and sets ``wall_clock_breached=True``
so the failure-reason summary surfaces the cause to the engineer.
"""

from __future__ import annotations

import time

import pytest

from mobile_orchestrator.graph import _retry_or_giveup
from mobile_orchestrator.nodes.human import _failure_reason


def test_wall_clock_under_limit_allows_retry(frozen_state) -> None:
    state = frozen_state(
        run_started_at=time.time() - 60,  # 60 seconds ago
        wall_clock_limit_seconds=1800,  # 30 minutes
        iteration_count=1,
        seen_diff_hashes=["a"],
    )
    assert _retry_or_giveup(state, src="test") == "reset"


def test_wall_clock_exceeded_routes_to_human(frozen_state) -> None:
    state = frozen_state(
        run_started_at=time.time() - 7200,  # 2 hours ago
        wall_clock_limit_seconds=1800,  # 30 minutes
        iteration_count=1,
        seen_diff_hashes=["a"],
        stuck_counter=0,
    )
    assert _retry_or_giveup(state, src="test") == "human_intervention"


def test_wall_clock_missing_fields_defaults_to_disabled(frozen_state) -> None:
    """If the run wasn't started via _run (no wall-clock fields set),
    the cap doesn't trigger — only the existing iteration/stuck gates do."""
    state = frozen_state(iteration_count=1, seen_diff_hashes=["a"])
    # No run_started_at, no wall_clock_limit_seconds. Should still route to reset.
    assert _retry_or_giveup(state, src="test") == "reset"


def test_human_intervention_reports_wall_clock_breach(frozen_state) -> None:
    state = frozen_state(wall_clock_breached=True, iteration_count=2)
    assert "wall-clock" in _failure_reason(state).lower()


def test_cli_flag_seeds_wall_clock_in_payload(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """``mo run --wall-clock-minutes 45`` should propagate 45*60 into state."""
    from contextlib import asynccontextmanager

    from mobile_orchestrator import __main__ as main_module

    captured: dict = {}

    class _FakeGraph:
        async def ainvoke(self, payload: dict, _config: dict) -> None:
            captured["payload"] = payload

    @asynccontextmanager
    async def fake_ctx():
        yield _FakeGraph()

    monkeypatch.setattr(main_module, "get_compiled_graph_ctx", fake_ctx)
    # Silence notify
    from mobile_orchestrator import notify as notify_module

    async def silent(*a, **k):
        pass

    monkeypatch.setattr(notify_module, "_notifier", silent)

    import asyncio

    asyncio.run(main_module._run("MOB-WC-1", None, wall_clock_minutes=45))
    assert captured["payload"]["wall_clock_limit_seconds"] == 45 * 60
    assert captured["payload"]["run_started_at"] > 0


def test_cli_default_wall_clock_is_30_minutes(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    from contextlib import asynccontextmanager

    from mobile_orchestrator import __main__ as main_module

    captured: dict = {}

    class _FakeGraph:
        async def ainvoke(self, payload: dict, _config: dict) -> None:
            captured["payload"] = payload

    @asynccontextmanager
    async def fake_ctx():
        yield _FakeGraph()

    monkeypatch.setattr(main_module, "get_compiled_graph_ctx", fake_ctx)
    from mobile_orchestrator import notify as notify_module

    async def silent(*a, **k):
        pass

    monkeypatch.setattr(notify_module, "_notifier", silent)

    import asyncio

    asyncio.run(main_module._run("MOB-WC-2", None, wall_clock_minutes=None))
    assert captured["payload"]["wall_clock_limit_seconds"] == 30 * 60
