"""Node functions registered with the StateGraph.

Each node is an ``async`` callable that takes the full ``HarnessState`` and returns a
dict of fields to merge via reducers. The MCP-touching nodes accept an injected
"tool invoker" so tests can pass a canned stub without instantiating
``MultiServerMCPClient``.
"""

from mobile_orchestrator.nodes.apply_patch import apply_patch_node
from mobile_orchestrator.nodes.ast_context import ast_context_node
from mobile_orchestrator.nodes.build import build_node
from mobile_orchestrator.nodes.coder import coder_node
from mobile_orchestrator.nodes.commit import commit_node
from mobile_orchestrator.nodes.figma_context import figma_context_node
from mobile_orchestrator.nodes.human import human_intervention_node
from mobile_orchestrator.nodes.intake import intake_node
from mobile_orchestrator.nodes.preflight import preflight_node
from mobile_orchestrator.nodes.push import push_node
from mobile_orchestrator.nodes.reset import reset_node
from mobile_orchestrator.nodes.review_tests import review_tests_node
from mobile_orchestrator.nodes.reviewer import reviewer_node
from mobile_orchestrator.nodes.router import router_node
from mobile_orchestrator.nodes.test import test_node
from mobile_orchestrator.nodes.test_writer import test_writer_node
from mobile_orchestrator.nodes.ui_validation import ui_validation_node

__all__ = [
    "apply_patch_node",
    "ast_context_node",
    "build_node",
    "coder_node",
    "commit_node",
    "figma_context_node",
    "human_intervention_node",
    "intake_node",
    "preflight_node",
    "push_node",
    "reset_node",
    "review_tests_node",
    "reviewer_node",
    "router_node",
    "test_node",
    "test_writer_node",
    "ui_validation_node",
]
