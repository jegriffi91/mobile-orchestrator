"""Intake: fetch JIRA, provision worktree, allocate a simulator.

Sets the persistent state fields (jira_*, acceptance_criteria, platform, repo_root,
derived_data_path, device_udid). Marks the entry point of the harness loop.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mobile_orchestrator.config import get_settings
from mobile_orchestrator.device_pool import reserve_device
from mobile_orchestrator.logging import get_logger, set_thread_id
from mobile_orchestrator.mcp_clients import ToolInvoker
from mobile_orchestrator.nodes._common import get_invoker
from mobile_orchestrator.state import HarnessState

log = get_logger(__name__)


async def _fetch_jira(invoker: ToolInvoker, ticket: str) -> dict[str, Any]:
    """Atlassian MCP fetch. TODO: replace with the real Atlassian tool name once confirmed."""
    return await invoker("atlassian", "getJiraIssue", {"issueIdOrKey": ticket})


async def _allocate_device(
    invoker: ToolInvoker,
    platform: str,
    *,
    pool_root: Path,
) -> str | None:
    """Pick a free iOS simulator UDID and atomically reserve it under ``pool_root``.

    Concurrent intakes against the same canonical pool see distinct UDIDs because
    ``reserve_device`` uses ``O_CREAT | O_EXCL`` to claim each sidecar file.
    """
    result = await invoker(
        "mobile_automator",
        "list_devices",
        {"platform": platform},
    )
    devices = result.get("devices") or result.get("simulators") or []
    for d in devices:
        if d.get("state") not in (None, "shutdown", "Shutdown", "Booted"):
            continue
        udid = d.get("udid") or d.get("identifier")
        if udid is None:
            continue
        udid_str = str(udid)
        if reserve_device(udid_str, pool_root):
            return udid_str
    return None


async def _intake_impl(
    state: HarnessState,
    *,
    invoker: ToolInvoker,
) -> dict[str, Any]:
    ticket = state["jira_issue_id"]
    set_thread_id(ticket)
    log.info("intake.start", ticket=ticket)

    settings = get_settings()

    issue = await _fetch_jira(invoker, ticket)
    summary = issue.get("summary", "")
    description = issue.get("description", "")
    acceptance_criteria: list[str] = issue.get("acceptance_criteria") or []
    platform = (issue.get("platform") or "ios").lower()

    # Provision worktree. Imported lazily so tests that mock intake don't need a real repo.
    from mobile_orchestrator.worktree import provision_worktree

    canonical = Path(settings.canonical_repo_path)
    worktree_path, derived_data_path = provision_worktree(
        canonical_repo=canonical,
        worktree_root=settings.worktree_root_path,
        thread_id=ticket,
    )

    device_udid = (
        await _allocate_device(invoker, platform, pool_root=settings.worktree_root_path) or ""
    )

    log.info(
        "intake.done",
        worktree=str(worktree_path),
        derived_data=str(derived_data_path),
        device_udid=device_udid,
        platform=platform,
    )

    return {
        "jira_summary": summary,
        "jira_description": description,
        "acceptance_criteria": acceptance_criteria,
        "platform": platform,
        "repo_root": str(worktree_path),
        "derived_data_path": str(derived_data_path),
        "device_udid": device_udid,
        "thread_id": ticket,
        "iteration_count": 0,
        "stuck_counter": 0,
    }


async def intake_node(state: HarnessState) -> dict[str, Any]:
    return await _intake_impl(state, invoker=get_invoker())
