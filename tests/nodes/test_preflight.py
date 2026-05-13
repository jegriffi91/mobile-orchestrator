"""Preflight CI stub: shells to ``$PREFLIGHT_CI_CMD`` inside the worktree before push.

The actual CI command is team-specific (SwiftLint, xcodebuild test, custom Makefile
target — whatever your team runs in real CI). This node just provides the seam.
No env set → noop. Non-zero exit → route to human_intervention.
"""

from __future__ import annotations

import subprocess

import pytest
from langgraph.types import Command

from mobile_orchestrator.nodes import preflight as preflight_module
from mobile_orchestrator.nodes.preflight import _preflight_impl


@pytest.mark.asyncio
async def test_preflight_noops_when_env_unset(
    frozen_state, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PREFLIGHT_CI_CMD", raising=False)
    state = frozen_state(repo_root="/tmp/anywhere")
    result = await _preflight_impl(state)
    assert result == {} or result is None  # treats as a noop


@pytest.mark.asyncio
async def test_preflight_passes_through_on_zero_exit(
    frozen_state, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PREFLIGHT_CI_CMD", "echo ci-passed")
    monkeypatch.setattr(
        preflight_module,
        "_run_preflight",
        lambda _cmd, _cwd: subprocess.CompletedProcess(args=[], returncode=0, stdout="ok"),
    )
    state = frozen_state(repo_root="/tmp/anywhere")
    result = await _preflight_impl(state)
    assert result == {}


@pytest.mark.asyncio
async def test_preflight_routes_to_human_on_nonzero_exit(
    frozen_state, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PREFLIGHT_CI_CMD", "false")
    monkeypatch.setattr(
        preflight_module,
        "_run_preflight",
        lambda _cmd, _cwd: subprocess.CompletedProcess(
            args=[],
            returncode=1,
            stdout="lint failed: foo.swift:1\n",
            stderr="",
        ),
    )
    state = frozen_state(repo_root="/tmp/anywhere")
    result = await _preflight_impl(state)
    assert isinstance(result, Command)
    assert result.goto == "human_intervention"
    assert "preflight" in result.update["scratchpad"].lower()
    assert "lint failed" in result.update["scratchpad"]
