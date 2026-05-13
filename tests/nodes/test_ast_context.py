"""Unit tests for ast_context_node."""

from __future__ import annotations

from pathlib import Path

import pytest

from mobile_orchestrator.nodes.ast_context import (
    _ast_context_impl,
    _existing_tests_for,
    _filter_upstream_tests,
    _scan_worktree_for_tests,
)


@pytest.mark.asyncio
async def test_iter1_fetches_and_assembles_snippets(frozen_state, fake_invoker) -> None:
    fake_invoker.responses = {
        ("ios_graphrag", "global_codebase_search"): [
            {
                "results": [
                    {"file": "Foo.swift", "symbol": "Foo", "score": 0.9},
                    {"file": "Bar.swift", "symbol": "Bar", "score": 0.8},
                ]
            }
        ],
        ("ios_graphrag", "swift_dependency_tracer"): [
            {"upstream": [{"file": "Up.swift"}], "downstream": []},
        ],
    }
    state = frozen_state(jira_description="checkout bug", iteration_count=0)
    delta = await _ast_context_impl(state, invoker=fake_invoker)
    assert "ast_context" in delta
    snippets = delta["ast_context"]["snippets"]
    assert len(snippets) == 2
    assert snippets[0]["file"] == "Foo.swift"
    assert snippets[0]["score"] == 0.9


@pytest.mark.asyncio
async def test_iter2_short_circuits_when_context_present(frozen_state, fake_invoker) -> None:
    state = frozen_state(
        iteration_count=1,
        ast_context={"snippets": [{"file": "cached.swift"}], "query": "..."},
    )
    delta = await _ast_context_impl(state, invoker=fake_invoker)
    assert delta == {}
    # Confirm no GraphRAG calls were made.
    assert fake_invoker.calls == []


@pytest.mark.asyncio
async def test_handles_empty_search_results(frozen_state, fake_invoker) -> None:
    fake_invoker.responses = {("ios_graphrag", "global_codebase_search"): [{"results": []}]}
    state = frozen_state(jira_description="nothing relevant", iteration_count=0)
    delta = await _ast_context_impl(state, invoker=fake_invoker)
    assert delta["ast_context"]["snippets"] == []


@pytest.mark.asyncio
async def test_skips_results_with_missing_file(frozen_state, fake_invoker) -> None:
    fake_invoker.responses = {
        ("ios_graphrag", "global_codebase_search"): [
            {"results": [{"symbol": "X", "score": 0.5}]}  # no file
        ],
    }
    state = frozen_state(jira_description="x", iteration_count=0)
    delta = await _ast_context_impl(state, invoker=fake_invoker)
    assert delta["ast_context"]["snippets"] == []


# ---- existing_tests heuristic ---------------------------------------------------------------


def test_filter_upstream_pulls_test_files_only() -> None:
    upstream = [
        {"path": "App/Foo.swift", "symbol": "Foo"},
        {"path": "Tests/FooTests.swift", "symbol": "FooTests"},
        {"path": "Tests/SomethingSpec.swift", "symbol": "SomethingSpec"},
        {"path": None},
    ]
    assert _filter_upstream_tests(upstream) == [
        "Tests/FooTests.swift",
        "Tests/SomethingSpec.swift",
    ]


def test_scan_worktree_finds_conventional_test_files(tmp_path: Path) -> None:
    (tmp_path / "App").mkdir()
    (tmp_path / "App" / "Foo.swift").write_text("// foo")
    tests_dir = tmp_path / "Tests" / "AppTests"
    tests_dir.mkdir(parents=True)
    (tests_dir / "FooTests.swift").write_text("// tests")
    (tests_dir / "FooSpec.swift").write_text("// spec")
    # Unrelated source file shouldn't be picked up by Foo's scan.
    (tests_dir / "BarTests.swift").write_text("// not related")

    hits = _scan_worktree_for_tests(tmp_path, "App/Foo.swift")
    assert sorted(hits) == [
        "Tests/AppTests/FooSpec.swift",
        "Tests/AppTests/FooTests.swift",
    ]


def test_scan_worktree_silent_when_dir_missing() -> None:
    assert _scan_worktree_for_tests(Path("/nonexistent/path-9999"), "Foo.swift") == []


def test_existing_tests_unions_both_heuristics(tmp_path: Path) -> None:
    # Filesystem half: write FooTests.swift in tmp_path.
    (tmp_path / "FooTests.swift").write_text("// tests")
    # Upstream half: GraphRAG already told us about a Spec file.
    upstream = [{"path": "FooSpec.swift"}]
    out = _existing_tests_for("App/Foo.swift", upstream, tmp_path)
    assert "FooTests.swift" in out
    assert "FooSpec.swift" in out
    # Deduped + sorted.
    assert out == sorted(set(out))


@pytest.mark.asyncio
async def test_ast_context_populates_existing_tests_per_snippet(
    frozen_state, fake_invoker, tmp_path: Path
) -> None:
    """End-to-end: ast_context node attaches existing_tests to each snippet."""
    (tmp_path / "FooTests.swift").write_text("// existing tests")
    fake_invoker.responses = {
        ("ios_graphrag", "global_codebase_search"): [
            {"results": [{"file": "App/Foo.swift", "symbol": "Foo", "score": 0.9}]}
        ],
        ("ios_graphrag", "swift_dependency_tracer"): [
            {
                "upstream": [{"path": "TestsViaUpstream.swift"}, {"path": "App/Bar.swift"}],
                "downstream": [],
            }
        ],
    }
    state = frozen_state(repo_root=str(tmp_path), iteration_count=0)
    delta = await _ast_context_impl(state, invoker=fake_invoker)
    snippet = delta["ast_context"]["snippets"][0]
    assert "FooTests.swift" in snippet["existing_tests"]  # from filesystem
    assert "App/Bar.swift" not in snippet["existing_tests"]  # not a test path
