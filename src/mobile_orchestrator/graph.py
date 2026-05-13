"""Compiled LangGraph state machine.

Topology (text rendering of edges):

    START → intake → router
    router: non_action  → human_intervention → END
    router: docs        → ast_context → reset → coder → apply_patch → commit → preflight → push⏸
    router: ui          → ast_context → figma_context → test_writer → apply_patch → review_tests⏸
                                              ↓ approved
                                            reset → coder → apply_patch → build → test → ui_validation → …
    router: logic|net   → ast_context → test_writer → apply_patch → review_tests⏸ → reset → coder → …

    apply_patch (from test_writer)  → review_tests
    apply_patch (docs, from coder)  → commit
    apply_patch (others, from coder)→ build → test
    test: ui & green    → ui_validation → (success → commit | retry → reset | giveup → human)
    test: non-ui green  → commit
    test: failure       → (retry → reset | giveup → human)
    review_tests        → reset (default) | Command(goto=test_writer) on reject |
                          Command(goto=human_intervention) on budget exhaustion
    commit → preflight → reviewer → push   (interrupt_before push)
    push → END

The compiled graph is interrupt_before-gated on BOTH ``review_tests`` (TDD test review)
AND ``push`` (PR approval). On resume from each, the corresponding node consults its
``human_decision_*`` field and routes accordingly via langgraph ``Command``.

``reviewer`` is a non-blocking, advisory LLM audit (security/perf/anti-pattern
findings written to ``review_findings``). Failure modes always fall through to push.
"""

from __future__ import annotations

import time
from contextlib import AbstractAsyncContextManager
from contextvars import ContextVar
from typing import Any, Literal

from langgraph.graph import END, START, StateGraph

from mobile_orchestrator.config import get_settings
from mobile_orchestrator.nodes import (
    apply_patch_node,
    ast_context_node,
    build_node,
    coder_node,
    commit_node,
    figma_context_node,
    human_intervention_node,
    intake_node,
    preflight_node,
    push_node,
    reset_node,
    review_tests_node,
    reviewer_node,
    router_node,
    test_node,
    test_writer_node,
    ui_validation_node,
)
from mobile_orchestrator.persistence import get_checkpointer_ctx
from mobile_orchestrator.state import HarnessState

# ---- Transition log (test-only instrumentation) -------------------------------------------
# Each asyncio task / thread gets its own log via ContextVar isolation. Two concurrent
# graph invocations (the design's parallelism feature) capture transitions independently.
# Production leaves the var unset → recording is a no-op (one ``.get(None) is None`` check).
_TRANSITION_LOG: ContextVar[list[tuple[str, str]] | None] = ContextVar(
    "transition_log", default=None
)


def start_transition_log() -> list[tuple[str, str]]:
    """Begin capturing conditional-edge transitions in the current task/thread.

    Returns the list reference so tests can inspect it later (alongside
    ``stop_transition_log()``, which also returns it).
    """
    log: list[tuple[str, str]] = []
    _TRANSITION_LOG.set(log)
    return log


def stop_transition_log() -> list[tuple[str, str]]:
    """Stop capturing in the current task/thread; returns the captured list.

    Safe to call without a prior ``start_transition_log`` — returns an empty list.
    Does NOT see another task's log.
    """
    log = _TRANSITION_LOG.get() or []
    _TRANSITION_LOG.set(None)
    return log


def _record(src: str, dst: str) -> str:
    log = _TRANSITION_LOG.get()
    if log is not None:
        log.append((src, dst))
    return dst


# ---- Conditional-edge functions -----------------------------------------------------------


def route_by_category(state: HarnessState) -> str:
    """From ``router``: dispatch on category."""
    category = state.get("category", "unknown")
    if category == "non_actionable":
        return _record("router", "human_intervention")
    return _record("router", "ast_context")


