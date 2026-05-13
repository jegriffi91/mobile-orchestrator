"""Build: start an iOS build via mobile-automator and poll until terminal.

Increments ``iteration_count``. On failure, appends a canonical signature to
``error_signature_history`` and updates ``stuck_counter`` (incr if same as previous, reset
to 0 otherwise). Real build logs are written to disk via ``artifacts``; state holds only
the path.
"""

from __future__ import annotations

import asyncio
from typing import Any

from mobile_orchestrator.artifacts import write_artifact
from mobile_orchestrator.config import get_settings
from mobile_orchestrator.logging import get_logger
from mobile_orchestrator.mcp_clients import ToolInvoker
from mobile_orchestrator.nodes._common import (
    build_failure_signature,
    get_invoker,
    updated_stuck_counter,
)
from mobile_orchestrator.state import HarnessState

log = get_logger(__name__)

POLL_INTERVAL_S = 3.0
MAX_POLL_SECONDS = 1200  # 20 minutes; safety bound, mobile-automator has its own timeout


async def _poll_until_done(invoker: ToolInvoker, task_id: str) -> dict[str, Any]:
    elapsed = 0.0
    while elapsed <= MAX_POLL_SECONDS:
        status = await invoker(
            "mobile_automator",
            "poll_task_status",
            {"taskId": task_id},
        )
        if status.get("status") in {"done", "failed", "cancelled"}:
            return await invoker(
                "mobile_automator",
                "get_task_result",
                {"taskId": task_id},
            )
        await asyncio.sleep(POLL_INTERVAL_S)
        elapsed += POLL_INTERVAL_S
    return {"passed": False, "output": "build timed out client-side"}


async def _build_impl(
    state: HarnessState,
    *,
    invoker: ToolInvoker,
) -> dict[str, Any]:
    settings = get_settings()
    platform = state.get("platform", "ios")

    # S7: fail loud when required config is missing for the chosen platform. The
    # original implementation silently dropped the empty ``scheme`` and let
    # xcodebuild emit an obscure error deep in the truncated build log.
    if platform == "ios" and not settings.ios_scheme:
        msg = (
            "IOS_SCHEME is required for iOS builds but is empty. "
            "Set IOS_SCHEME in .env to the Xcode scheme name."
        )
        raise ValueError(msg)

    iteration = state.get("iteration_count", 0) + 1

    args: dict[str, Any] = {
        "platform": platform,
        "scheme": settings.ios_scheme or None,
        "configuration": settings.ios_configuration,
        "derivedDataPath": state.get("derived_data_path"),
    }
    if settings.ios_workspace_relative:
        args["workspacePath"] = f"{state['repo_root']}/{settings.ios_workspace_relative}"
    else:
        args["projectPath"] = state["repo_root"]
    args = {k: v for k, v in args.items() if v is not None}

    started = await invoker("mobile_automator", "start_build", args)
    task_id = started.get("taskId")
    if not task_id:
        # Build failed to even start.
        return _failure_result(state, iteration, "build-start-failure")

    result = await _poll_until_done(invoker, task_id)
    passed = bool(result.get("passed"))

    log_path = write_artifact(
        settings.artifact_dir_path,
        state["thread_id"],
        iteration,
        "build.log",
        str(result.get("output", "")),
    )

    if passed:
        log.info("build.passed", iteration=iteration)
        return {
            "build_success": True,
            "last_failures": [],
            "build_log_path": str(log_path),
            "iteration_count": iteration,
        }

    sig = build_failure_signature(str(result.get("output", "")))
    stuck = updated_stuck_counter(state, sig)
    log.warning("build.failed", iteration=iteration, signature=sig)
    return {
        "build_success": False,
        "last_failures": [],
        "build_log_path": str(log_path),
        "iteration_count": iteration,
        "error_signature_history": [sig],
        "stuck_counter": stuck,
    }


def _failure_result(state: HarnessState, iteration: int, signature: str) -> dict[str, Any]:
    # Wrapper for early-exit cases (e.g. start_build returned no taskId).
    namespaced = signature if signature.startswith(("build|", "test|")) else f"build|{signature}"
    stuck = updated_stuck_counter(state, namespaced)
    return {
        "build_success": False,
        "last_failures": [],
        "iteration_count": iteration,
        "error_signature_history": [namespaced],
        "stuck_counter": stuck,
    }


async def build_node(state: HarnessState) -> dict[str, Any]:
    return await _build_impl(state, invoker=get_invoker())
