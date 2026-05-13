"""Whitelist-enforcement tests for apply_patch.

A diff originating from the Coder (``_diff_origin="coder"``) must touch only files
listed in ``files_to_modify`` (the whitelist emitted by test_writer). Test-writer
diffs are exempt — the test_writer authored the whitelist and is allowed to put
new tests anywhere.
"""

from __future__ import annotations

import pytest
from langgraph.types import Command

from mobile_orchestrator.nodes import apply_patch as ap
from mobile_orchestrator.nodes.apply_patch import (
    _apply_patch_impl,
    _diff_touched_files,
    _whitelist_violations,
)

# ---- Parser smoke ---------------------------------------------------------------------------


def test_diff_touched_files_extracts_both_sides() -> None:
    diff = (
        "--- a/App/Foo.swift\n"
        "+++ b/App/Foo.swift\n"
        "@@ -1 +1 @@\n"
        "-old\n"
        "+new\n"
        "--- a/App/Bar.swift\n"
        "+++ b/App/Bar.swift\n"
    )
    assert _diff_touched_files(diff) == {"App/Foo.swift", "App/Bar.swift"}


def test_diff_touched_files_ignores_dev_null() -> None:
    diff = "--- /dev/null\n+++ b/App/NewFile.swift\n@@ -0,0 +1,3 @@\n+import Foundation\n"
    assert _diff_touched_files(diff) == {"App/NewFile.swift"}


def test_whitelist_violations_sorted_and_unique() -> None:
    diff = (
        "+++ b/App/Foo.swift\n"
        "+++ b/App/Out.swift\n"
        "+++ b/App/Naughty.swift\n"
        "+++ b/App/Foo.swift\n"  # duplicate
    )
    violations = _whitelist_violations(diff, whitelist=["App/Foo.swift"])
    assert violations == ["App/Naughty.swift", "App/Out.swift"]


# ---- Node behavior --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_coder_diff_within_whitelist_proceeds(
    frozen_state, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ap, "_git_apply", lambda *a, **k: (True, ""))
    state = frozen_state(
        current_diff="--- a/App/Foo.swift\n+++ b/App/Foo.swift\n@@ -1 +1 @@\n-x\n+y\n",
        current_diff_path="/tmp/d.patch",
        files_to_modify=["App/Foo.swift"],
        _diff_origin="coder",
    )
    delta = await _apply_patch_impl(state)
    assert not isinstance(delta, Command)
    assert delta.get("_apply_retry_count") == 0


@pytest.mark.asyncio
async def test_coder_out_of_scope_diff_bounces_back_with_scratchpad(
    frozen_state, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Out-of-scope touched file → Command(goto="coder") with scratchpad guidance,
    consuming one retry slot. git apply is never called."""
    called: list[bool] = []
    monkeypatch.setattr(ap, "_git_apply", lambda *a, **k: (called.append(True), (True, ""))[1])
    state = frozen_state(
        current_diff="+++ b/App/Naughty.swift\n",
        current_diff_path="/tmp/d.patch",
        files_to_modify=["App/Foo.swift"],
        _diff_origin="coder",
    )
    delta = await _apply_patch_impl(state)
    assert called == []  # git apply was bypassed
    assert isinstance(delta, Command)
    assert delta.goto == "coder"
    assert delta.update["_apply_retry_count"] == 1
    assert "App/Naughty.swift" in delta.update["scratchpad"]
    assert "App/Foo.swift" in delta.update["scratchpad"]


@pytest.mark.asyncio
async def test_test_writer_diff_skips_whitelist_check(
    frozen_state, monkeypatch: pytest.MonkeyPatch
) -> None:
    """test_writer-origin diffs are NEVER whitelist-checked. The test_writer wrote
    the whitelist; it should be allowed to put new tests anywhere it likes."""
    monkeypatch.setattr(ap, "_git_apply", lambda *a, **k: (True, ""))
    state = frozen_state(
        current_diff="+++ b/Tests/SomethingNewTests.swift\n",
        current_diff_path="/tmp/d.patch",
        files_to_modify=["App/Foo.swift"],  # impl whitelist, NOT the test path
        _diff_origin="test_writer",
    )
    delta = await _apply_patch_impl(state)
    assert not isinstance(delta, Command)
    assert delta.get("_apply_retry_count") == 0


@pytest.mark.asyncio
async def test_empty_whitelist_disables_enforcement(
    frozen_state, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No whitelist set (e.g. test_writer emitted []) → no enforcement.

    Preserves backward-compat with runs that bypass test_writer entirely in tests.
    """
    monkeypatch.setattr(ap, "_git_apply", lambda *a, **k: (True, ""))
    state = frozen_state(
        current_diff="+++ b/anywhere.swift\n",
        current_diff_path="/tmp/d.patch",
        files_to_modify=[],
        _diff_origin="coder",
    )
    delta = await _apply_patch_impl(state)
    assert not isinstance(delta, Command)


@pytest.mark.asyncio
async def test_whitelist_violation_after_max_retries_gives_up(
    frozen_state, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = frozen_state(
        current_diff="+++ b/out.swift\n",
        current_diff_path="/tmp/d.patch",
        files_to_modify=["allowed.swift"],
        _diff_origin="coder",
        _apply_retry_count=ap.APPLY_MAX_RETRIES,
    )
    delta = await _apply_patch_impl(state)
    assert not isinstance(delta, Command)
    assert "Out-of-scope" in delta["scratchpad"]


@pytest.mark.asyncio
async def test_test_writer_apply_failure_bounces_to_test_writer(
    frozen_state, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failing git-apply on a test_writer diff should retry through the test_writer
    (not the coder) — only the originating model knows how to fix its own diff.
    """
    monkeypatch.setattr(ap, "_git_apply", lambda *a, **k: (False, "no luck"))
    state = frozen_state(
        current_diff="+++ b/Tests/Foo.swift\n",
        current_diff_path="/tmp/d.patch",
        _diff_origin="test_writer",
    )
    delta = await _apply_patch_impl(state)
    assert isinstance(delta, Command)
    assert delta.goto == "test_writer"