def maybe_figma(state: HarnessState) -> str:
    """From ``ast_context``: UI tickets get a Figma context lookup, then test_writer.
    Docs tickets skip test_writer entirely (no unit tests needed for a markdown change).
    Logic/networking tickets go directly to test_writer.
    """
    category = state.get("category")
    if category == "ui":
        return _record("ast_context", "figma_context")
    if category == "docs":
        return _record("ast_context", "reset")
    return _record("ast_context", "test_writer")


def after_apply_patch(state: HarnessState) -> str:
    """From ``apply_patch``: route based on the diff's origin and category.

    - Diff from test_writer  → review_tests (the second human gate).
    - Diff from coder, docs  → commit (skip build/test; docs has no unit tests).
    - Diff from coder, other → build → test (the standard verification loop).
    """
    if state.get("_diff_origin") == "test_writer":
        return _record("apply_patch", "review_tests")
    if state.get("category") == "docs":
        return _record("apply_patch", "commit")
    return _record("apply_patch", "build")


def _wall_clock_exceeded(state: HarnessState) -> bool:
    """True if the run has exceeded its wall-clock budget. Also called by
    ``human_intervention._failure_reason`` so the message matches the gate."""
    started = state.get("run_started_at") or 0
    limit = state.get("wall_clock_limit_seconds") or 0
    return started > 0 and limit > 0 and (time.time() - started) > limit


def _retry_or_giveup(state: HarnessState, src: str) -> str:
    """Shared retry-vs-giveup branch used after test failures and UI-validation failures.

    Implements the oscillation gates plus the wall-clock budget:
    duplicate-diff, stuck-counter, iteration budget, and elapsed wall-clock.
    """
    settings = get_settings()

    # Wall-clock gate — runs first so the engineer sees a clear "ran too long"
    # message rather than oscillation noise on a slow build. The reason is
    # recomputed by ``human_intervention._failure_reason`` directly from
    # ``run_started_at`` + ``wall_clock_limit_seconds`` so we don't need to
    # mutate state from inside the routing function.
    if _wall_clock_exceeded(state):
        return _record(src, "human_intervention")

    diffs = state.get("seen_diff_hashes", []) or []
    if len(diffs) >= 2 and diffs[-1] == diffs[-2]:
        return _record(src, "human_intervention")
    if state.get("stuck_counter", 0) >= settings.stuck_threshold:
        return _record(src, "human_intervention")
    if state.get("iteration_count", 0) >= settings.max_iterations:
        return _record(src, "human_intervention")
    return _record(src, "reset")


def route_after_test(state: HarnessState) -> str:
    """From ``test``: success → ui_validation (UI) or commit (others). Failure → retry/giveup."""
    build_ok = state.get("build_success") is True
    test_ok = state.get("test_success") is True
    if build_ok and test_ok:
        if state.get("category") == "ui":
            return _record("test", "ui_validation")
        return _record("test", "commit")
    return _retry_or_giveup(state, src="test")


def route_after_ui_validation(state: HarnessState) -> str:
    """From ``ui_validation``: green → commit, else retry/giveup."""
    if state.get("ui_validation_ok") is True:
        return _record("ui_validation", "commit")
    return _retry_or_giveup(state, src="ui_validation")


# Edge labels — the literal target strings the conditional functions return. Kept here so
# tests can introspect the canonical set without re-deriving it from the function bodies.
ROUTE_TARGETS: dict[str, tuple[str, ...]] = {
    "router": ("ast_context", "human_intervention"),
    "ast_context": ("figma_context", "test_writer", "reset"),
    "apply_patch": ("commit", "build", "review_tests"),
    "test": ("ui_validation", "commit", "reset", "human_intervention"),
    "ui_validation": ("commit", "reset", "human_intervention"),
}


# ---- Builder + compile --------------------------------------------------------------------


