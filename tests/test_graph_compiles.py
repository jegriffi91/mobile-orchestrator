"""Smoke test: the graph compiles, has the right node/edge surface, and pauses on push."""

from __future__ import annotations

from mobile_orchestrator.graph import build_graph, compile_graph
from mobile_orchestrator.persistence import memory_checkpointer

EXPECTED_NODES: frozenset[str] = frozenset(
    {
        "intake",
        "router",
        "ast_context",
        "figma_context",
        "test_writer",
        "review_tests",
        "reset",
        "coder",
        "apply_patch",
        "build",
        "test",
        "ui_validation",
        "commit",
        "preflight",
        "reviewer",
        "push",
        "human_intervention",
    }
)


def test_compiles_with_memory_saver() -> None:
    compiled = compile_graph(memory_checkpointer())
    assert compiled is not None


def test_all_expected_nodes_present() -> None:
    builder = build_graph()
    compiled = builder.compile()
    graph_view = compiled.get_graph()
    node_names = set(graph_view.nodes.keys()) - {"__start__", "__end__"}
    assert node_names == EXPECTED_NODES, (
        f"Missing: {EXPECTED_NODES - node_names}, Unexpected: {node_names - EXPECTED_NODES}"
    )


def test_interrupt_before_push_and_review_tests() -> None:
    compiled = compile_graph(memory_checkpointer())
    # ``interrupt_before`` is exposed differently across LangGraph minors; check both forms.
    interrupt = getattr(compiled, "interrupt_before_nodes", None) or getattr(
        compiled, "interrupt_before", None
    )
    if interrupt is None:
        # Final fallback: introspect compiled.builder.
        interrupt = (
            getattr(compiled.builder, "interrupt_before", None)
            if hasattr(compiled, "builder")
            else None
        )
    assert interrupt is not None, "expected an interrupt_before attribute on the compiled graph"
    nodes = tuple(interrupt)
    assert "push" in nodes
    assert "review_tests" in nodes


def test_edges_resolve() -> None:
    """Every conditional-edge target should be a registered node."""
    builder = build_graph()
    compiled = builder.compile()
    graph_view = compiled.get_graph()
    registered = set(graph_view.nodes.keys())
    for edge in graph_view.edges:
        assert edge.source in registered or edge.source == "__start__"
        assert edge.target in registered or edge.target == "__end__"
