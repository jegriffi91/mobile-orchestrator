"""Integration test for C1: build_node oscillation primitive correctness.

The original implementation collapsed every build failure to the literal string
``"build-error"``, so two consecutive build failures of completely different causes
tripped ``stuck_counter`` after just 2 iterations. After C1, build failures are
fingerprinted from their stderr, so distinct failures don't increment the counter.
"""

from __future__ import annotations

import pytest

from mobile_orchestrator.nodes.build import _build_impl


def _build_responses(output: str) -> dict:
    return {
        ("mobile_automator", "start_build"): [{"taskId": "T-X"}],
        ("mobile_automator", "poll_task_status"): [{"status": "done"}],
        ("mobile_automator", "get_task_result"): [{"passed": False, "output": output}],
    }


@pytest.mark.asyncio
async def test_two_different_build_errors_do_not_increment_stuck_counter(
    frozen_state, fake_invoker, temp_artifact_dir
) -> None:
    fake_invoker.responses = _build_responses("foo.swift:42:1: error: Cannot find 'foo' in scope\n")
    state = frozen_state(error_signature_history=[], stuck_counter=0)
    delta1 = await _build_impl(state, invoker=fake_invoker)
    assert delta1["stuck_counter"] == 0
    assert len(delta1["error_signature_history"]) == 1

    fake_invoker.responses = _build_responses("bar.swift:88:1: error: Type 'X' has no member 'y'\n")
    state2 = frozen_state(
        error_signature_history=delta1["error_signature_history"],
        stuck_counter=delta1["stuck_counter"],
        iteration_count=delta1["iteration_count"],
    )
    delta2 = await _build_impl(state2, invoker=fake_invoker)
    assert delta2["stuck_counter"] == 0, "different build errors must NOT increment stuck_counter"


@pytest.mark.asyncio
async def test_identical_build_errors_increment_stuck_counter(
    frozen_state, fake_invoker, temp_artifact_dir
) -> None:
    output = "foo.swift:42:1: error: Cannot find 'foo' in scope\n"
    fake_invoker.responses = _build_responses(output)
    state = frozen_state(error_signature_history=[], stuck_counter=0)
    d1 = await _build_impl(state, invoker=fake_invoker)
    assert d1["stuck_counter"] == 0

    fake_invoker.responses = _build_responses(output)
    state2 = frozen_state(
        error_signature_history=d1["error_signature_history"],
        stuck_counter=d1["stuck_counter"],
        iteration_count=d1["iteration_count"],
    )
    d2 = await _build_impl(state2, invoker=fake_invoker)
    assert d2["stuck_counter"] == 1, "same build error twice → stuck_counter increments"


@pytest.mark.asyncio
async def test_build_signature_carries_build_namespace(
    frozen_state, fake_invoker, temp_artifact_dir
) -> None:
    fake_invoker.responses = _build_responses("foo.swift:1:1: error: anything\n")
    state = frozen_state(error_signature_history=[], stuck_counter=0)
    delta = await _build_impl(state, invoker=fake_invoker)
    assert delta["error_signature_history"][0].startswith("build|"), (
        "build failures must be namespaced so they never alias test failures"
    )
