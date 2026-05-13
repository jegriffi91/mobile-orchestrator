"""AST context: semantic codebase lookup via iOS-GraphRAG.

Per Risk #1, this runs only on iteration 1 — the index is built off the canonical repo
and goes stale as patches accumulate in the worktree. Subsequent iterations rely on
build/test failures + human feedback instead.

For TDD, each snippet also includes ``existing_tests`` — paths to test files that
already exercise the source. The test_writer reads this to avoid duplicating cases.
iOS-GraphRAG doesn't expose a dedicated "find tests" tool, so we use a hybrid heuristic:
filter the dependency-tracer's ``upstream`` for test-like paths, then scan the worktree
for ``<SourceBaseName>Tests.swift`` / ``<SourceBaseName>Spec.swift``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mobile_orchestrator.logging import get_logger
from mobile_orchestrator.mcp_clients import ToolInvoker
from mobile_orchestrator.nodes._common import get_invoker
from mobile_orchestrator.state import HarnessState

log = get_logger(__name__)

TOP_K = 8

_TEST_NAME_MARKERS = ("Tests.swift", "Spec.swift", "Test.swift")


def _looks_like_test_path(path: str | None) -> bool:
    if not path:
        return False
    name = Path(path).name
    return any(name.endswith(marker) for marker in _TEST_NAME_MARKERS)


def _filter_upstream_tests(upstream: list[dict[str, Any]]) -> list[str]:
    """Pull test files out of the dependency-tracer's upstream list (paths only)."""
    return [u["path"] for u in upstream if _looks_like_test_path(u.get("path"))]


def _scan_worktree_for_tests(worktree_root: Path, source_file: str) -> list[str]:
    """Filesystem heuristic: find <SourceBaseName>{Tests,Spec,Test}.swift in worktree.

    Returns repo-relative paths. Silently returns [] if worktree doesn't exist
    (tests with stub state) or if the glob hits no files.
    """
    if not worktree_root.is_dir():
        return []
    base = Path(source_file).stem
    found: list[str] = []
    for marker in _TEST_NAME_MARKERS:
        for hit in worktree_root.glob(f"**/{base}{marker}"):
            try:
                found.append(str(hit.relative_to(worktree_root)))
            except ValueError:
                found.append(str(hit))
    return found


def _existing_tests_for(
    source_file: str,
    upstream: list[dict[str, Any]],
    worktree_root: Path,
) -> list[str]:
    """Union of the upstream-filter and the filesystem-scan heuristics."""
    return sorted(
        set(_filter_upstream_tests(upstream))
        | set(_scan_worktree_for_tests(worktree_root, source_file))
    )


async def _ast_context_impl(
    state: HarnessState,
    *,
    invoker: ToolInvoker,
) -> dict[str, Any]:
    if state.get("iteration_count", 0) > 0 and state.get("ast_context") is not None:
        # Risk #1: don't re-query after iter 1; reset_node intentionally preserves ast_context.
        log.info("ast_context.cached")
        return {}

    query = state.get("jira_description") or state.get("jira_summary") or ""
    search = await invoker(
        "ios_graphrag",
        "global_codebase_search",
        {"query": query, "top_k": TOP_K},
    )
    results = search.get("results", [])

    worktree_root = Path(state.get("repo_root") or ".")

    snippets: list[dict[str, Any]] = []
    for r in results[:TOP_K]:
        file = r.get("file")
        if not file:
            continue
        traced = await invoker(
            "ios_graphrag",
            "swift_dependency_tracer",
            {"file_path": file},
        )
        upstream = traced.get("upstream", []) or []
        snippets.append(
            {
                "file": file,
                "symbol": r.get("symbol"),
                "score": r.get("score"),
                "upstream": upstream,
                "downstream": traced.get("downstream", []) or [],
                "existing_tests": _existing_tests_for(file, upstream, worktree_root),
            }
        )

    log.info(
        "ast_context.fetched",
        n_snippets=len(snippets),
        n_with_existing_tests=sum(1 for s in snippets if s["existing_tests"]),
    )
    return {"ast_context": {"query": query, "snippets": snippets}}


async def ast_context_node(state: HarnessState) -> dict[str, Any]:
    return await _ast_context_impl(state, invoker=get_invoker())
