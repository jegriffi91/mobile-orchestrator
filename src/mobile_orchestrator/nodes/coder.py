"""Coder: ask the heavy model for a unified diff.

The Coder is told it MAY return the ``NOCHANGE`` sentinel if the existing code already
satisfies the acceptance criteria — this is the action-bias defense from the plan
(FixedBench: 35-65% of agent runs over-edit). The hash of the produced diff is appended
to ``seen_diff_hashes`` for oscillation detection.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from jinja2 import Template
from langchain_core.messages import HumanMessage, SystemMessage

from mobile_orchestrator import models
from mobile_orchestrator.artifacts import write_artifact
from mobile_orchestrator.config import get_settings
from mobile_orchestrator.logging import get_logger
from mobile_orchestrator.nodes._common import sha256_text
from mobile_orchestrator.state import NOCHANGE_SENTINEL, HarnessState
from mobile_orchestrator.telemetry import CostMeter, from_anthropic_usage

log = get_logger(__name__)


def _prompts() -> tuple[str, Template]:
    base = Path(__file__).parent.parent / "prompts"
    system = (base / "coder_system.md").read_text(encoding="utf-8")
    user_tpl = Template((base / "coder_user.md.j2").read_text(encoding="utf-8"))
    return system, user_tpl


def _extract_diff(text: str) -> str:
    """Pull the unified diff out of the model's response.

    Accepts either a bare diff, a fenced ```diff ... ``` block, or the bare
    ``NOCHANGE`` sentinel. Stripping is conservative — leading prose before the diff
    is dropped, trailing prose is kept (test cases tolerate this).
    """
    text = text.strip()
    if text == NOCHANGE_SENTINEL or text.lower() == "nochange":
        return NOCHANGE_SENTINEL
    if "```diff" in text:
        start = text.index("```diff") + len("```diff")
        end = text.index("```", start) if "```" in text[start:] else len(text)
        return text[start:end].strip()
    return text


async def _coder_impl(
    state: HarnessState,
    *,
    llm: Any | None = None,
) -> dict[str, Any]:
    # Late binding: tests patch ``models.get_coder_llm`` and the patched factory
    # is picked up here at call time.
    llm = llm if llm is not None else models.get_coder_llm()
    settings = get_settings()
    iteration = state.get("iteration_count", 0)

    system, user_tpl = _prompts()
    user = user_tpl.render(
        jira_summary=state.get("jira_summary", ""),
        jira_description=state.get("jira_description", ""),
        acceptance_criteria=state.get("acceptance_criteria", []),
        ast_context=state.get("ast_context") or {},
        figma_refs=state.get("figma_refs") or {},
        last_failures=state.get("last_failures") or [],
        error_signature_history=state.get("error_signature_history") or [],
        human_feedback=state.get("human_feedback") or "",
        iteration=iteration,
        nochange_sentinel=NOCHANGE_SENTINEL,
    )
    # Mark the system prompt with ``cache_control: ephemeral`` so Anthropic caches
    # this stable text across calls (S3). Per the langchain-anthropic contract,
    # content as a list-of-blocks propagates ``cache_control`` to the API.
    system_blocks: list[str | dict[Any, Any]] = [
        {"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}
    ]
    response = await llm.ainvoke([SystemMessage(content=system_blocks), HumanMessage(content=user)])
    raw = str(getattr(response, "content", response))
    diff = _extract_diff(raw)

    diff_hash = sha256_text(diff)
    diff_path: str | None = None
    if diff != NOCHANGE_SENTINEL:
        path = write_artifact(
            settings.artifact_dir_path,
            state["thread_id"],
            iteration,
            "diff.patch",
            diff,
        )
        diff_path = str(path)

    meter = CostMeter(settings.artifact_dir_path, state["thread_id"])
    meter.record(
        node="coder",
        iteration=iteration,
        model=settings.coder_model_id,
        **from_anthropic_usage(getattr(response, "usage_metadata", None)),
    )

    log.info(
        "coder.drafted",
        iteration=iteration,
        nochange=diff == NOCHANGE_SENTINEL,
        diff_hash=diff_hash,
    )

    return {
        "current_diff": diff,
        "current_diff_path": diff_path,
        "_diff_origin": "coder",
        "seen_diff_hashes": [diff_hash],
        "messages": [response],
    }


async def coder_node(state: HarnessState) -> dict[str, Any]:
    return await _coder_impl(state)
