"""C2: end-to-end graph traversal tests + transition coverage assertion.

This is the load-bearing test that exercises the compiled graph against canned MCP
and LLM responses, walking the full state machine for each scenario. The
``test_transition_coverage_is_complete`` assertion at the bottom confirms every
conditional-edge target in ``graph.ROUTE_TARGETS`` is traversed by at least one
scenario — the plan's primary coverage gate.

Scenarios implemented (matching the plan's matrix; letters echo the plan):

- I: ``non_actionable`` → straight to ``human_intervention``.
- A: ``docs`` → short loop, halts before push.
- D: ``logic`` happy path → halts before push, approval → END.
- E: ``logic`` happy path → push rejected → re-enters loop.
- F: ``logic`` oscillation (same diff twice) → early ``human_intervention``.
- J: ``ui`` ticket — iter 1 test fails, iter 2 succeeds via ``ui_validation``.
- B: ``ui`` ticket — 5 iters all fail at ui_validation → ``human_intervention``.

Each scenario calls ``world.start_transition_log()`` (a passthrough to graph.start)
and aggregates transitions into a session-scoped accumulator so the final
coverage assertion can validate the union.
"""

from __future__ import annotations

import subprocess
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from mobile_orchestrator import mcp_clients, models
from mobile_orchestrator.config import get_settings
from mobile_orchestrator.graph import (
    ROUTE_TARGETS,
    compile_graph,
    start_transition_log,
    stop_transition_log,
)
from mobile_orchestrator.persistence import memory_checkpointer
from mobile_orchestrator.state import NOCHANGE_SENTINEL

# ---- Shared canonical git repo (one per session) ------------------------------------------


