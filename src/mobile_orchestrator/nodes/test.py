"""Test: run unit tests (and an optional feature test for UI tickets).

Maps mobile-automator's ``RunUnitTestsOutputSchema`` directly into our ``TestFailure``
shape: ``{name, message, file, line}``. Updates the oscillation primitives just like the
build node.
"""

from __future__ import annotations

from typing import Any

from mobile_orchestrator.artifacts import write_artifact
from mobile_orchestrator.config import get_settings
from mobile_orchestrator.logging import get_logger
from mobile_orchestrator.mcp_clients import ToolInvoker
from mobile_orchestrator.nodes._common import (
    failure_signature,
    get_invoker,
    updated_stuck_counter,
)
from mobile_orchestrator.state import HarnessState, TestFailure

log = get_logger(__name__)


def _normalize_failures(raw_failures: list[dict[str, Any]]) -> list[TestFailure]:
    out: list[TestFailure] = []
    for f in raw_failures:
        item: TestFailure = {"name": f.get("name", "?")}
        if "message" in f:
            item["message"] = f["message"]
        if "file" in f:
            item["file"] = f["file"]
        if "line" in f:
            item["line"] = int(f["line"])
        out.append(item)
    return out


async def _test_impl(
    state: HarnessState,
    *,
    invoker: ToolInvoker,
) -> dict[str, Any]:
    if not state.get("build_success"):
        # Skip tests if build failed — keep state coherent.
        return {"test_success": False}

    settings = get_settings()
    iteration = state.get("iteration_count", 0)

    args: dict[str, Any] = {
        "platform": state.get("platform", "ios"),
        "scheme": settings.ios_scheme or None,
        "configuration": settings.ios_configuration,
    }
    if settings.ios_workspace_relative:
        args["workspacePath"] = f"{state['repo_root']}/{settings.ios_workspace_relative}"
    else:
        args["projectPath"] = state["repo_root"]
    args = {k: v for k, v in args.items() if v is not None}

    result = await invoker("mobile_automator", "run_unit_tests", args)
    passed = bool(result.get("passed"))
    failures = _normalize_failures(result.get("failures", []) or [])

    log_path = write_artifact(
        settings.artifact_dir_path,
        state["thread_id"],
        iteration,
        "test.log",
        str(result.get("output", "")),
    )

    base: dict[str, Any] = {
        "test_success": passed,
        "last_failures": failures,
        "test_log_path": str(log_path),
    }

    if not passed:
        sig = failure_signature(failures)
        base["error_signature_history"] = [sig]
        base["stuck_counter"] = updated_stuck_counter(state, sig)
        log.warning("test.failed", iteration=iteration, signature=sig, n_failures=len(failures))
    else:
        log.info("test.passed", iteration=iteration)

    return base


async def test_node(state: HarnessState) -> dict[str, Any]:
    return await _test_impl(state, invoker=get_invoker())
