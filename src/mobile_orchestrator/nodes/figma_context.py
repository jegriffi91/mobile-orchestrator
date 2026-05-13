"""Figma context: UI design reference fetch.

Stub. Runs only for UI tickets (the conditional edge from ``ast_context`` gates this).
The exact Figma MCP tool surface and selection strategy is left for v1.5 once we know
what shape of design references the Coder actually needs.
"""

from __future__ import annotations

from typing import Any

from mobile_orchestrator.logging import get_logger
from mobile_orchestrator.mcp_clients import ToolInvoker
from mobile_orchestrator.nodes._common import get_invoker
from mobile_orchestrator.state import HarnessState

log = get_logger(__name__)


async def _figma_context_impl(
    state: HarnessState,
    *,
    invoker: ToolInvoker,
) -> dict[str, Any]:
    # TODO: extract figma URL(s) from jira_description and call figma.get_file / get_node.
    log.info("figma_context.stub")
    return {"figma_refs": {}}


async def figma_context_node(state: HarnessState) -> dict[str, Any]:
    return await _figma_context_impl(state, invoker=get_invoker())
