"""S3: the Coder's system prompt is stable across iterations and across runs —
mark it with Anthropic's ``cache_control: ephemeral`` so the input token cost
is amortized.

This test inspects the SystemMessage passed to the LLM. We don't (and can't)
verify the actual cache HIT — that requires a live API call — but we verify the
``cache_control`` marker is present, which is the contract langchain-anthropic
relies on to set the Anthropic API header.
"""

from __future__ import annotations

import pytest
from langchain_core.messages import SystemMessage

from mobile_orchestrator.nodes.coder import _coder_impl
from mobile_orchestrator.state import NOCHANGE_SENTINEL


@pytest.mark.asyncio
async def test_coder_system_prompt_carries_cache_control(
    frozen_state, fake_llm, temp_artifact_dir
) -> None:
    fake_llm.responses = [NOCHANGE_SENTINEL]
    state = frozen_state(iteration_count=1)
    await _coder_impl(state, llm=fake_llm)

    messages = fake_llm.calls[0]
    system = next(m for m in messages if isinstance(m, SystemMessage))
    # Content is a list-of-blocks so the cache_control marker can attach.
    assert isinstance(system.content, list)
    cached = [b for b in system.content if isinstance(b, dict) and b.get("cache_control")]
    assert cached, "Coder system prompt must include cache_control: ephemeral"
    assert cached[0]["cache_control"] == {"type": "ephemeral"}
    # The actual text is in the block — sanity-check that the prompt body landed.
    assert "iOS engineer" in cached[0]["text"]