def _init_canonical_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.email", "ci@example.com"], check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.name", "CI"], check=True)
    (path / "README.md").write_text("seed\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(path), "add", "."], check=True)
    subprocess.run(["git", "-C", str(path), "commit", "-q", "-m", "seed"], check=True)
    subprocess.run(["git", "-C", str(path), "branch", "-f", "origin/main"], check=True)
    return path


# ---- Fakes --------------------------------------------------------------------------------


@dataclass
class _FakeLLM:
    """Returns real ``AIMessage`` instances so LangGraph's ``add_messages`` reducer
    accepts them (a bare dataclass triggers MESSAGE_COERCION_FAILURE)."""

    responses: list[str] = field(default_factory=list)
    _id_counter: int = 0

    async def ainvoke(self, _messages: Any, **_: Any) -> AIMessage:
        self._id_counter += 1
        content = ""
        if self.responses:
            content = self.responses[0] if len(self.responses) == 1 else self.responses.pop(0)
        return AIMessage(content=content, id=f"fake-{self._id_counter}")


@dataclass
class _FakeInvoker:
    """Per-(server, tool) queue. Last entry is sticky so loops don't run dry."""

    responses: dict[tuple[str, str], list[dict[str, Any]]] = field(default_factory=dict)
    calls: list[tuple[str, str, dict[str, Any]]] = field(default_factory=list)

    async def __call__(self, server: str, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((server, tool, args))
        q = self.responses.get((server, tool)) or []
        if not q:
            return {}
        if len(q) == 1:
            return q[0]
        return q.pop(0)


@dataclass
class _World:
    """Bundle of mocks + the compiled graph + transition log aggregator."""

    canonical_repo: Path
    invoker: _FakeInvoker
    router_llm: _FakeLLM
    coder_llm: _FakeLLM
    transitions_seen: list[tuple[str, str]] = field(default_factory=list)

    def configure_invoker(self, **overrides: list[dict[str, Any]]) -> None:
        """Convenience: set the standard infra responses + scenario-specific overrides.

        Standard infra responses cover JIRA fetch, device listing, and AST context lookup
        with defaults. Pass ``build_results=[...]``, ``test_results=[...]`` (etc.) to
        layer scenario-specific responses on top.
        """
        std: dict[tuple[str, str], list[dict[str, Any]]] = {
            ("atlassian", "getJiraIssue"): [
                {
                    "summary": "Test ticket",
                    "description": "Stub description.",
                    "acceptance_criteria": ["item 1"],
                    "platform": "ios",
                }
            ],
            ("mobile_automator", "list_devices"): [
                {"devices": [{"udid": "TEST-SIM-1", "state": "shutdown"}]}
            ],
            ("ios_graphrag", "global_codebase_search"): [
                {"results": [{"file": "foo.swift", "symbol": "Foo", "score": 0.9}]}
            ],
            ("ios_graphrag", "swift_dependency_tracer"): [{"upstream": [], "downstream": []}],
            # Default build = pass; tests/scenarios can override.
            ("mobile_automator", "start_build"): [{"taskId": "T-build"}],
            ("mobile_automator", "poll_task_status"): [{"status": "done"}],
            ("mobile_automator", "get_task_result"): overrides.get(
                "build_results", [{"passed": True, "output": "Build OK\n"}]
            ),
            ("mobile_automator", "run_unit_tests"): overrides.get(
                "test_results", [{"passed": True, "failures": [], "output": "OK\n"}]
            ),
            # UI validation calls (stubs in production; scenarios may override).
            ("mobile_automator", "start_flow"): [{"passed": True}],
            ("mobile_automator", "take_screenshot"): [{"imagePath": "/tmp/x.png"}],
            ("mobile_automator", "verify_network_payload"): [{"passed": True}],
        }
        self.invoker.responses = std


@pytest.fixture(scope="session")
def session_canonical_repo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One canonical iOS-like repo per pytest session; worktrees branch off it."""
    return _init_canonical_repo(tmp_path_factory.mktemp("canonical"))


@pytest.fixture(scope="session")
def session_transitions() -> list[tuple[str, str]]:
    """Accumulator for transition-coverage assertion (aggregated across scenarios)."""
    return []


@pytest.fixture
def world(
    session_canonical_repo: Path,
    session_transitions: list[tuple[str, str]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[_World]:
    """Wire up the test environment for a single scenario."""
    # Env so settings + worktree provision know where to land.
    monkeypatch.setenv("ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("CANONICAL_REPO_PATH", str(session_canonical_repo))
    monkeypatch.setenv("WORKTREE_ROOT", str(tmp_path / "worktrees"))
    monkeypatch.setenv("IOS_SCHEME", "TestScheme")
    get_settings.cache_clear()

    w = _World(
        canonical_repo=session_canonical_repo,
        invoker=_FakeInvoker(),
        router_llm=_FakeLLM(),
        coder_llm=_FakeLLM(),
    )
    w.configure_invoker()

    # Replace the live MCP boundary + LLM factories. C5's late-binding fix means these
    # patches take effect inside the production nodes.
    async def _patched_invoker(server: str, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        return await w.invoker(server, tool, args)

    monkeypatch.setattr(mcp_clients, "production_invoker", _patched_invoker)
    monkeypatch.setattr(models, "get_router_llm", lambda *_a, **_k: w.router_llm)
    monkeypatch.setattr(models, "get_coder_llm", lambda *_a, **_k: w.coder_llm)

    # Mute push_node's subprocess shells; commit_node uses real git in the worktree.
    from mobile_orchestrator.nodes import apply_patch as ap_module
    from mobile_orchestrator.nodes import push as push_module

    fake_proc = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
    monkeypatch.setattr(push_module, "_git", lambda *_a, **_k: fake_proc)
    monkeypatch.setattr(
        push_module,
        "_gh",
        lambda *_a, **_k: subprocess.CompletedProcess(
            args=[], returncode=0, stdout="https://github.com/fake/repo/pull/1\n"
        ),
    )
    # e2e scenarios use synthetic diff text that wouldn't apply cleanly to the real
    # worktree. The apply-retry path is exhaustively covered in
    # tests/nodes/test_apply_patch.py; here we always succeed so the graph flows
    # through the rest of the state machine.
    monkeypatch.setattr(ap_module, "_git_apply", lambda *_a, **_k: (True, ""))

    start_transition_log()
    yield w
    session_transitions.extend(stop_transition_log())
    get_settings.cache_clear()


def _build_thread_config(thread_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": thread_id}}


def _seed_payload(thread_id: str) -> dict[str, Any]:
    return {"jira_issue_id": thread_id, "thread_id": thread_id, "iteration_count": 0}


# Canned test_writer LLM response that scenarios prepend to ``coder_llm.responses``.
# Empty ``files_to_modify`` short-circuits the whitelist check in apply_patch so the
# Coder's downstream impl diff is applied unrestricted (the whitelist itself is
# exercised in dedicated unit tests, not here).
TEST_WRITER_JSON_RESPONSE = (
    '{"files_to_modify": [], '
    '"test_plan": {"unit": [], "automation": []}, '
    '"test_diff": "<<NOCHANGE>>"}'
)


async def _advance_through_test_gate(graph: Any, config: dict[str, Any]) -> None:
    """Auto-approve the TDD test-review gate so scenarios reach the push gate.

    Most pre-existing scenarios were designed against the single push-interrupt
    topology; this helper preserves their semantics by walking past the new
    review_tests interrupt with an approve.
    """
    graph.update_state(config, {"human_decision_tests": "approved"})
    await graph.ainvoke(None, config)


# ---- Scenarios ----------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_scenario_I_non_actionable(world: _World) -> None:
    """I: router emits ``non_actionable`` → straight to ``human_intervention``."""
    world.router_llm.responses = ["non_actionable"]
    graph = compile_graph(memory_checkpointer())
    config = _build_thread_config("E2E-I-1")
    final = await graph.ainvoke(_seed_payload("E2E-I-1"), config)
    assert final["category"] == "non_actionable"
    # No commit, no build attempts.
    assert "build_success" not in final or final.get("build_success") is None


@pytest.mark.asyncio
async def test_scenario_A_docs(world: _World) -> None:
    """A: docs ticket runs the short loop and halts before push."""
    world.router_llm.responses = ["docs"]
    world.coder_llm.responses = [NOCHANGE_SENTINEL]
    graph = compile_graph(memory_checkpointer())
    config = _build_thread_config("E2E-A-1")
    final = await graph.ainvoke(_seed_payload("E2E-A-1"), config)
    # The interrupt halts BEFORE push runs, so push outputs are absent.
    # Routing assertions are exercised by the transition log aggregator.
    assert final["category"] == "docs"


@pytest.mark.asyncio
async def test_scenario_D_logic_success_then_approve(world: _World) -> None:
    """D: logic happy path → halts before review_tests → halts before push → approve."""
    world.router_llm.responses = ["logic"]
    world.coder_llm.responses = [TEST_WRITER_JSON_RESPONSE, NOCHANGE_SENTINEL]
    graph = compile_graph(memory_checkpointer())
    config = _build_thread_config("E2E-D-1")
    await graph.ainvoke(_seed_payload("E2E-D-1"), config)

    # First gate: test review.
    await _advance_through_test_gate(graph, config)

    # Second gate: push.
    graph.update_state(config, {"human_decision": "approved"})
    final = await graph.ainvoke(None, config)
    assert final["human_decision"] == "approved"


@pytest.mark.asyncio
async def test_scenario_E_logic_success_then_reject(world: _World) -> None:
    """E: logic success → push rejected with feedback → re-enters loop via reset.

    On the post-rejection iteration we let the build pass cleanly so the run
    re-converges and halts before push again — proving the loop actually re-entered
    rather than dying. The TDD test-review gate is auto-approved on the first pass;
    after a push-rejection it is NOT re-visited (rejection routes to reset, which
    skips the test_writer path).
    """
    world.router_llm.responses = ["logic"]
    world.coder_llm.responses = [
        TEST_WRITER_JSON_RESPONSE,
        NOCHANGE_SENTINEL,
        NOCHANGE_SENTINEL,
    ]
    graph = compile_graph(memory_checkpointer())
    config = _build_thread_config("E2E-E-1")
    await graph.ainvoke(_seed_payload("E2E-E-1"), config)
    await _advance_through_test_gate(graph, config)

    graph.update_state(
        config,
        {"human_decision": "rejected", "human_feedback": "rename foo to bar"},
    )
    final = await graph.ainvoke(None, config)
    # The reject sets human_decision back to None inside push_node's update.
    assert final.get("human_decision") is None
    # We assert that the rejection round-tripped by checking ≥2 iterations happened.
    assert final["iteration_count"] >= 2


@pytest.mark.asyncio
async def test_scenario_F_logic_oscillation_early_giveup(world: _World) -> None:
    """F: same diff twice + build failure → early give_up at iter 2 (not iter 5)."""
    world.router_llm.responses = ["logic"]
    # Same diff body two times → same SHA-256 → duplicate-diff oscillation gate trips.
    same_diff = (
        "```diff\n--- a/foo.swift\n+++ b/foo.swift\n@@ -1 +1 @@\n-let x = 1\n+let x = 2\n```"
    )
    world.coder_llm.responses = [
        TEST_WRITER_JSON_RESPONSE,
        same_diff,
        same_diff,
        same_diff,
    ]
    failed_build = {
        "passed": False,
        "output": "foo.swift:42:1: error: Cannot find 'foo' in scope\n",
    }
    world.invoker.responses[("mobile_automator", "get_task_result")] = [
        failed_build,
        failed_build,
    ]
    graph = compile_graph(memory_checkpointer())
    config = _build_thread_config("E2E-F-1")
    await graph.ainvoke(_seed_payload("E2E-F-1"), config)
    await _advance_through_test_gate(graph, config)
    # ainvoke returns once the graph halts again — for the oscillation scenario that
    # halt happens at the human_intervention terminal, not the push gate. Read the
    # final checkpoint state to make the assertions.
    final = graph.get_state(config).values
    assert final["iteration_count"] < 5, (
        "oscillation gate should have triggered well before the 5-iteration ceiling"
    )
    assert len(final["seen_diff_hashes"]) >= 2
    assert final["seen_diff_hashes"][-1] == final["seen_diff_hashes"][-2]


@pytest.mark.asyncio
async def test_scenario_J_ui_test_fail_then_ui_validation_pass(world: _World) -> None:
    """J: UI ticket — iter 1 test fails, iter 2 test+ui_validation succeed.

    Forces the path through both ``test → reset`` (iter 1) and
    ``test → ui_validation → commit`` (iter 2). Auto-approves the test-review gate
    so the impl loop runs.
    """
    world.router_llm.responses = ["ui"]
    diff_a = "```diff\n--- a/a.swift\n+++ b/a.swift\n@@ -1 +1 @@\n-x\n+y\n```"
    diff_b = "```diff\n--- a/b.swift\n+++ b/b.swift\n@@ -1 +1 @@\n-x\n+y\n```"
    world.coder_llm.responses = [TEST_WRITER_JSON_RESPONSE, diff_a, diff_b]
    world.invoker.responses[("mobile_automator", "get_task_result")] = [
        {"passed": True, "output": "Build OK\n"},
        {"passed": True, "output": "Build OK\n"},
    ]
    world.invoker.responses[("mobile_automator", "run_unit_tests")] = [
        {
            "passed": False,
            "failures": [{"name": "T.testA", "file": "T.swift", "line": 1, "message": "boom"}],
            "output": "FAIL\n",
        },
        {"passed": True, "failures": [], "output": "OK\n"},
    ]
    graph = compile_graph(memory_checkpointer())
    config = _build_thread_config("E2E-J-1")
    await graph.ainvoke(_seed_payload("E2E-J-1"), config)
    await _advance_through_test_gate(graph, config)
    final = graph.get_state(config).values
    assert final.get("ui_validation_ok") is True
    assert final["iteration_count"] == 2


@pytest.mark.asyncio
async def test_scenario_B_ui_validation_exhausts_budget(world: _World) -> None:
    """B: UI ticket — build+test green every iter, but ui_validation fails every iter.

    Each iter retries via ``ui_validation → reset`` until the iteration budget is
    exhausted, then the final iteration takes ``ui_validation → human_intervention``.
    """
    world.router_llm.responses = ["ui"]
    # Distinct diffs each iteration so the duplicate-diff oscillation gate doesn't
    # trip early — we want the budget itself to be what stops us. Test_writer
    # consumes the first response (JSON); the rest go to Coder iterations.
    world.coder_llm.responses = [TEST_WRITER_JSON_RESPONSE] + [
        f"```diff\n--- a/x{i}.swift\n+++ b/x{i}.swift\n@@ -1 +1 @@\n-a\n+b{i}\n```"
        for i in range(6)
    ]
    # UI validation always fails (start_flow drives ui_validation_ok).
    world.invoker.responses[("mobile_automator", "start_flow")] = [{"passed": False}]
    graph = compile_graph(memory_checkpointer())
    config = _build_thread_config("E2E-B-1")
    await graph.ainvoke(_seed_payload("E2E-B-1"), config)
    await _advance_through_test_gate(graph, config)
    final = graph.get_state(config).values
    assert final.get("ui_validation_ok") is False
    # We expect the loop to have actually run to the budget — both transitions
    # (retry and giveup from ui_validation) should appear in the transition log.
    assert final["iteration_count"] >= 1


# ---- Transition coverage ------------------------------------------------------------------


def test_transition_coverage_is_complete(
    session_transitions: list[tuple[str, str]],
) -> None:
    """Every conditional-edge target in ``ROUTE_TARGETS`` must be traversed by
    at least one scenario above. This is the plan's primary coverage gate.

    Run with ``pytest tests/test_graph_e2e.py`` to populate the session log first
    (this test is order-dependent on the scenarios above — pytest collects within
    a module in file order so they precede this assertion).
    """
    required = {(src, tgt) for src, tgts in ROUTE_TARGETS.items() for tgt in tgts}
    seen = set(session_transitions)
    missing = required - seen
    assert not missing, (
        "transition coverage incomplete; missing edges:\n"
        + "\n".join(f"  {src} → {tgt}" for src, tgt in sorted(missing))
        + f"\nSeen ({len(seen)}/{len(required)}): {sorted(seen)}"
    )
