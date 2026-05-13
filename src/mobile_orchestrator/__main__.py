"""CLI entry point.

Subcommands:
    run --ticket MOB-1234           Start a run (halts before push for human review).
    approve --ticket MOB-1234       Resume an interrupted run with human_decision=approved.
    reject --ticket MOB-1234 --feedback "..."   Resume with rejection + feedback.
    inspect-graph                   Dump the compiled graph (node + edge list, interrupts).
    cleanup --ticket MOB-1234       Remove worktree + DerivedData for a completed run.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from mobile_orchestrator.config import get_settings
from mobile_orchestrator.graph import build_graph, get_compiled_graph_ctx
from mobile_orchestrator.logging import configure_logging, set_thread_id
from mobile_orchestrator.notify import notify

DEFAULT_WALL_CLOCK_MINUTES = 30


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="mobile-orchestrator")
    sub = p.add_subparsers(dest="cmd", required=True)

    run = sub.add_parser("run", help="Start a run for a JIRA ticket")
    run.add_argument("--ticket", required=True)
    run.add_argument("--max-iterations", type=int, default=None)
    run.add_argument(
        "--wall-clock-minutes",
        type=int,
        default=None,
        help=f"Hard ceiling on run duration. Default: {DEFAULT_WALL_CLOCK_MINUTES} min.",
    )

    appr = sub.add_parser("approve", help="Resume a paused run with approved decision")
    appr.add_argument("--ticket", required=True)

    rej = sub.add_parser("reject", help="Resume a paused run with rejection + feedback")
    rej.add_argument("--ticket", required=True)
    rej.add_argument("--feedback", required=True)

    appr_t = sub.add_parser(
        "approve-tests",
        help="Resume from the test-review gate with the proposed tests approved",
    )
    appr_t.add_argument("--ticket", required=True)

    rej_t = sub.add_parser(
        "reject-tests",
        help="Resume from the test-review gate, asking test_writer to redraft with feedback",
    )
    rej_t.add_argument("--ticket", required=True)
    rej_t.add_argument("--feedback", required=True)

    sub.add_parser("inspect-graph", help="Print the compiled graph topology")

    cln = sub.add_parser("cleanup", help="Remove worktree + DerivedData for a finished run")
    cln.add_argument("--ticket", required=True)

    return p


def _apply_iteration_override(max_iterations: int | None) -> None:
    """Apply ``--max-iterations`` by setting ``MAX_ITERATIONS`` env so the cached
    ``Settings`` picks it up on next read. Per-process scope.

    Rejects non-positive values immediately; raising here is friendlier than
    waiting for the loop to misbehave at runtime.
    """
    if max_iterations is None:
        return
    if max_iterations <= 0:
        msg = f"--max-iterations must be positive, got {max_iterations}"
        raise ValueError(msg)
    os.environ["MAX_ITERATIONS"] = str(max_iterations)
    get_settings.cache_clear()


_GATE_MESSAGES = {
    "review_tests": (
        "test-review gate",
        "approve-tests",
        "reject-tests",
        "Paused for test review. Run `mo approve-tests` or `mo reject-tests --feedback ...`.",
    ),
    "push": (
        "push interrupt",
        "approve",
        "reject",
        "Paused at push interrupt. Run `mo approve` or `mo reject --feedback ...`.",
    ),
}


async def _next_pause_label(graph: Any, config: dict[str, Any]) -> tuple[str, str]:
    """After ainvoke, inspect the compiled graph state to identify which gate we paused at.

    Returns (label, notify_body). Falls back to "push interrupt" for resilience if the
    state cannot be introspected (e.g. when stubs don't implement aget_state).
    """
    try:
        snapshot = await graph.aget_state(config)
        next_nodes = tuple(getattr(snapshot, "next", ()) or ())
    except Exception:
        next_nodes = ()
    for node in next_nodes:
        info = _GATE_MESSAGES.get(node)
        if info is not None:
            label, _appr, _rej, body = info
            return label, body
    # Run completed (no pending nodes) or unrecognized halt — caller still prints
    # something useful.
    if not next_nodes:
        return "completed", "Run completed."
    return "unknown", f"Paused at: {next_nodes[0]}."


async def _run(
    ticket: str,
    max_iterations: int | None,
    *,
    wall_clock_minutes: int | None = None,
) -> int:
    set_thread_id(ticket)
    _apply_iteration_override(max_iterations)
    minutes = wall_clock_minutes if wall_clock_minutes is not None else DEFAULT_WALL_CLOCK_MINUTES
    if minutes <= 0:
        msg = f"--wall-clock-minutes must be positive, got {minutes}"
        raise ValueError(msg)
    config = {"configurable": {"thread_id": ticket}}
    payload: dict[str, Any] = {
        "jira_issue_id": ticket,
        "thread_id": ticket,
        "iteration_count": 0,
        "run_started_at": time.time(),
        "wall_clock_limit_seconds": minutes * 60,
    }
    async with get_compiled_graph_ctx() as graph:
        await graph.ainvoke(payload, config)
        label, body = await _next_pause_label(graph, config)
    print(f"[{ticket}] paused at {label} — see notification for next step.")
    await notify(
        title=f"{ticket} — ready for review",
        body=body,
        kind="pause",
    )
    return 0


async def _resume(
    ticket: str,
    decision: str,
    feedback: str | None,
    *,
    decision_field: str = "human_decision",
    feedback_field: str = "human_feedback",
    resumed_from: str = "push interrupt",
) -> int:
    set_thread_id(ticket)
    config = {"configurable": {"thread_id": ticket}}
    update: dict[str, Any] = {decision_field: decision}
    if feedback is not None:
        update[feedback_field] = feedback
    async with get_compiled_graph_ctx() as graph:
        await graph.aupdate_state(config, update)
        await graph.ainvoke(None, config)
        label, body = await _next_pause_label(graph, config)
    print(f"[{ticket}] resumed from {resumed_from} (decision={decision}) → now at {label}.")
    # If the run paused again at a downstream gate, surface a notification so the
    # engineer doesn't have to babysit the terminal.
    if label in {"push interrupt", "test-review gate"}:
        await notify(
            title=f"{ticket} — ready for review",
            body=body,
            kind="pause",
        )
    return 0


def _inspect_graph() -> int:
    g = build_graph()
    compiled = g.compile()
    drawn = compiled.get_graph()
    payload = {
        "nodes": sorted(drawn.nodes.keys()),
        "edges": [(e.source, e.target) for e in drawn.edges],
    }
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


def _cleanup(ticket: str) -> int:
    from mobile_orchestrator.worktree import teardown_worktree

    settings = get_settings()
    if not settings.canonical_repo_path:
        print("CANONICAL_REPO_PATH unset — cannot clean up.", file=sys.stderr)
        return 2
    worktree = settings.worktree_root_path / ticket
    teardown_worktree(
        canonical_repo=Path(settings.canonical_repo_path),
        worktree_path=worktree,
        keep=False,
    )
    print(f"[{ticket}] worktree removed.")
    return 0


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    args = _parser().parse_args(argv)
    if args.cmd == "inspect-graph":
        return _inspect_graph()
    if args.cmd == "cleanup":
        return _cleanup(args.ticket)
    if args.cmd == "run":
        return asyncio.run(
            _run(
                args.ticket,
                args.max_iterations,
                wall_clock_minutes=args.wall_clock_minutes,
            )
        )
    if args.cmd == "approve":
        return asyncio.run(_resume(args.ticket, "approved", None))
    if args.cmd == "reject":
        return asyncio.run(_resume(args.ticket, "rejected", args.feedback))
    if args.cmd == "approve-tests":
        return asyncio.run(
            _resume(
                args.ticket,
                "approved",
                None,
                decision_field="human_decision_tests",
                feedback_field="human_feedback_tests",
                resumed_from="test-review gate",
            )
        )
    if args.cmd == "reject-tests":
        return asyncio.run(
            _resume(
                args.ticket,
                "rejected",
                args.feedback,
                decision_field="human_decision_tests",
                feedback_field="human_feedback_tests",
                resumed_from="test-review gate",
            )
        )
    return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
