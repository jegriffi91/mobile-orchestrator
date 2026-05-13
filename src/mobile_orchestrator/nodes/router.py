"""Router: categorize the ticket with a fast Haiku call.

Sets ``category`` ∈ {ui, logic, networking, docs, non_actionable, unknown}. The
category drives all downstream branching.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from mobile_orchestrator import models
from mobile_orchestrator.config import get_settings
from mobile_orchestrator.logging import get_logger
from mobile_orchestrator.state import HarnessState
from mobile_orchestrator.telemetry import CostMeter, from_anthropic_usage

log = get_logger(__name__)

_VALID = {"ui", "logic", "networking", "docs", "non_actionable", "unknown"}


def _load_prompt() -> str:
    p = Path(__file__).parent.parent / "prompts" / "router.md"
    return (
        p.read_text(encoding="utf-8")
        if p.exists()
        else (
            "You are a strict ticket categorizer. Output exactly one word: "
            "ui, logic, networking, docs, non_actionable, or unknown."
        )
    )


async def _router_impl(state: HarnessState, *, llm: Any | None = None) -> dict[str, Any]:
    # Look the factory up at call time (not import time) so tests can patch
    # ``mobile_orchestrator.models.get_router_llm`` and have it take effect.
    llm = llm if llm is not None else models.get_router_llm()
    settings = get_settings()
    system = _load_prompt()
    user = (
        f"Summary:\n{state.get('jira_summary', '')}\n\n"
        f"Description:\n{state.get('jira_description', '')}\n\n"
        f"Acceptance criteria:\n"
        + "\n".join(f"- {ac}" for ac in state.get("acceptance_criteria", []))
    )
    response = await llm.ainvoke([SystemMessage(content=system), HumanMessage(content=user)])
    raw = str(getattr(response, "content", response)).strip().lower().split()[0:1]
    category = raw[0] if raw else "unknown"
    if category not in _VALID:
        category = "unknown"

    meter = CostMeter(settings.artifact_dir_path, state["thread_id"])
    meter.record(
        node="router",
        iteration=state.get("iteration_count", 0),
        model=settings.router_model_id,
        **from_anthropic_usage(getattr(response, "usage_metadata", None)),
    )

    log.info("router.categorized", category=category)
    return {"category": category, "messages": [response]}


async def router_node(state: HarnessState) -> dict[str, Any]:
    return await _router_impl(state)
