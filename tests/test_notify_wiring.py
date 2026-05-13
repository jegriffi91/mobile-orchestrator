"""Verify the three trigger sites fire notify with appropriate kinds.

- ``push_node`` on successful PR open  → kind="success"
- ``human_intervention_node`` (any failure path) → kind="failure"
- ``__main__._run`` after ainvoke pauses at interrupt → kind="pause"
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from mobile_orchestrator import notify as notify_module


class _Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []

    async def __call__(self, title: str, body: str, kind: str) -> None:
        self.calls.append((title, body, kind))


@pytest.fixture
def recorded_notify(monkeypatch: pytest.MonkeyPatch) -> _Recorder:
    rec = _Recorder()
    monkeypatch.setattr(notify_module, "_notifier", rec)
    return rec


@pytest.mark.asyncio
async def test_push_success_fires_success_notification(
    frozen_state, monkeypatch: pytest.MonkeyPatch, recorded_notify: _Recorder
) -> None:
    from mobile_orchestrator.nodes import push as push_module
    from mobile_orchestrator.nodes.push import _push_impl

    monkeypatch.setattr(
        push_module,
        "_git",
        lambda *_a, **_kw: subprocess.CompletedProcess(args=[], returncode=0, stdout=""),
    )
    monkeypatch.setattr(
        push_module,
        "_gh",
        lambda *_a, **_kw: subprocess.CompletedProcess(
            args=[], returncode=0, stdout="https://github.com/fake/repo/pull/42\n"
        ),
    )
    state = frozen_state(
        human_decision="approved",
        jira_issue_id="MOB-NOTIFY-OK",
        repo_root="/tmp/fake",
        jira_summary="A summary",
    )
    await _push_impl(state)
    assert any(k == "success" for _, _, k in recorded_notify.calls)
    titles = [t for t, _, _ in recorded_notify.calls]
    assert any("MOB-NOTIFY-OK" in t for t in titles)


@pytest.mark.asyncio
async def test_human_intervention_fires_failure_notification(
    frozen_state, temp_artifact_dir: Path, recorded_notify: _Recorder
) -> None:
    from mobile_orchestrator.nodes.human import _human_impl

    state = frozen_state(
        thread_id="MOB-NOTIFY-FAIL",
        jira_issue_id="MOB-NOTIFY-FAIL",
        category="logic",
        iteration_count=5,
        stuck_counter=2,
    )
    await _human_impl(state)
    kinds = [k for _, _, k in recorded_notify.calls]
    assert "failure" in kinds


@pytest.mark.asyncio
async def test_push_rejection_does_not_fire_success(
    frozen_state, recorded_notify: _Recorder
) -> None:
    """Rejection re-enters the loop; success notification must NOT fire."""
    from mobile_orchestrator.nodes.push import _push_impl

    state = frozen_state(human_decision="rejected", human_feedback="...", jira_issue_id="MOB-X")
    await _push_impl(state)
    kinds = [k for _, _, k in recorded_notify.calls]
    assert "success" not in kinds


@pytest.mark.asyncio
async def test_main_run_fires_pause_notification(
    monkeypatch: pytest.MonkeyPatch, recorded_notify: _Recorder, tmp_path: Path
) -> None:
    """After ``ainvoke`` returns (paused at the push interrupt), _run fires pause."""
    from mobile_orchestrator import __main__ as main_module

    monkeypatch.setenv("ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("CANONICAL_REPO_PATH", str(tmp_path / "canonical"))
    from mobile_orchestrator.config import get_settings

    get_settings.cache_clear()

    class _FakeGraph:
        async def ainvoke(self, _payload: Any, _config: Any) -> None:
            return None

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def fake_ctx():
        yield _FakeGraph()

    monkeypatch.setattr(main_module, "get_compiled_graph_ctx", fake_ctx)
    await main_module._run("MOB-PAUSE-1", None)
    kinds = [k for _, _, k in recorded_notify.calls]
    assert "pause" in kinds
