"""Review tests: the second human-in-the-loop gate.

The graph halts ``interrupt_before review_tests``. On resume this node consults
``human_decision_tests``:

- ``approved`` → fall through (the static edge takes us to ``reset`` and the impl loop).
- ``rejected`` → ``Command(goto="test_writer")`` with the engineer's feedback attached as
  a ``HumanMessage`` so the next test_writer draft can see it.

Two terminal escapes route to ``human_intervention``: wall-clock breach (the run has
eaten its budget while ping-ponging on test design) or ``test_writer_iterations`` past
the configured ceiling. Both fire the failure-kind notification via the existing
``human_intervention_node``.
"""

from __future__ import annotations

from typing import Any

from langchain_core.messages import HumanMessage
from langgraph.types import Command

from mobile_orchestrator.config import get_settings
from mobile_orchestrator.logging import get_logger
from mobile_orchestrator.state import HarnessState

log = get_logger(__name__)


async def _review_tests_impl(state: HarnessState) -> dict[str, Any] | Command[Any]:
    # Late import to avoid circular module dependency at startup (graph.py imports
    # this node's module via nodes/__init__.py).
    from mobile_orchestrator.graph import _wall_clock_exceeded

    decision = state.get("human_decision_tests")
    feedback = state.get("human_feedback_tests") or ""
    iterations = state.get("test_writer_iterations", 0)
    settings = get_settings()

    if decision == "approved":
        log.info("review_tests.approved", iteration=iterations)
        # Clear the test-gate decision fields so a later run can't accidentally
        # short-circuit on stale "approved" state, but leave files_to_modify +
        # test_plan persistent for the rest of the run.
        return Command(
            goto="reset",
            update={
                "human_decision_tests": None,
                "human_feedback_tests": None,
            },
        )

    # Anything other than "approved" (rejected, amend, None, unknown) is treated as a
    # rejection. amend is normalized to a rejection-with-empty-feedback so the test_writer
    # gets one more pass — the engineer can simply re-approve unchanged.
    if _wall_clock_exceeded(state):
        log.warning("review_tests.give_up", reason="wall_clock", iteration=iterations)
        return Command(goto="human_intervention", update={"wall_clock_breached": True})

    if iterations >= settings.test_writer_max_iterations:
        log.warning(
            "review_tests.give_up",
            reason="test_writer_budget",
            iteration=iterations,
            ceiling=settings.test_writer_max_iterations,
        )
        return Command(goto="human_intervention")

    log.info("review_tests.rejected", iteration=iterations, has_feedback=bool(feedback))
    update: dict[str, Any] = {
        # Clear the decision so the next gate-stop requires a fresh signal.
        "human_decision_tests": None,
    }
    if feedback:
        update["messages"] = [
            HumanMessage(content=f"Engineer rejected proposed tests. Feedback: {feedback}")
        ]
    return Command(goto="test_writer", update=update)


async def review_tests_node(state: HarnessState) -> dict[str, Any] | Command[Any]:
    return await _review_tests_impl(state)
