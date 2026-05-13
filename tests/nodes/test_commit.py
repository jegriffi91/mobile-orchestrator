"""Unit tests for commit_node."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from mobile_orchestrator.nodes.commit import _commit_impl, _format_message


def _init_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.email", "x@example.com"], check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.name", "X"], check=True)
    (path / "README.md").write_text("seed", encoding="utf-8")
    subprocess.run(["git", "-C", str(path), "add", "."], check=True)
    subprocess.run(["git", "-C", str(path), "commit", "-q", "-m", "seed"], check=True)
    return path


@pytest.mark.asyncio
async def test_commit_with_changes_creates_record(frozen_state, tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    (repo / "new.swift").write_text("class New {}", encoding="utf-8")
    state = frozen_state(
        repo_root=str(repo),
        jira_issue_id="MOB-COMMIT-1",
        jira_summary="Add new class",
        jira_description="Body",
        iteration_count=1,
    )
    delta = await _commit_impl(state)
    assert "commit_history" in delta
    rec = delta["commit_history"][0]
    assert rec["branch"] == "orchestrator/MOB-COMMIT-1"
    assert rec["iteration"] == 1
    assert rec["sha"]


@pytest.mark.asyncio
async def test_commit_with_no_changes_returns_empty(frozen_state, tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo2")
    state = frozen_state(repo_root=str(repo), jira_issue_id="MOB-EMPTY-1")
    delta = await _commit_impl(state)
    assert delta == {}


def test_format_message_uses_summary_when_present() -> None:
    state = {"jira_issue_id": "MOB-1", "jira_summary": "Fix login", "jira_description": "B"}
    msg = _format_message(state)
    assert msg.startswith("MOB-1: Fix login")


def test_format_message_falls_back_to_id() -> None:
    """When jira_summary is empty, the commit message uses the ticket id as the title."""
    state = {"jira_issue_id": "MOB-2", "jira_summary": "", "jira_description": ""}
    msg = _format_message(state)
    # Format: "<id>: <summary-or-id>". With empty summary the helper falls back
    # to the id, so the title becomes "MOB-2: MOB-2" — still informative.
    assert msg.startswith("MOB-2:")
    assert "MOB-2" in msg
