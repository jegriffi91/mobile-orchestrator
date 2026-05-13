"""Worktree provisioning tests against a real git repo in a tmp dir."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from mobile_orchestrator.worktree import (
    list_orchestrator_worktrees,
    provision_worktree,
    teardown_worktree,
)


def _init_canonical_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    subprocess.run(
        ["git", "-C", str(path), "config", "user.email", "test@example.com"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(path), "config", "user.name", "Test"],
        check=True,
    )
    (path / "README.md").write_text("seed\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(path), "add", "."], check=True)
    subprocess.run(
        ["git", "-C", str(path), "commit", "-q", "-m", "seed"],
        check=True,
    )
    # Worktree-add wants an origin/main; emulate by tagging.
    subprocess.run(
        ["git", "-C", str(path), "branch", "-f", "origin/main"],
        check=True,
    )
    return path


@pytest.fixture
def canonical_repo(tmp_path: Path) -> Path:
    return _init_canonical_repo(tmp_path / "canonical")


def test_provision_and_teardown(canonical_repo: Path, tmp_path: Path) -> None:
    worktrees = tmp_path / "wts"
    wt, dd = provision_worktree(
        canonical_repo=canonical_repo,
        worktree_root=worktrees,
        thread_id="MOB-100",
        base_ref="origin/main",
    )
    assert wt.exists() and dd.exists()
    assert (wt / "README.md").exists()

    teardown_worktree(canonical_repo=canonical_repo, worktree_path=wt, keep=False)
    assert not wt.exists()


def test_provision_is_idempotent_for_resume(canonical_repo: Path, tmp_path: Path) -> None:
    worktrees = tmp_path / "wts"
    wt1, _ = provision_worktree(
        canonical_repo=canonical_repo,
        worktree_root=worktrees,
        thread_id="MOB-200",
    )
    wt2, _ = provision_worktree(
        canonical_repo=canonical_repo,
        worktree_root=worktrees,
        thread_id="MOB-200",
    )
    assert wt1 == wt2


def test_concurrent_thread_ids_get_distinct_trees(canonical_repo: Path, tmp_path: Path) -> None:
    worktrees = tmp_path / "wts"
    wt_a, dd_a = provision_worktree(
        canonical_repo=canonical_repo, worktree_root=worktrees, thread_id="A-1"
    )
    wt_b, dd_b = provision_worktree(
        canonical_repo=canonical_repo, worktree_root=worktrees, thread_id="B-2"
    )
    assert wt_a != wt_b and dd_a != dd_b
    assert wt_a.exists() and wt_b.exists()


def test_teardown_keep_preserves(canonical_repo: Path, tmp_path: Path) -> None:
    worktrees = tmp_path / "wts"
    wt, _ = provision_worktree(
        canonical_repo=canonical_repo, worktree_root=worktrees, thread_id="MOB-KEEP"
    )
    teardown_worktree(canonical_repo=canonical_repo, worktree_path=wt, keep=True)
    assert wt.exists()


def test_list_orchestrator_worktrees(canonical_repo: Path, tmp_path: Path) -> None:
    worktrees = tmp_path / "wts"
    provision_worktree(canonical_repo=canonical_repo, worktree_root=worktrees, thread_id="MOB-L1")
    provision_worktree(canonical_repo=canonical_repo, worktree_root=worktrees, thread_id="MOB-L2")
    listed = list_orchestrator_worktrees(canonical_repo)
    assert len(listed) >= 2
