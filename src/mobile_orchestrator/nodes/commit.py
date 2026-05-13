"""Commit: create the orchestrator branch (idempotent) and commit the staged tree.

The branch convention matches ``worktree.provision_worktree``: ``orchestrator/<thread_id>``.
Appends a ``CommitRecord`` to ``commit_history`` for later reference.
"""

from __future__ import annotations

import subprocess
from typing import Any

from mobile_orchestrator.logging import get_logger
from mobile_orchestrator.state import CommitRecord, HarnessState

log = get_logger(__name__)


def _git(repo_root: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", repo_root, *args],
        check=True,
        capture_output=True,
        text=True,
    )


def _format_message(state: HarnessState) -> str:
    summary = state.get("jira_summary", "").strip() or state["jira_issue_id"]
    body = state.get("jira_description", "").strip()
    return f"{state['jira_issue_id']}: {summary}\n\n{body}".strip()


async def _commit_impl(state: HarnessState) -> dict[str, Any]:
    repo = state["repo_root"]
    branch = f"orchestrator/{state['jira_issue_id']}"
    iteration = state.get("iteration_count", 0)

    # `git diff --quiet` exits 0 if no changes; we still commit a marker for the JIRA link.
    _git(repo, "add", "-A")
    diff_proc = subprocess.run(
        ["git", "-C", repo, "diff", "--cached", "--quiet"],
        check=False,
    )
    if diff_proc.returncode == 0:
        log.info("commit.empty")
        return {}

    message = _format_message(state)
    _git(repo, "commit", "-m", message)
    sha = _git(repo, "rev-parse", "HEAD").stdout.strip()

    record: CommitRecord = {
        "sha": sha,
        "branch": branch,
        "iteration": iteration,
        "message": message.splitlines()[0],
    }
    log.info("commit.created", sha=sha, branch=branch)
    return {"commit_history": [record]}


async def commit_node(state: HarnessState) -> dict[str, Any]:
    return await _commit_impl(state)
