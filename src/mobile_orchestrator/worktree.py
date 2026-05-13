"""Per-run git worktree provisioning.

Each harness run gets an isolated working tree off the canonical iOS repo, plus an
isolated DerivedData directory. This converts Mac-host concurrency from a serialization
constraint into a parallelism feature — multiple tickets can run side by side.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


def _git(canonical: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(canonical), *args],
        check=True,
        capture_output=True,
        text=True,
    )


def provision_worktree(
    *,
    canonical_repo: Path,
    worktree_root: Path,
    thread_id: str,
    base_ref: str = "origin/main",
) -> tuple[Path, Path]:
    """Create a worktree + DerivedData directory for ``thread_id``.

    Returns ``(worktree_path, derived_data_path)``. The branch name follows the
    convention ``orchestrator/<thread_id>``; if it already exists (resuming a run), the
    existing worktree is reused.
    """
    worktree_path = (worktree_root / thread_id).resolve()
    derived_data_path = worktree_path / ".derived-data"
    branch = f"orchestrator/{thread_id}"

    if worktree_path.exists():
        # Resume case: worktree already provisioned.
        derived_data_path.mkdir(parents=True, exist_ok=True)
        return worktree_path, derived_data_path

    worktree_root.mkdir(parents=True, exist_ok=True)

    # `git worktree add -B <branch> <path> <ref>` is idempotent on branch existence.
    _git(
        canonical_repo,
        "worktree",
        "add",
        "-B",
        branch,
        str(worktree_path),
        base_ref,
    )

    derived_data_path.mkdir(parents=True, exist_ok=True)
    return worktree_path, derived_data_path


def teardown_worktree(
    *,
    canonical_repo: Path,
    worktree_path: Path,
    keep: bool,
) -> None:
    """Remove the worktree.

    When ``keep=True`` (e.g. ``give_up`` terminus), the worktree is preserved on disk so
    the engineer can inspect it. The branch is left in place either way; the engineer
    can prune via ``git branch -D orchestrator/<id>``.
    """
    if keep or not worktree_path.exists():
        return
    _git(canonical_repo, "worktree", "remove", "--force", str(worktree_path))
    # `git worktree remove` deletes the directory; DerivedData is inside, so it's gone too.
    # Belt-and-braces: explicitly drop if the dir somehow survived.
    if worktree_path.exists():
        shutil.rmtree(worktree_path, ignore_errors=True)


def list_orchestrator_worktrees(canonical_repo: Path) -> list[Path]:
    """Return paths of all worktrees named ``orchestrator/*`` (for cleanup CLI)."""
    proc = _git(canonical_repo, "worktree", "list", "--porcelain")
    paths: list[Path] = []
    current_path: Path | None = None
    for line in proc.stdout.splitlines():
        if line.startswith("worktree "):
            current_path = Path(line[len("worktree ") :])
        elif line.startswith("branch ") and current_path is not None:
            branch = line[len("branch ") :]
            if "orchestrator/" in branch:
                paths.append(current_path)
            current_path = None
    return paths
