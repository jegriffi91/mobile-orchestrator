"""Unit tests for human_intervention_node."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mobile_orchestrator.nodes.human import _human_impl


@pytest.mark.asyncio
async def test_writes_run_summary(frozen_state, temp_artifact_dir: Path) -> None:
    state = frozen_state(
        thread_id="MOB-H-1",
        jira_issue_id="MOB-H-1",
        category="logic",
        iteration_count=4,
        stuck_counter=2,
        seen_diff_hashes=["a", "b", "a"],
        error_signature_history=["build|x", "build|x"],
        build_success=False,
        test_success=False,
        ui_validation_ok=None,
        build_log_path="/tmp/build.log",
    )
    await _human_impl(state)
    summary_path = temp_artifact_dir / "MOB-H-1" / "iter-0" / "run-summary.json"
    assert summary_path.exists()
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["jira_issue_id"] == "MOB-H-1"
    assert summary["stuck_counter"] == 2
    assert summary["seen_diff_hashes"] == ["a", "b", "a"]


@pytest.mark.asyncio
async def test_releases_device_when_set(
    frozen_state, temp_artifact_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When the run held a simulator, human_intervention releases it for the next run."""
    released: list[str] = []

    def fake_release(udid: str, _root: Path) -> None:
        released.append(udid)

    from mobile_orchestrator.nodes import human as human_module

    monkeypatch.setattr(human_module, "release_device", fake_release)
    state = frozen_state(thread_id="MOB-H-2", device_udid="UDID-X")
    await _human_impl(state)
    assert released == ["UDID-X"]


@pytest.mark.asyncio
async def test_skip_release_when_no_device(
    frozen_state, temp_artifact_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    released: list[str] = []
    from mobile_orchestrator.nodes import human as human_module

    monkeypatch.setattr(human_module, "release_device", lambda u, r: released.append(u))
    state = frozen_state(thread_id="MOB-H-3", device_udid="")
    await _human_impl(state)
    assert released == []
