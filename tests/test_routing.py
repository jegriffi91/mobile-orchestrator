"""Routing tests — exhaustive cases for every conditional edge function.

Validates:

- ``route_by_category`` — every category lands at the right downstream node.
- ``maybe_figma`` — UI tickets see Figma; others skip.
- ``after_apply_patch`` — docs skips build/test; others run it.
- ``route_after_test`` — the success / retry / give-up matrix, including oscillation
  gates (duplicate diff, stuck threshold, iteration budget).
- ``route_after_ui_validation`` — same gating, with the success target being commit.
"""

from __future__ import annotations

import pytest

from mobile_orchestrator.graph import (
    after_apply_patch,
    maybe_figma,
    route_after_test,
    route_after_ui_validation,
    route_by_category,
)

# ---- route_by_category --------------------------------------------------------------------


@pytest.mark.parametrize(
    "category, expected",
    [
        ("docs", "ast_context"),
        ("logic", "ast_context"),
        ("networking", "ast_context"),
        ("ui", "ast_context"),
        ("unknown", "ast_context"),
        ("non_actionable", "human_intervention"),
    ],
)
def test_route_by_category(frozen_state, category, expected) -> None:
    assert route_by_category(frozen_state(category=category)) == expected


# ---- maybe_figma --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "category, expected",
    [
        ("ui", "figma_context"),
        ("logic", "test_writer"),
        ("networking", "test_writer"),
        ("docs", "reset"),
        ("unknown", "test_writer"),
    ],
)
def test_maybe_figma(frozen_state, category, expected) -> None:
    assert maybe_figma(frozen_state(category=category)) == expected


# ---- after_apply_patch --------------------------------------------------------------------


@pytest.mark.parametrize(
    "category, expected",
    [
        ("docs", "commit"),
        ("logic", "build"),
        ("networking", "build"),
        ("ui", "build"),
        ("unknown", "build"),
    ],
)
def test_after_apply_patch(frozen_state, category, expected) -> None:
    assert after_apply_patch(frozen_state(category=category)) == expected


# ---- route_after_test --------------------------------------------------------------------


def test_test_success_logic_goes_to_commit(frozen_state) -> None:
    state = frozen_state(category="logic", build_success=True, test_success=True)
    assert route_after_test(state) == "commit"


def test_test_success_ui_goes_to_ui_validation(frozen_state) -> None:
    state = frozen_state(category="ui", build_success=True, test_success=True)
    assert route_after_test(state) == "ui_validation"


def test_test_failure_below_budget_retries(frozen_state) -> None:
    state = frozen_state(
        category="logic",
        build_success=True,
        test_success=False,
        iteration_count=1,
        seen_diff_hashes=["a"],
        stuck_counter=0,
    )
    assert route_after_test(state) == "reset"


def test_test_failure_at_budget_gives_up(frozen_state) -> None:
    state = frozen_state(
        category="logic",
        build_success=True,
        test_success=False,
        iteration_count=5,
        seen_diff_hashes=["a", "b", "c", "d", "e"],
        stuck_counter=0,
    )
    assert route_after_test(state) == "human_intervention"


def test_test_failure_duplicate_diff_gives_up(frozen_state) -> None:
    state = frozen_state(
        category="logic",
        build_success=True,
        test_success=False,
        iteration_count=2,
        seen_diff_hashes=["same", "same"],
        stuck_counter=0,
    )
    assert route_after_test(state) == "human_intervention"


def test_test_failure_stuck_threshold_gives_up(frozen_state) -> None:
    state = frozen_state(
        category="logic",
        build_success=True,
        test_success=False,
        iteration_count=2,
        seen_diff_hashes=["a", "b"],
        stuck_counter=2,
    )
    assert route_after_test(state) == "human_intervention"


def test_build_failure_retries(frozen_state) -> None:
    state = frozen_state(
        category="logic",
        build_success=False,
        test_success=False,
        iteration_count=1,
        seen_diff_hashes=["a"],
        stuck_counter=0,
    )
    assert route_after_test(state) == "reset"


# ---- route_after_ui_validation ------------------------------------------------------------


def test_ui_validation_ok_commits(frozen_state) -> None:
    state = frozen_state(category="ui", ui_validation_ok=True)
    assert route_after_ui_validation(state) == "commit"


def test_ui_validation_fails_retries(frozen_state) -> None:
    state = frozen_state(
        category="ui",
        ui_validation_ok=False,
        iteration_count=1,
        seen_diff_hashes=["a"],
        stuck_counter=0,
    )
    assert route_after_ui_validation(state) == "reset"


def test_ui_validation_fail_at_budget_gives_up(frozen_state) -> None:
    state = frozen_state(
        category="ui",
        ui_validation_ok=False,
        iteration_count=5,
        seen_diff_hashes=["a", "b", "c", "d", "e"],
        stuck_counter=0,
    )
    assert route_after_ui_validation(state) == "human_intervention"
