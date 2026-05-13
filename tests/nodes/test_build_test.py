"""Unit tests for build_node + test_node — oscillation primitive maintenance.

Validates the stuck_counter increment / reset rules and error_signature_history append
semantics. The MCP tool layer is faked via ``FakeInvoker``.
"""

from __future__ import annotations

import pytest

from mobile_orchestrator.nodes.build import _build_impl
from mobile_orchestrator.nodes.test import _test_impl


@pytest.mark.asyncio
async def test_build_success_records_path(frozen_state, fake_invoker, temp_artifact_dir) -> None:
    fake_invoker.responses = {
        ("mobile_automator", "start_build"): [{"taskId": "T-1"}],
        ("mobile_automator", "poll_task_status"): [{"status": "done"}],
        ("mobile_automator", "get_task_result"): [{"passed": True, "output": "Build Succeeded\n"}],
    }
    state = frozen_state(iteration_count=0)
    delta = await _build_impl(state, invoker=fake_invoker)
    assert delta["build_success"] is True
    assert delta["last_failures"] == []
    assert delta["iteration_count"] == 1
    assert "build_log_path" in delta


@pytest.mark.asyncio
async def test_test_failure_increments_stuck_counter_on_repeat(
    frozen_state, fake_invoker, temp_artifact_dir
) -> None:
    payload = {
        "passed": False,
        "failures": [{"name": "T.testA", "file": "T.swift", "line": 12, "message": "boom"}],
        "output": "FAIL\n",
    }
    fake_invoker.responses = {("mobile_automator", "run_unit_tests"): [payload]}

    # Test failures are namespaced under the "test|" prefix so a build error and a
    # test error of the same shape never alias each other on the stuck_counter.
    prior_sig = "test|T.swift:12:T.testA"
    state = frozen_state(
        iteration_count=1,
        build_success=True,
        error_signature_history=[prior_sig],
        stuck_counter=0,
    )
    delta = await _test_impl(state, invoker=fake_invoker)
    assert delta["test_success"] is False
    assert delta["stuck_counter"] == 1  # repeat of prior signature → increment
    assert delta["error_signature_history"] == [prior_sig]


@pytest.mark.asyncio
async def test_test_failure_resets_stuck_counter_on_new_signature(
    frozen_state, fake_invoker, temp_artifact_dir
) -> None:
    payload = {
        "passed": False,
        "failures": [{"name": "T.testB", "file": "T.swift", "line": 33, "message": "different"}],
        "output": "FAIL\n",
    }
    fake_invoker.responses = {("mobile_automator", "run_unit_tests"): [payload]}

    state = frozen_state(
        iteration_count=1,
        build_success=True,
        error_signature_history=["test|T.swift:12:T.testA"],
        stuck_counter=2,
    )
    delta = await _test_impl(state, invoker=fake_invoker)
    assert delta["stuck_counter"] == 0  # new signature resets


@pytest.mark.asyncio
async def test_test_skipped_when_build_failed(frozen_state, fake_invoker) -> None:
    state = frozen_state(build_success=False)
    delta = await _test_impl(state, invoker=fake_invoker)
    assert delta == {"test_success": False}
    assert fake_invoker.calls == []
