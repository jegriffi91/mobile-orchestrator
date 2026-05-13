"""CLI tests for the test-review gate subcommands.

``mo approve-tests`` and ``mo reject-tests`` route through ``_resume`` with the
TDD-gate decision fields (``human_decision_tests`` / ``human_feedback_tests``)
instead of the push-gate fields.
"""

from __future__ import annotations

from typing import Any

import pytest

from mobile_orchestrator import __main__ as cli


class _FakeGraph:
    """Minimal stand-in for the compiled graph: records updates + invocations."""

    def __init__(self) -> None:
        self.updates: list[tuple[dict[str, Any], dict[str, Any]]] = []
        self.invocations: list[Any] = []
        self._next: tuple[str, ...] = ()

    def queue_next(self, *names: str) -> None:
        self._next = names

    async def aupdate_state(self, config: dict[str, Any], update: dict[str, Any]) -> None:
        self.updates.append((config, update))

    async def ainvoke(self, payload: Any, config: dict[str, Any]) -> None:
        self.invocations.append((payload, config))

    async def aget_state(self, _config: dict[str, Any]) -> Any:
        class _Snap:
            pass

        s = _Snap()
        s.next = self._next  # type: ignore[attr-defined]
        return s


@pytest.fixture
def fake_graph(monkeypatch: pytest.MonkeyPatch) -> _FakeGraph:
    """Patch ``get_compiled_graph_ctx`` so ``_resume`` operates on our fake."""
    from contextlib import asynccontextmanager

    fake = _FakeGraph()

    @asynccontextmanager
    async def _ctx() -> Any:
        yield fake

    monkeypatch.setattr(cli, "get_compiled_graph_ctx", _ctx)

    # Avoid firing real notifications during the CLI smoke.
    async def _noop_notify(*_a: Any, **_kw: Any) -> None:
        return None

    monkeypatch.setattr(cli, "notify", _noop_notify)
    return fake


@pytest.mark.asyncio
async def test_approve_tests_writes_to_tests_decision_field(fake_graph: _FakeGraph) -> None:
    fake_graph.queue_next("push")  # after approve-tests, run halts at push gate
    rc = await cli._resume(
        "MOB-9",
        "approved",
        None,
        decision_field="human_decision_tests",
        feedback_field="human_feedback_tests",
        resumed_from="test-review gate",
    )
    assert rc == 0
    assert len(fake_graph.updates) == 1
    _config, update = fake_graph.updates[0]
    assert update == {"human_decision_tests": "approved"}


@pytest.mark.asyncio
async def test_reject_tests_propagates_feedback_to_tests_feedback_field(
    fake_graph: _FakeGraph,
) -> None:
    fake_graph.queue_next("review_tests")  # rejection loops back to the same gate
    rc = await cli._resume(
        "MOB-9",
        "rejected",
        "missing edge case for empty",
        decision_field="human_decision_tests",
        feedback_field="human_feedback_tests",
        resumed_from="test-review gate",
    )
    assert rc == 0
    _config, update = fake_graph.updates[0]
    assert update == {
        "human_decision_tests": "rejected",
        "human_feedback_tests": "missing edge case for empty",
    }


@pytest.mark.asyncio
async def test_approve_for_push_still_writes_to_push_decision_field(
    fake_graph: _FakeGraph,
) -> None:
    """Sanity: the old approve/reject path keeps writing to human_decision."""
    fake_graph.queue_next()  # run completes (PR opened)
    await cli._resume("MOB-9", "approved", None)
    _config, update = fake_graph.updates[0]
    assert update == {"human_decision": "approved"}


@pytest.mark.asyncio
async def test_next_pause_label_identifies_test_gate(fake_graph: _FakeGraph) -> None:
    fake_graph.queue_next("review_tests")
    label, body = await cli._next_pause_label(fake_graph, {"configurable": {"thread_id": "x"}})
    assert label == "test-review gate"
    assert "approve-tests" in body


@pytest.mark.asyncio
async def test_next_pause_label_identifies_push_gate(fake_graph: _FakeGraph) -> None:
    fake_graph.queue_next("push")
    label, body = await cli._next_pause_label(fake_graph, {"configurable": {"thread_id": "x"}})
    assert label == "push interrupt"
    assert "approve" in body


@pytest.mark.asyncio
async def test_next_pause_label_completed_run(fake_graph: _FakeGraph) -> None:
    fake_graph.queue_next()  # empty tuple = nothing pending
    label, body = await cli._next_pause_label(fake_graph, {"configurable": {"thread_id": "x"}})
    assert label == "completed"
    assert "completed" in body.lower()
