"""Apply patch: shell out to ``git apply`` inside the worktree.

Detects and short-circuits cleanly on the ``NOCHANGE`` sentinel. On apply failure,
re-asks the Coder up to ``APPLY_MAX_RETRIES`` times within the same iteration before
giving up and letting the build cycle observe a broken tree — this is the diff-drift
mitigation called out in the plan's Risk #7.

When the diff originated from the Coder (``_diff_origin == "coder"``) and the
test_writer has emitted a ``files_to_modify`` whitelist, the touched files are
validated against the whitelist BEFORE shelling to git. Out-of-scope writes are
treated like an apply failure and bounce the Coder for a redraft.

A v2 follow-up will add AST-level scope checks (extensions to external types,
module globals) via a new MCP tool on iOS-GraphRAG. The orchestrator stays
language-agnostic — Swift parsing belongs in iOS-GraphRAG, not here.
"""

from __future__ import annotations

import re
import subprocess
from typing import Any

from langgraph.types import Command

from mobile_orchestrator.logging import get_logger
from mobile_orchestrator.state import NOCHANGE_SENTINEL, HarnessState

log = get_logger(__name__)

# Number of in-iteration Coder re-asks allowed before giving up. The current
# iteration is not "burned" on these — only build_node increments iteration_count.
APPLY_MAX_RETRIES = 2

# Diff "+++ b/<path>" / "--- a/<path>" headers. /dev/null appears on file create/delete
# and is filtered out — only real paths are validated against the whitelist.
_DIFF_PATH_HEADER = re.compile(r"^[-+]{3} [ab]/(?P<path>.+?)\s*$", re.MULTILINE)


def _git_apply(repo_root: str, diff_path: str) -> tuple[bool, str]:
    proc = subprocess.run(
        ["git", "-C", repo_root, "apply", "--whitespace=nowarn", diff_path],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode == 0, (proc.stderr or proc.stdout or "")


def _diff_touched_files(diff_text: str) -> set[str]:
    """Extract the set of repo-relative paths touched by a unified diff."""
    paths: set[str] = set()
    for m in _DIFF_PATH_HEADER.finditer(diff_text):
        p = m.group("path").strip()
        if p and p != "/dev/null":
            paths.add(p)
    return paths


def _whitelist_violations(diff_text: str, whitelist: list[str]) -> list[str]:
    """Files touched by the diff that are not in the whitelist (sorted, deduped)."""
    allowed = set(whitelist)
    touched = _diff_touched_files(diff_text)
    return sorted(touched - allowed)


async def _apply_patch_impl(state: HarnessState) -> dict[str, Any] | Command[Any]:
    diff = state.get("current_diff") or ""
    if diff == NOCHANGE_SENTINEL:
        log.info("apply_patch.nochange")
        return {"_apply_retry_count": 0}

    diff_path = state.get("current_diff_path")
    repo_root = state.get("repo_root")
    if not diff_path or not repo_root:
        return {"scratchpad": "apply_patch: missing diff_path or repo_root"}

    # Whitelist check: only for Coder-origin diffs, and only when test_writer has
    # actually emitted a whitelist (empty list / unset = no enforcement, preserving
    # backward-compat with runs that bypass test_writer in tests).
    origin = state.get("_diff_origin")
    whitelist = state.get("files_to_modify") or []
    if origin == "coder" and whitelist:
        extras = _whitelist_violations(diff, whitelist)
        if extras:
            retries = state.get("_apply_retry_count") or 0
            if retries < APPLY_MAX_RETRIES:
                log.info(
                    "apply_patch.whitelist_violation",
                    attempt=retries + 1,
                    of=APPLY_MAX_RETRIES,
                    extras=extras,
                    whitelist=whitelist,
                )
                return Command(
                    goto="coder",
                    update={
                        "scratchpad": (
                            f"Out-of-scope edit: {extras}. Constrain your diff to {whitelist}."
                        ),
                        "_apply_retry_count": retries + 1,
                    },
                )
            log.warning(
                "apply_patch.whitelist_violation_after_retries",
                extras=extras,
                retries=retries,
            )
            return {
                "scratchpad": (f"Out-of-scope edits after {APPLY_MAX_RETRIES} retries: {extras}."),
            }

    ok, msg = _git_apply(repo_root, diff_path)
    if ok:
        log.info("apply_patch.ok", origin=origin)
        return {"_apply_retry_count": 0}

    retries = state.get("_apply_retry_count") or 0
    if retries < APPLY_MAX_RETRIES:
        # On test_writer-origin failures, bounce back to test_writer (not coder) so
        # the right model rewrites the test diff. Coder-origin failures stay on the
        # current Coder retry loop.
        retry_target = "test_writer" if origin == "test_writer" else "coder"
        log.info(
            "apply_patch.retry",
            attempt=retries + 1,
            of=APPLY_MAX_RETRIES,
            origin=origin,
            retry_target=retry_target,
            error=msg,
        )
        return Command(
            goto=retry_target,
            update={
                "scratchpad": (
                    f"git apply failed (attempt {retries + 1}/{APPLY_MAX_RETRIES}): {msg}"
                ),
                "_apply_retry_count": retries + 1,
            },
        )

    log.warning("apply_patch.failed_after_retries", error=msg, retries=retries)
    return {
        "scratchpad": f"git apply failed after {APPLY_MAX_RETRIES} retries: {msg}",
    }


async def apply_patch_node(state: HarnessState) -> dict[str, Any] | Command[Any]:
    return await _apply_patch_impl(state)
