"""HarnessState TypedDict and reducer functions.

The state is partitioned into three lifecycles:

- **persistent**: set once at intake or invariant for the run; reducer prevents overwrite.
- **accumulating**: appended across iterations (transcript, commit history, oscillation
  fingerprints). Never cleared by `reset_node`.
- **ephemeral**: replaced each iteration. `reset_node` overwrites these to ``None`` so the
  Coder Node sees a clean slate.

Large blobs (build logs, screenshots, UI hierarchy dumps) are written to disk by the
`artifacts` module and only their paths are stored in state. The checkpoint row stays
small regardless of build verbosity.
"""

from __future__ import annotations

from operator import add
from typing import Annotated, Any, Literal, TypedDict, TypeVar

from langgraph.graph.message import add_messages

T = TypeVar("T")


def replace_last(_old: T | None, new: T | None) -> T | None:
    """Reducer that overwrites with the latest value (including ``None``)."""
    return new


def keep_first(old: T | None, new: T | None) -> T | None:
    """Reducer that preserves the first set value.

    LangGraph initializes TypedDict fields to type defaults (``""`` for str,
    ``[]`` for list, ``0`` for int) before merging the user's input payload,
    then calls reducers with ``(default, payload_value)``. We treat falsy
    sentinels as "not yet set" so the payload value wins, and a later genuinely
    set value is preserved against subsequent overwrites.
    """
    return old if old else new


def append_or_clear(old: list[Any] | None, new: list[Any] | None) -> list[Any]:
    """Append-with-reset reducer for oscillation primitives.

    Used by ``seen_diff_hashes`` and ``error_signature_history`` so that
    ``push_node`` can clear them on human rejection (returning ``None`` via the
    ``Command.update``). The normal append behavior of ``operator.add`` cannot
    express "reset" — the only way to nudge the merged list back to ``[]`` is
    via a reducer that interprets ``None`` as a clear sentinel.
    """
    if new is None:
        return []
    if old is None:
        return list(new)
    return list(old) + list(new)


class TestFailure(TypedDict, total=False):
    """A single failing test, mapped from mobile-automator's RunUnitTestsOutputSchema."""

    name: str
    message: str
    file: str
    line: int


class CommitRecord(TypedDict):
    """One commit landed by the harness during a run."""

    sha: str
    branch: str
    iteration: int
    message: str


class ReviewFinding(TypedDict, total=False):
    """One finding emitted by the Reviewer LLM (advisory, not blocking).

    Surfaced to the engineer at the push gate and in the PR body so reviewers see
    the same audit summary the orchestrator did.
    """

    severity: str  # critical | high | medium | low
    category: str  # security | performance | state-mgmt | error-handling | anti-pattern
    file: str
    line: int
    summary: str
    suggestion: str


Category = Literal[
    "ui",
    "logic",
    "networking",
    "docs",
    "non_actionable",
    "unknown",
]


Platform = Literal["ios", "android"]


HumanDecision = Literal["approved", "rejected", "amend"]