def build_graph() -> StateGraph[HarnessState]:
    """Build the unconfigured StateGraph (no checkpointer attached).

    Callers compile this with their checkpointer of choice and the
    ``interrupt_before=["push"]`` argument.
    """
    builder: StateGraph[HarnessState] = StateGraph(HarnessState)

    builder.add_node("intake", intake_node)
    builder.add_node("router", router_node)
    builder.add_node("ast_context", ast_context_node)
    builder.add_node("figma_context", figma_context_node)
    builder.add_node("test_writer", test_writer_node)
    builder.add_node("review_tests", review_tests_node)
    builder.add_node("reset", reset_node)
    builder.add_node("coder", coder_node)
    builder.add_node("apply_patch", apply_patch_node)
    builder.add_node("build", build_node)
    builder.add_node("test", test_node)
    builder.add_node("ui_validation", ui_validation_node)
    builder.add_node("commit", commit_node)
    builder.add_node("preflight", preflight_node)
    builder.add_node("reviewer", reviewer_node)
    builder.add_node("push", push_node)
    builder.add_node("human_intervention", human_intervention_node)

    # entry
    builder.add_edge(START, "intake")
    builder.add_edge("intake", "router")

    # router branch
    builder.add_conditional_edges(
        "router",
        route_by_category,
        {"ast_context": "ast_context", "human_intervention": "human_intervention"},
    )

    # ast_context → figma_context (ui) | test_writer (logic/networking) | reset (docs)
    builder.add_conditional_edges(
        "ast_context",
        maybe_figma,
        {
            "figma_context": "figma_context",
            "test_writer": "test_writer",
            "reset": "reset",
        },
    )
    builder.add_edge("figma_context", "test_writer")

    # TDD pre-loop: test_writer drafts test diff, apply_patch applies it,
    # routing detects _diff_origin="test_writer" and goes to the review_tests gate.
    # review_tests always returns a Command (no static edge) — approved → reset,
    # rejected → test_writer, wall-clock/budget → human_intervention.
    builder.add_edge("test_writer", "apply_patch")

    # main loop body
    builder.add_edge("reset", "coder")
    builder.add_edge("coder", "apply_patch")

    # apply_patch → review_tests (test_writer origin) | commit (docs) | build (others)
    builder.add_conditional_edges(
        "apply_patch",
        after_apply_patch,
        {
            "commit": "commit",
            "build": "build",
            "review_tests": "review_tests",
        },
    )

    builder.add_edge("build", "test")

    # test → ui_validation | commit | reset | human_intervention
    builder.add_conditional_edges(
        "test",
        route_after_test,
        {
            "ui_validation": "ui_validation",
            "commit": "commit",
            "reset": "reset",
            "human_intervention": "human_intervention",
        },
    )

    # ui_validation → commit | reset | human_intervention
    builder.add_conditional_edges(
        "ui_validation",
        route_after_ui_validation,
        {
            "commit": "commit",
            "reset": "reset",
            "human_intervention": "human_intervention",
        },
    )

    # terminal arcs — commit → preflight → reviewer → push (interrupt_before push)
    # Reviewer is advisory: findings populate state but never block. preflight already
    # routes its own failures to human_intervention; reviewer always falls through.
    builder.add_edge("commit", "preflight")
    builder.add_edge("preflight", "reviewer")
    builder.add_edge("reviewer", "push")
    builder.add_edge("push", END)
    builder.add_edge("human_intervention", END)

    return builder


def compile_graph(checkpointer: Any) -> Any:
    """Compile the graph with the given checkpointer, gated at the TDD test-review
    and PR-push human gates."""
    return build_graph().compile(
        checkpointer=checkpointer,
        interrupt_before=["review_tests", "push"],
    )


def get_compiled_graph_ctx() -> AbstractAsyncContextManager[Any]:
    """Context manager yielding a compiled graph using the configured checkpointer."""
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def _ctx() -> Any:
        async with get_checkpointer_ctx() as cp:
            yield compile_graph(cp)

    return _ctx()


# Decisions used by tests + the conditional functions. Re-exported so callers don't have
# to reach into ``config.get_settings()`` for the canonical names.
RETRY: Literal["reset"] = "reset"
SUCCESS: Literal["commit"] = "commit"
GIVE_UP: Literal["human_intervention"] = "human_intervention"
