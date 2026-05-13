"""Unit test for the test_writer node — JSON parsing, whitelist emission, NOCHANGE.

Uses ``_test_writer_impl`` directly with a ``FakeChatModel`` injected. No live
Anthropic call. The node is the TDD inversion: it drafts unit tests + a scope
whitelist BEFORE the implementation phase runs.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mobile_orchestrator.nodes.test_writer import _test_writer_impl
from mobile_orchestrator.state import NOCHANGE_SENTINEL


def _full_response(
    *,
    files: list[str],
    unit: list[str],
    automation: list[str] | None = None,
    test_diff: str = NOCHANGE_SENTINEL,
) -> str:
    return json.dumps(
        {
            "files_to_modify": files,
            "test_plan": {"unit": unit, "automation": automation or []},
            "test_diff": test_diff,
        }
    )


@pytest.mark.asyncio
async def test_test_writer_parses_full_json_response(
    frozen_state, temp_artifact_dir, fake_llm
) -> None:
    fake_llm.responses = [
        _full_response(
            files=["App/Sources/Foo.swift", "App/Sources/Bar.swift"],
            unit=[
                "FooTests.testAddsBar — covers AC#1",
                "BarTests.testRejectsZero — covers AC#2",
            ],
            test_diff="diff --git a/Tests/FooTests.swift b/Tests/FooTests.swift\n",
        )
    ]
    state = frozen_state()
    delta = await _test_writer_impl(state, llm=fake_llm)

    assert delta["files_to_modify"] == [
        "App/Sources/Foo.swift",
        "App/Sources/Bar.swift",
    ]
    assert delta["test_plan"] == {
        "unit": [
            "FooTests.testAddsBar — covers AC#1",
            "BarTests.testRejectsZero — covers AC#2",
        ],
        "automation": [],
    }
    assert delta["current_diff"].startswith("diff --git")
    assert delta["current_diff_path"] is not None
    assert Path(delta["current_diff_path"]).is_file()  # noqa: ASYNC240 - test smoke
    assert delta["_diff_origin"] == "test_writer"
    assert delta["test_writer_iterations"] == 1


@pytest.mark.asyncio
async def test_test_writer_accepts_fenced_json(frozen_state, temp_artifact_dir, fake_llm) -> None:
    body = _full_response(files=["A.swift"], unit=["ATests.testThing"])
    fake_llm.responses = [f"Some prose before.\n```json\n{body}\n```\nTrailing prose."]
    delta = await _test_writer_impl(frozen_state(), llm=fake_llm)
    assert delta["files_to_modify"] == ["A.swift"]
    assert delta["current_diff"] == NOCHANGE_SENTINEL


@pytest.mark.asyncio
async def test_test_writer_nochange_skips_artifact_write(
    frozen_state, temp_artifact_dir, fake_llm
) -> None:
    fake_llm.responses = [_full_response(files=[], unit=[], test_diff="<<NOCHANGE>>")]
    delta = await _test_writer_impl(frozen_state(), llm=fake_llm)
    assert delta["current_diff"] == NOCHANGE_SENTINEL
    assert delta["current_diff_path"] is None


@pytest.mark.asyncio
async def test_test_writer_parse_failure_yields_safe_default(
    frozen_state, temp_artifact_dir, fake_llm
) -> None:
    """Non-JSON model output → empty whitelist + empty plan + NOCHANGE diff.

    The harness keeps moving rather than crashing; the engineer sees an empty test
    plan at the review_tests gate and either rejects with feedback or hand-edits.
    """
    fake_llm.responses = ["I cannot comply with that request. Sorry!"]
    delta = await _test_writer_impl(frozen_state(), llm=fake_llm)
    assert delta["files_to_modify"] == []
    assert delta["test_plan"] == {"unit": [], "automation": []}
    assert delta["current_diff"] == NOCHANGE_SENTINEL


@pytest.mark.asyncio
async def test_test_writer_increments_iteration_counter(
    frozen_state, temp_artifact_dir, fake_llm
) -> None:
    fake_llm.responses = [_full_response(files=[], unit=[])]
    state = frozen_state(test_writer_iterations=2)
    delta = await _test_writer_impl(state, llm=fake_llm)
    assert delta["test_writer_iterations"] == 3


@pytest.mark.asyncio
async def test_test_writer_includes_human_feedback_in_user_prompt(
    frozen_state, temp_artifact_dir, fake_llm
) -> None:
    fake_llm.responses = [_full_response(files=[], unit=[])]
    state = frozen_state(human_feedback_tests="use given/when/then style please")
    await _test_writer_impl(state, llm=fake_llm)
    # FakeChatModel records each invocation's message list at calls[i].
    sent_messages = fake_llm.calls[0]
    user_text = next(m.content for m in sent_messages if getattr(m, "type", None) == "human")
    assert "given/when/then" in user_text


# ---- Pydantic schema validation -------------------------------------------------------------


@pytest.mark.asyncio
async def test_schema_failure_on_wrong_field_types_falls_back(
    frozen_state, temp_artifact_dir, fake_llm, capsys
) -> None:
    """JSON parses but the shape is wrong (files_to_modify is a dict, not a list).

    Schema validation rejects the payload, logs structured error info, and the
    harness keeps moving with safe defaults so the engineer sees an empty test
    plan at the review_tests gate instead of a crash. The structured log routes
    to stdout via structlog, hence ``capsys`` instead of ``caplog``.
    """
    fake_llm.responses = [
        json.dumps(
            {
                "files_to_modify": {"oops": "not a list"},
                "test_plan": {"unit": ["x"], "automation": []},
                "test_diff": "<<NOCHANGE>>",
            }
        )
    ]
    delta = await _test_writer_impl(frozen_state(), llm=fake_llm)
    captured = capsys.readouterr()
    assert delta["files_to_modify"] == []
    assert delta["test_plan"] == {"unit": [], "automation": []}
    assert "test_writer.schema_failed" in captured.out
    assert "files_to_modify" in captured.out  # field-level diagnostic surfaced


@pytest.mark.asyncio
async def test_schema_ignores_extra_fields(frozen_state, temp_artifact_dir, fake_llm) -> None:
    """LLMs often add commentary fields. extra='ignore' keeps the harness moving."""
    fake_llm.responses = [
        json.dumps(
            {
                "files_to_modify": ["A.swift"],
                "test_plan": {"unit": ["x"], "automation": [], "notes": "ignored"},
                "test_diff": "<<NOCHANGE>>",
                "model_reasoning": "I think we should also...",
            }
        )
    ]
    delta = await _test_writer_impl(frozen_state(), llm=fake_llm)
    assert delta["files_to_modify"] == ["A.swift"]
    assert delta["test_plan"] == {"unit": ["x"], "automation": []}


@pytest.mark.asyncio
async def test_schema_coerces_numeric_test_plan_entries(
    frozen_state, temp_artifact_dir, fake_llm
) -> None:
    """If the LLM emits numeric IDs in test_plan.unit, pydantic stringifies them
    rather than failing the whole validation."""
    fake_llm.responses = [
        json.dumps(
            {
                "files_to_modify": [],
                "test_plan": {"unit": [42, "real test"], "automation": []},
                "test_diff": "<<NOCHANGE>>",
            }
        )
    ]
    delta = await _test_writer_impl(frozen_state(), llm=fake_llm)
    assert delta["test_plan"]["unit"] == ["42", "real test"]
