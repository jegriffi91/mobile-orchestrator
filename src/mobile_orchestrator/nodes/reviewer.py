"""Reviewer: red-team audit of the final diff before the push gate.

This node sits between ``preflight`` and ``push``. By the time it runs, the diff has
already cleared build, unit tests, optional UI validation, and the team's preflight
CI command — so the deterministic gauntlet has done its work. Reviewer's job is to
catch what those gates can't see: security regressions, performance issues, retain
cycles, state-management races, error-swallowing, and Apple-specific anti-patterns.

Findings are **advisory, not blocking**. They populate ``review_findings`` so push_node
can fold them into the PR body and the engineer sees them at the push gate. A
critical-severity finding does NOT route to human_intervention — the engineer is
the final authority. If the reviewer LLM fails entirely (network, parse error,
malformed JSON), the node logs and returns an empty findings list so the run keeps
moving; an LLM failure should never block a green-tree push.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

from jinja2 import Template
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from mobile_orchestrator import models
from mobile_orchestrator.config import get_settings
from mobile_orchestrator.logging import get_logger
from mobile_orchestrator.state import HarnessState, ReviewFinding
from mobile_orchestrator.telemetry import CostMeter, from_anthropic_usage

log = get_logger(__name__)

_JSON_FENCE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)

# Diff size beyond which we truncate before sending to the LLM. Large diffs are
# unlikely to receive a high-quality audit (the model loses focus), and the cost
# scales linearly. 80k characters ≈ 20k tokens, leaving plenty of headroom on the
# 200k context window for the response and the system prompt.
_MAX_DIFF_CHARS = 80_000

_VALID_SEVERITIES = {"critical", "high", "medium", "low"}
_VALID_CATEGORIES = {
    "security",
    "performance",
    "state-mgmt",
    "error-handling",
    "anti-pattern",
}


class _Finding(BaseModel):
    model_config = ConfigDict(extra="ignore", coerce_numbers_to_str=False)

    severity: str
    category: str
    file: str = ""
    line: int = 0
    summary: str
    suggestion: str = ""


class _ReviewerOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    findings: list[_Finding] = Field(default_factory=list)


def _prompts() -> tuple[str, Template]:
    base = Path(__file__).parent.parent / "prompts"
    system = (base / "reviewer_system.md").read_text(encoding="utf-8")
    user_tpl = Template((base / "reviewer_user.md.j2").read_text(encoding="utf-8"))
    return system, user_tpl


def _git_diff(repo_root: str, base: str = "main") -> str:
    """Capture the full diff of the run's branch against the base.

    Falls back to ``HEAD~1..HEAD`` if the base ref isn't present (e.g., shallow
    clones in CI). Returns empty string on subprocess failure — the reviewer is
    advisory, so silent degradation is the right behavior.
    """
    for spec in (f"{base}..HEAD", "HEAD~1..HEAD"):
        proc = subprocess.run(
            ["git", "-C", repo_root, "diff", spec],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout
    return ""


def _extract_json_obj(text: str) -> dict[str, Any]:
    stripped = text.strip()
    candidates: list[str] = []
    m = _JSON_FENCE.search(stripped)
    if m:
        candidates.append(m.group(1))
    candidates.append(stripped)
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
    msg = "reviewer: response did not contain a parseable JSON object"
    raise ValueError(msg)


def _validate_response(text: str) -> list[ReviewFinding]:
    """Parse + schema-validate + filter the model's response.

    Findings with unknown severity/category are dropped (a single malformed entry
    shouldn't sink the whole batch). All-failure modes return an empty list — the
    reviewer is advisory, never blocking.
    """
    try:
        parsed = _extract_json_obj(text)
    except ValueError as exc:
        log.warning("reviewer.parse_failed", error=str(exc))
        return []
    try:
        validated = _ReviewerOutput.model_validate(parsed)
    except ValidationError as exc:
        log.warning(
            "reviewer.schema_failed",
            errors=[
                {"loc": ".".join(str(p) for p in e["loc"]), "msg": e["msg"]} for e in exc.errors()
            ],
        )
        return []

    out: list[ReviewFinding] = []
    for f in validated.findings:
        sev = f.severity.lower()
        cat = f.category.lower()
        if sev not in _VALID_SEVERITIES or cat not in _VALID_CATEGORIES:
            log.info("reviewer.dropped_finding", severity=sev, category=cat)
            continue
        item: ReviewFinding = {
            "severity": sev,
            "category": cat,
            "summary": f.summary,
        }
        if f.file:
            item["file"] = f.file
        if f.line:
            item["line"] = f.line
        if f.suggestion:
            item["suggestion"] = f.suggestion
        out.append(item)
    return out


async def _reviewer_impl(
    state: HarnessState,
    *,
    llm: Any | None = None,
) -> dict[str, Any]:
    diff = _git_diff(state.get("repo_root") or ".")
    if not diff.strip():
        log.info("reviewer.empty_diff_skip")
        return {"review_findings": []}

    truncated = len(diff) > _MAX_DIFF_CHARS
    if truncated:
        log.info("reviewer.diff_truncated", original_chars=len(diff), kept=_MAX_DIFF_CHARS)
        diff = diff[:_MAX_DIFF_CHARS]

    llm = llm if llm is not None else models.get_coder_llm()
    settings = get_settings()

    system, user_tpl = _prompts()
    user = user_tpl.render(
        jira_summary=state.get("jira_summary", ""),
        jira_description=state.get("jira_description", ""),
        acceptance_criteria=state.get("acceptance_criteria", []),
        test_plan=state.get("test_plan") or {"unit": [], "automation": []},
        files_to_modify=state.get("files_to_modify") or [],
        diff=diff,
    )
    system_blocks: list[str | dict[Any, Any]] = [
        {"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}
    ]
    try:
        response = await llm.ainvoke(
            [SystemMessage(content=system_blocks), HumanMessage(content=user)]
        )
    except Exception as exc:
        log.warning("reviewer.llm_failed", error=str(exc))
        return {"review_findings": []}

    raw = str(getattr(response, "content", response))
    findings = _validate_response(raw)

    meter = CostMeter(settings.artifact_dir_path, state["thread_id"])
    meter.record(
        node="reviewer",
        iteration=state.get("iteration_count", 0),
        model=settings.coder_model_id,
        **from_anthropic_usage(getattr(response, "usage_metadata", None)),
    )

    sev_counts = {s: sum(1 for f in findings if f["severity"] == s) for s in _VALID_SEVERITIES}
    log.info(
        "reviewer.audit_complete",
        n_findings=len(findings),
        **{f"n_{k}": v for k, v in sev_counts.items()},
    )

    return {"review_findings": findings}


async def reviewer_node(state: HarnessState) -> dict[str, Any]:
    return await _reviewer_impl(state)
