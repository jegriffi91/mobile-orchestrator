"""Pre-flight CI checks: run the team's local-CI command before push.

The command is whatever your team's real CI does locally — SwiftLint, xcodebuild
test, a Makefile target, a custom script. Configure with ``PREFLIGHT_CI_CMD``.
Unset → the node skips silently (so the orchestrator works without preflight
configured).

Failures route to ``human_intervention`` instead of looping back through the
Coder — preflight catches lint/style/coverage issues that aren't the Coder's
fault to fix (it's already happy with the change).
"""

from __future__ import annotations

import os
import subprocess
from typing import Any

from langgraph.types import Command

from mobile_orchestrator.logging import get_logger
from mobile_orchestrator.state import HarnessState

log = get_logger(__name__)

_OUTPUT_TAIL_CHARS = 2000


def _run_preflight(cmd: str, cwd: str) -> subprocess.CompletedProcess[str]:
    """Shell to ``cmd`` in ``cwd``. Captures stdout/stderr together as text."""
    return subprocess.run(
        cmd,
        shell=True,
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )


async def _preflight_impl(state: HarnessState) -> dict[str, Any] | Command[Any]:
    cmd = (os.getenv("PREFLIGHT_CI_CMD") or "").strip()
    if not cmd:
        log.info("preflight.skipped", reason="PREFLIGHT_CI_CMD not set")
        return {}

    repo = state.get("repo_root") or os.getcwd()
    log.info("preflight.start", cmd=cmd, cwd=repo)
    result = _run_preflight(cmd, repo)

    if result.returncode == 0:
        log.info("preflight.passed")
        return {}

    output = (result.stdout or "") + (result.stderr or "")
    tail = output[-_OUTPUT_TAIL_CHARS:]
    log.warning("preflight.failed", returncode=result.returncode)
    return Command(
        goto="human_intervention",
        update={
            "scratchpad": (
                f"preflight CI failed (exit {result.returncode}). "
                f"Command: {cmd}\n\nTail of output:\n{tail}"
            ),
        },
    )


async def preflight_node(state: HarnessState) -> dict[str, Any] | Command[Any]:
    return await _preflight_impl(state)
