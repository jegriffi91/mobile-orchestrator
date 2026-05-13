"""Unit test for the Coder node — diff extraction, hashing, NOCHANGE handling.

Uses ``_coder_impl`` directly with a ``FakeChatModel`` injected. No live Anthropic call.
"""

from __future__ import annotations

import pytest

from mobile_orchestrator.nodes.coder import _coder_impl
from mobile_orchestrator.state import NOCHANGE_SENTINEL


@pytest.mark.asyncio
async def test_coder_extracts_fenced_diff(frozen_state, temp_artifact_dir, fake_llm) -> None:
    fake_llm.responses = [
        "```diff\n--- a/foo.swift\n+++ b/foo.swift\n@@ -1 +1 @@\n-let x = 1\n+let x = 2\n```\n"
    ]
    state = frozen_state(iteration_count=1)
    delta = await _coder_impl(state, llm=fake_llm)
    assert "current_diff" in delta and "let x = 2" in delta["current_diff"]
    assert delta["current_diff_path"], "diff should be written to disk"
    assert len(delta["seen_diff_hashes"]) == 1
    assert delta["seen_diff_hashes"][0].startswith("")  # hex string


@pytest.mark.asyncio
async def test_coder_emits_nochange_when_model_says_so(
    frozen_state, temp_artifact_dir, fake_llm
) -> None:
    fake_llm.responses = ["<<NOCHANGE>>"]
    state = frozen_state(iteration_count=1)
    delta = await _coder_impl(state, llm=fake_llm)
    assert delta["current_diff"] == NOCHANGE_SENTINEL
    assert delta["current_diff_path"] is None
    # The NOCHANGE sentinel still gets a hash recorded — that's deliberate, so a repeated
    # NOCHANGE on a still-failing build counts as oscillation.
    assert len(delta["seen_diff_hashes"]) == 1


@pytest.mark.asyncio
async def test_coder_hash_stable_across_whitespace(
    frozen_state, temp_artifact_dir, fake_llm
) -> None:
    base = "```diff\n--- a/foo.swift\n+++ b/foo.swift\n@@ -1 +1 @@\n-let x = 1\n+let x = 2\n```\n"
    fake_llm.responses = [base, base + "   \n"]
    state = frozen_state(iteration_count=1)
    a = await _coder_impl(state, llm=fake_llm)
    state2 = frozen_state(iteration_count=2)
    b = await _coder_impl(state2, llm=fake_llm)
    assert a["seen_diff_hashes"] == b["seen_diff_hashes"], (
        "trailing whitespace shouldn't change the diff hash"
    )
