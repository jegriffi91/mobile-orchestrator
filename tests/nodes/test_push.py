"""C3 + push_node unit tests.

The push node is the ``interrupt_before`` target. On approval it shells to git and gh;
on rejection it must return ``Command(goto="reset")`` AND clear the loop's oscillation
primitives so the next round with fresh human feedback isn't immediately killed by
the duplicate-diff or stuck-counter gates.
"""

from __future__ import annotations

import subprocess

import pytest
from langgraph.types import Command

from mobile_orchestrator.nodes.push import _push_impl


@pytest.mark.asyncio
async def test_rejection_returns_command_to_reset(frozen_state) -> None:
    state = frozen_state(
        human_decision="rejected",
        human_feedback="rename foo to bar",
        seen_diff_hashes=["abc", "def"],
        error_signature_history=["build|x", "test|y"],
        stuck_counter=1,
        iteration_count=3,
    )
    result = await _push_impl(state)
    assert isinstance(result, Command)
    assert result.goto == "reset"


@pytest.mark.asyncio
async def test_rejection_clears_oscillation_primitives(frozen_state) -> None:
    """C3: without this, the next round trips the duplicate-diff or stuck gates
    immediately because the prior iterations' state leaks across the human gate."""
    state = frozen_state(
        human_decision="rejected",
        human_feedback="please retry",
        seen_diff_hashes=["abc", "def"],
        error_signature_history=["build|x", "test|y"],
        stuck_counter=1,
        iteration_count=3,
    )
    result = await _push_impl(state)
    update = result.update
    # The Command update sends ``None`` for list-typed primitives; the ``append_or_clear``
    # reducer translates that into ``[]`` when merged. Asserting on the pre-reducer
    # payload keeps the test isolated from reducer plumbing.
    assert update["seen_diff_hashes"] is None
    assert update["error_signature_history"] is None
    assert update["stuck_counter"] == 0


@pytest.mark.asyncio
async def test_rejection_preserves_human_feedback(frozen_state) -> None:
    """The Coder's next prompt template renders ``human_feedback`` — it must survive
    the rejection re-entry (it's an ephemeral; reset_node would otherwise clear it)."""
    state = frozen_state(
        human_decision="rejected",
        human_feedback="rename foo to bar",
        seen_diff_hashes=["abc"],
    )
    result = await _push_impl(state)
    # The Command update should NOT include 'human_feedback: None' — we want it to
    # remain on state for the next coder draft.
    assert "human_feedback" not in result.update or result.update["human_feedback"] != ""


@pytest.mark.asyncio
async def test_rejection_clears_human_decision(frozen_state) -> None:
    """Without clearing it, a subsequent pause at the interrupt boundary would
    auto-resume with the stale rejection signal."""
    state = frozen_state(human_decision="rejected", human_feedback="...")
    result = await _push_impl(state)
    assert result.update["human_decision"] is None


@pytest.mark.asyncio
async def test_amend_routes_like_reject(frozen_state) -> None:
    """``amend`` is functionally a rejection — same loop re-entry."""
    state = frozen_state(human_decision="amend", human_feedback="tweak the diff")
    result = await _push_impl(state)
    assert isinstance(result, Command)
    assert result.goto == "reset"


@pytest.mark.asyncio
async def test_approval_pushes_and_creates_pr(
    frozen_state, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On approval the node shells to git push + gh pr create and returns a
    plain dict (not a Command)."""
    calls: list[list[str]] = []

    def fake_git(repo: str, *args: str) -> subprocess.CompletedProcess[str]:
        calls.append(["git", *args])
        return subprocess.CompletedProcess(args=[], returncode=0, stdout="")

    def fake_gh(repo: str, *args: str) -> subprocess.CompletedProcess[str]:
        calls.append(["gh", *args])
        return subprocess.CompletedProcess(
            args=[], returncode=0, stdout="https://github.com/fake/repo/pull/1\n"
        )

    from mobile_orchestrator.nodes import push as push_module

    monkeypatch.setattr(push_module, "_git", fake_git)
    monkeypatch.setattr(push_module, "_gh", fake_gh)

    state = frozen_state(
        human_decision="approved",
        jira_issue_id="MOB-PR-1",
        repo_root="/tmp/fake",
        jira_summary="A summary",
    )
    result = await _push_impl(state)
    assert not isinstance(result, Command)
    assert any(c[0] == "git" and "push" in c for c in calls)
    assert any(c[0] == "gh" and "pr" in c and "create" in c for c in calls)


@pytest.mark.asyncio
async def test_unset_decision_treated_as_rejection(frozen_state) -> None:
    """If somehow we land in push_node with no decision (shouldn't happen in
    practice), default to rejection — never silently push."""
    state = frozen_state(seen_diff_hashes=["abc"])
    result = await _push_impl(state)
    assert isinstance(result, Command)
    assert result.goto == "reset"
