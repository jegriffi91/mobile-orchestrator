"""Human intervention: terminal node when the harness gives up.

Writes a ``run-summary.json`` artifact capturing the final state (sans the heavy
``messages`` channel) so the engineer can quickly see what failed without resuming the
graph. The worktree is preserved for inspection.
"""

from __future__ import annotations

from typing import Any

from mobile_orchestrator.artifacts import run_dir, write_json_artifact
from mobile_orchestrator.config import get_settings
from mobile_orchestrator.device_pool import release_device
from mobile_orchestrator.logging import get_logger
from mobile_orchestrator.notify import notify
from mobile_orchestrator.state import HarnessState

log = get_logger(__name__)


async def _human_impl(state: HarnessState) -> dict[str, Any]:
    settings = get_settings()
    summary: dict[str, Any] = {
        "jira_issue_id": state.get("jira_issue_id"),
        "category": state.get("category"),
        "iteration_count": state.get("iteration_count", 0),
        "stuck_counter": state.get("stuck_counter", 0),
        "seen_diff_hashes": state.get("seen_diff_hashes", []),
        "error_signature_history": state.get("error_signature_history", []),
        "build_success": state.get("build_success"),
        "test_success": state.get("test_success"),
        "ui_validation_ok": state.get("ui_validation_ok"),
        "repo_root": state.get("repo_root"),
        "build_log_path": state.get("build_log_path"),
        "test_log_path": state.get("test_log_path"),
        "current_diff_path": state.get("current_diff_path"),
        "commit_history": state.get("commit_history", []),
    }
    run_dir(settings.artifact_dir_path, state["thread_id"])
    path = write_json_artifact(
        settings.artifact_dir_path,
        state["thread_id"],
        0,  # summary lives at iter-0/ for easy discovery
        "run-summary.json",
        summary,
    )
    log.info("human_intervention.summary_written", path=str(path))

    # Release the simulator reservation; the worktree is preserved for inspection.
    udid = state.get("device_udid") or ""
    if udid:
        release_device(udid, settings.worktree_root_path)

    reason = _failure_reason(state)
    await notify(
        title=f"{state['jira_issue_id']} — needs help",
        body=f"{reason}. Summary: {path}",
        kind="failure",
    )
    return {}


def _failure_reason(state: HarnessState) -> str:
    """Best-effort summary of why we landed in human_intervention."""
    from mobile_orchestrator.graph import _wall_clock_exceeded

    if state.get("wall_clock_breached") or _wall_clock_exceeded(state):
        return "wall-clock budget exceeded"
    diffs = state.get("seen_diff_hashes", []) or []
    if len(diffs) >= 2 and diffs[-1] == diffs[-2]:
        return "oscillation: duplicate diff produced twice"
    if state.get("stuck_counter", 0) >= 2:
        return "oscillation: identical failure signature repeated"
    if state.get("category") == "non_actionable":
        return "ticket classified as non_actionable"
    return f"iteration budget exhausted ({state.get('iteration_count', 0)})"


async def human_intervention_node(state: HarnessState) -> dict[str, Any]:
    return await _human_impl(state)
