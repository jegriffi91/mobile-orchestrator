"""Unit tests for the reviewer node — JSON parsing, severity filtering, no-blocking.

The reviewer is the v2 red-team auditor that runs between preflight and push.
Findings are advisory; the node must NEVER return a Command goto and must always
fall through to push, even on LLM/parse/schema failure.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from mobile_orchestrator.nodes import reviewer as rv_module
from mobile_orchestrator.nodes.reviewer import _reviewer_impl, _validate_response


def _finding(
    *,
    severity: str = "high",
    category: str = "security",
    file: str = "App/Foo.swift",
    line: int = 42,
    summary: str = "Hardcoded credential",
    suggestion: str = "Read from Keychain",
) -> dict[str, Any]:
    return {
        "severity": severity,
        "category": category,
        "file": file,
        "line": line,
        "summary": summary,
        "suggestion": suggestion,
    }


# ---- _validate_response (pure-function smoke) -----------------------------------------------


def test_validate_strips_unknown_severity() -> None:
    raw = json.dumps({"findings": [_finding(severity="catastrophic")]})
    out = _validate_response(raw)
    assert out == []


def test_validate_strips_unknown_category() -> None:
    raw = json.dumps({"findings": [_finding(category="vibes")]})
    out = _validate_response(raw)
    assert out == []


def test_validate_keeps_mixed_findings_drops_bad_ones() -> None:
    raw = json.dumps(
        {
            "findings": [
                _finding(severity="critical", summary="A"),
                _finding(severity="bogus", summary="B"),  # dropped
                _finding(severity="low", summary="C"),
            ]
        }
    )
    out = _validate_response(raw)
    summaries = [f["summary"] for f in out]
    assert summaries == ["A", "C"]


def test_validate_accepts_fenced_json() -> None:
    body = json.dumps({"findings": [_finding(summary="fenced")]})
    raw = f"Some prose.\n```json\n{body}\n```"
    out = _validate_response(raw)
    assert len(out) == 1
    assert out[0]["summary"] == "fenced"


def test_validate_parse_failure_returns_empty() -> None:
    out = _validate_response("not json, just chatter")
    assert out == []


def test_validate_schema_failure_returns_empty() -> None:
    # findings as a dict instead of a list — pydantic rejects, we fall back
    raw = json.dumps({"findings": {"wrong": "shape"}})
    out = _validate_response(raw)
    assert out == []


# ---- Node behavior --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_reviewer_skips_when_diff_is_empty(
    frozen_state, monkeypatch: pytest.MonkeyPatch, fake_llm
) -> None:
    monkeypatch.setattr(rv_module, "_git_diff", lambda *_a, **_k: "")
    delta = await _reviewer_impl(frozen_state(), llm=fake_llm)
    assert delta == {"review_findings": []}
    # LLM was never called.
    assert fake_llm.calls == []


@pytest.mark.asyncio
async def test_reviewer_populates_findings_on_clean_response(
    frozen_state, temp_artifact_dir, monkeypatch: pytest.MonkeyPatch, fake_llm
) -> None:
    monkeypatch.setattr(rv_module, "_git_diff", lambda *_a, **_k: "diff --git a/x b/x\n@@\n")
    fake_llm.responses = [
        json.dumps(
            {
                "findings": [
                    _finding(severity="critical", category="security", summary="Token in log"),
                    _finding(severity="medium", category="performance", summary="Sync IO"),
                ]
            }
        )
    ]
    delta = await _reviewer_impl(frozen_state(), llm=fake_llm)
    assert len(delta["review_findings"]) == 2
    assert delta["review_findings"][0]["severity"] == "critical"
    assert delta["review_findings"][1]["category"] == "performance"


@pytest.mark.asyncio
async def test_reviewer_returns_empty_on_llm_exception(
    frozen_state, temp_artifact_dir, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An LLM failure must NEVER block a green-tree push. The reviewer is advisory."""
    monkeypatch.setattr(rv_module, "_git_diff", lambda *_a, **_k: "diff")

    class _ExplodingLLM:
        async def ainvoke(self, _messages: Any, **_: Any) -> Any:
            raise RuntimeError("transient network blip")

    delta = await _reviewer_impl(frozen_state(), llm=_ExplodingLLM())
    assert delta == {"review_findings": []}


@pytest.mark.asyncio
async def test_reviewer_returns_empty_on_garbage_response(
    frozen_state, temp_artifact_dir, monkeypatch: pytest.MonkeyPatch, fake_llm
) -> None:
    monkeypatch.setattr(rv_module, "_git_diff", lambda *_a, **_k: "diff")
    fake_llm.responses = ["I refuse to audit this."]
    delta = await _reviewer_impl(frozen_state(), llm=fake_llm)
    assert delta == {"review_findings": []}


@pytest.mark.asyncio
async def test_reviewer_truncates_large_diff_to_max_chars(
    frozen_state, temp_artifact_dir, monkeypatch: pytest.MonkeyPatch, fake_llm
) -> None:
    huge = "a" * (rv_module._MAX_DIFF_CHARS + 5_000)
    monkeypatch.setattr(rv_module, "_git_diff", lambda *_a, **_k: huge)
    fake_llm.responses = [json.dumps({"findings": []})]
    await _reviewer_impl(frozen_state(), llm=fake_llm)
    # The user message that the LLM saw should contain the diff but truncated.
    sent_messages = fake_llm.calls[0]
    user_text = next(m.content for m in sent_messages if getattr(m, "type", None) == "human")
    assert "aaaa" in user_text
    assert len(user_text) < rv_module._MAX_DIFF_CHARS + 10_000  # diff portion bounded
