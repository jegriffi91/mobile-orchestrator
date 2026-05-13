"""C6 + apply_patch_node unit tests.

The node applies a unified diff inside the worktree. On failure the plan promised
up to ``APPLY_MAX_RETRIES`` re-asks of the Coder within the same iteration before
giving up and letting the build/test cycle observe the stuck diff.
"""

from __future__ import annotations

import pytest
from langgraph.types import Command

from mobile_orchestrator.nodes import apply_patch as ap
from mobile_orchestrator.nodes.apply_patch import _apply_patch_impl
from mobile_orchestrator.state import NOCHANGE_SENTINEL


@pytest.mark.asyncio
async def test_nochange_short_circuits(frozen_state) -> None:
    state = frozen_state(current_diff=NOCHANGE_SENTINEL)
    delta = await _apply_patch_impl(state)
    # The NOCHANGE path also clears any pending retry counter (so a retry that
    # ended in NOCHANGE doesn't leak across the loop boundary).
    assert delta == {} or delta == {"_apply_retry_count": 0}


@pytest.mark.asyncio
async def test_missing_diff_path_returns_scratchpad(frozen_state) -> None:
    state = frozen_state(current_diff="some diff", current_diff_path=None)
    delta = await _apply_patch_impl(state)
    assert "scratchpad" in delta
    assert "apply_patch" in delta["scratchpad"]


@pytest.mark.asyncio
async def test_success_returns_empty(frozen_state, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ap, "_git_apply", lambda *a, **k: (True, ""))
    state = frozen_state(current_diff="diff", current_diff_path="/tmp/d.patch")
    delta = await _apply_patch_impl(state)
    assert delta == {} or delta == {"_apply_retry_count": 0}


@pytest.mark.asyncio
async def test_failure_retries_to_coder_on_first_attempt(
    frozen_state, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C6: when git apply fails and we haven't exhausted retries, route back to
    the Coder with the error in scratchpad so it can produce a corrected diff
    within the same iteration."""
    monkeypatch.setattr(ap, "_git_apply", lambda *a, **k: (False, "patch does not apply"))
    state = frozen_state(
        current_diff="diff",
        current_diff_path="/tmp/d.patch",
    )
    delta = await _apply_patch_impl(state)
    assert isinstance(delta, Command)
    assert delta.goto == "coder"
    assert delta.update["_apply_retry_count"] == 1
    assert "patch does not apply" in delta.update["scratchpad"]


@pytest.mark.asyncio
async def test_failure_increments_retry_counter(
    frozen_state, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ap, "_git_apply", lambda *a, **k: (False, "still bad"))
    state = frozen_state(
        current_diff="diff",
        current_diff_path="/tmp/d.patch",
        _apply_retry_count=1,
    )
    delta = await _apply_patch_impl(state)
    assert isinstance(delta, Command)
    assert delta.update["_apply_retry_count"] == 2


@pytest.mark.asyncio
async def test_failure_bails_after_max_retries(
    frozen_state, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After ``APPLY_MAX_RETRIES`` re-asks the node gives up: returns a plain dict
    (no Command) so the loop proceeds to build with the broken state, which then
    fails through the normal failure channel."""
    monkeypatch.setattr(ap, "_git_apply", lambda *a, **k: (False, "no luck"))
    state = frozen_state(
        current_diff="diff",
        current_diff_path="/tmp/d.patch",
        _apply_retry_count=ap.APPLY_MAX_RETRIES,
    )
    delta = await _apply_patch_impl(state)
    assert not isinstance(delta, Command)
    assert "scratchpad" in delta
    assert "after" in delta["scratchpad"].lower() or "retries" in delta["scratchpad"].lower()