class HarnessState(TypedDict, total=False):
    """Full state passed through the LangGraph state machine.

    Field groups: persistent (set once), accumulating (append-only), ephemeral
    (cleared by ``reset_node``), and human-in-the-loop fields populated by the engineer
    when the graph pauses at the push interrupt.
    """

    # ---- persistent ----
    jira_issue_id: Annotated[str, keep_first]
    jira_summary: Annotated[str, keep_first]
    jira_description: Annotated[str, keep_first]
    acceptance_criteria: Annotated[list[str], keep_first]
    platform: Annotated[Platform, keep_first]
    category: Annotated[Category, replace_last]
    repo_root: Annotated[str, keep_first]  # the WORKTREE path for this run
    derived_data_path: Annotated[str, keep_first]
    device_udid: Annotated[str, keep_first]
    thread_id: Annotated[str, keep_first]

    # TDD: written once by test_writer, read by apply_patch (whitelist) + push (PR body).
    # replace_last so a rejected-tests redraft can replace stale values.
    files_to_modify: Annotated[list[str], replace_last]
    test_plan: Annotated[dict[str, Any], replace_last]

    # Reviewer findings (advisory). Written once by reviewer_node on the green-tree path
    # between preflight and push; read by push_node for PR body, by human_intervention
    # for the run-summary, and surfaced to the engineer at the push gate.
    review_findings: Annotated[list[ReviewFinding], replace_last]

    # ---- accumulating ----
    messages: Annotated[list[Any], add_messages]
    commit_history: Annotated[list[CommitRecord], add]
    iteration_count: int
    test_writer_iterations: int

    # oscillation-detection (carry across iterations, cleared on push rejection)
    seen_diff_hashes: Annotated[list[str], append_or_clear]
    error_signature_history: Annotated[list[str], append_or_clear]
    stuck_counter: int

    # wall-clock budget (persistent, set by __main__._run at the start of a run)
    run_started_at: Annotated[float, keep_first]
    wall_clock_limit_seconds: Annotated[int, keep_first]
    wall_clock_breached: Annotated[bool | None, replace_last]

    # ---- ephemeral (cleared by reset_node) ----
    ast_context: Annotated[dict[str, Any] | None, replace_last]
    figma_refs: Annotated[dict[str, Any] | None, replace_last]
    current_diff: Annotated[str | None, replace_last]
    current_diff_path: Annotated[str | None, replace_last]
    build_log_path: Annotated[str | None, replace_last]
    build_success: Annotated[bool | None, replace_last]
    last_failures: Annotated[list[TestFailure] | None, replace_last]
    test_log_path: Annotated[str | None, replace_last]
    test_success: Annotated[bool | None, replace_last]
    ui_validation_ok: Annotated[bool | None, replace_last]
    scratchpad: Annotated[str | None, replace_last]
    _apply_retry_count: Annotated[int | None, replace_last]
    # Set by the node that produced `current_diff` (test_writer | coder). apply_patch
    # only enforces the files_to_modify whitelist when origin == "coder".
    _diff_origin: Annotated[Literal["test_writer", "coder"] | None, replace_last]

    # ---- human-in-the-loop ----
    human_decision: Annotated[HumanDecision | None, replace_last]
    human_feedback: Annotated[str | None, replace_last]
    # Second human gate for TDD test review (interrupt_before review_tests).
    human_decision_tests: Annotated[HumanDecision | None, replace_last]
    human_feedback_tests: Annotated[str | None, replace_last]


# Sentinel returned by `coder_node` when it judges no edit necessary. Detected by
# `apply_patch_node` to skip git apply cleanly while still flowing through build/test.
NOCHANGE_SENTINEL = "<<NOCHANGE>>"


# Persistent state keys — never touched by `reset_node`.
PERSISTENT_KEYS: frozenset[str] = frozenset(
    {
        "jira_issue_id",
        "jira_summary",
        "jira_description",
        "acceptance_criteria",
        "platform",
        "category",
        "repo_root",
        "derived_data_path",
        "device_udid",
        "thread_id",
        "files_to_modify",
        "test_plan",
        "review_findings",
    }
)


# Accumulating state keys — appended across iterations, never reset.
ACCUMULATING_KEYS: frozenset[str] = frozenset(
    {
        "messages",
        "commit_history",
        "iteration_count",
        "test_writer_iterations",
        "seen_diff_hashes",
        "error_signature_history",
        "stuck_counter",
    }
)


# Ephemeral state keys — cleared to ``None`` by `reset_node` each loop iteration.
# `ast_context` is intentionally excluded: it's expensive to recompute and per Risk #1
# the index is only refreshed on iteration 1 anyway.
EPHEMERAL_KEYS: frozenset[str] = frozenset(
    {
        "figma_refs",
        "current_diff",
        "current_diff_path",
        "build_log_path",
        "build_success",
        "last_failures",
        "test_log_path",
        "test_success",
        "ui_validation_ok",
        "scratchpad",
        "_apply_retry_count",
        "_diff_origin",
    }
)
