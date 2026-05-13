"""Test writer: draft unit tests + scope whitelist before the Coder writes the impl.

This node is the TDD inversion. It runs once per ticket (or up to
``TEST_WRITER_MAX_ITERATIONS`` if the engineer rejects the proposed tests). Output is a
JSON object with three keys:

- ``files_to_modify``: the scope whitelist for the upcoming Coder diff.
- ``test_plan``: human-readable summaries (rendered into the PR body's test plan).
- ``test_diff``: a unified diff for new/modified test files, or ``<<NOCHANGE>>``.

The test_diff is written to ``current_diff`` so the next ``apply_patch`` call applies
it. ``_diff_origin`` is set to ``"test_writer"`` so ``apply_patch`` knows NOT to enforce
the ``files_to_modify`` whitelist on this diff (test_writer wrote the whitelist; it can
always write tests).
"""

from __future__ import annotations

import json
import re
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

# Pre-loop artifacts (test_writer + initial test apply) live under iter-0/. The Coder's
# impl iterations start from iter-1 onward, so they don't collide.
_PRE_LOOP_ITER = 0

_JSON_FENCE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


def _prompts() -> tuple[str, Template]:
    base = Path(__file__).parent.parent / "prompts"
    system = (base / "test_writer_system.md").read_text(encoding="utf-8")
    user_tpl = Template((base / "test_writer_user.md.j2").read_text(encoding="utf-8"))
    return system, user_tpl


def _extract_json_obj(text: str) -> dict[str, Any]:
    """Pull the JSON object out of the model's response.

    Accepts a bare JSON object or one wrapped in a ```json ... ``` fence. Raises
    ``ValueError`` if no valid object can be parsed.
    """
    stripped = text.strip()
    candidates: list[str] = []
    m = _JSON_FENCE.search(stripped)
    if m:
        candidates.append(m.group(1))
    candidates.append(stripped)
    # Trailing-prose tolerance: try truncating to the last closing brace.
    last_brace = stripped.rfind("}")
    if last_brace != -1:
        candidates.append(stripped[: last_brace + 1])
    for cand in candidates:
        try:
            obj = json.loads(cand)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            return obj
    msg = "test_writer: response did not contain a parseable JSON object"
    raise ValueError(msg)


def _coerce_test_plan(raw: Any) -> dict[str, list[str]]:
    """Normalize the test_plan dict so downstream consumers can rely on the shape."""
    if not isinstance(raw, dict):
        return {"unit": [], "automation": []}
    return {
        "unit": [str(x) for x in (raw.get("unit") or [])],
        "automation": [str(x) for x in (raw.get("automation") or [])],
    }


def _coerce_files_to_modify(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    return [str(p) for p in raw if isinstance(p, str)]


async def _test_writer_impl(
    state: HarnessState,
    *,
    llm: Any | None = None,
) -> dict[str, Any]:
    llm = llm if llm is not None else models.get_coder_llm()
    settings = get_settings()
    iterations = state.get("test_writer_iterations", 0)

    system, user_tpl = _prompts()
    user = user_tpl.render(
        jira_summary=state.get("jira_summary", ""),
        jira_description=state.get("jira_description", ""),
        acceptance_criteria=state.get("acceptance_criteria", []),
        ast_context=state.get("ast_context") or {},
        figma_refs=state.get("figma_refs") or {},
        human_feedback_tests=state.get("human_feedback_tests") or "",
        test_writer_iterations=iterations,
    )

    system_blocks: list[str | dict[Any, Any]] = [
        {"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}
    ]
    response = await llm.ainvoke([SystemMessage(content=system_blocks), HumanMessage(content=user)])
    raw = str(getattr(response, "content", response))

    try:
        parsed = _extract_json_obj(raw)
    except ValueError as exc:
        log.warning("test_writer.parse_failed", error=str(exc))
        # Surface failure so the engineer sees it at the gate rather than a silent
        # empty test plan. Bail to a minimal-but-valid state so the harness keeps moving.
        parsed = {"files_to_modify": [], "test_plan": {}, "test_diff": NOCHANGE_SENTINEL}

    files_to_modify = _coerce_files_to_modify(parsed.get("files_to_modify"))
    test_plan = _coerce_test_plan(parsed.get("test_plan"))
    test_diff = parsed.get("test_diff") or NOCHANGE_SENTINEL
    if not isinstance(test_diff, str):
        test_diff = NOCHANGE_SENTINEL
    test_diff = test_diff.strip()
    if test_diff.lower() == "nochange" or test_diff == "":
        test_diff = NOCHANGE_SENTINEL

    diff_path: str | None = None
    if test_diff != NOCHANGE_SENTINEL:
        path = write_artifact(
            settings.artifact_dir_path,
            state["thread_id"],
            _PRE_LOOP_ITER,
            "test.diff.patch",
            test_diff,
        )
        diff_path = str(path)

    meter = CostMeter(settings.artifact_dir_path, state["thread_id"])
    meter.record(
        node="test_writer",
        iteration=iterations,
        model=settings.coder_model_id,
        **from_anthropic_usage(getattr(response, "usage_metadata", None)),
    )

    log.info(
        "test_writer.drafted",
        iteration=iterations,
        n_files_to_modify=len(files_to_modify),
        n_unit_tests=len(test_plan["unit"]),
        nochange=test_diff == NOCHANGE_SENTINEL,
        diff_hash=sha256_text(test_diff),
    )

    return {
        "files_to_modify": files_to_modify,
        "test_plan": test_plan,
        "current_diff": test_diff,
        "current_diff_path": diff_path,
        "_diff_origin": "test_writer",
        "test_writer_iterations": iterations + 1,
        "messages": [response],
    }


async def test_writer_node(state: HarnessState) -> dict[str, Any]:
    return await _test_writer_impl(state)
