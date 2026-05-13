"""Verify the LLM_BACKEND env flips ``get_router_llm`` / ``get_coder_llm``
between Anthropic and Copilot CLI without disturbing anything else.
"""

from __future__ import annotations

import pytest

from mobile_orchestrator.config import get_settings
from mobile_orchestrator.copilot_backend import CopilotCLIChatModel
from mobile_orchestrator.models import get_coder_llm, get_router_llm


def test_default_backend_is_anthropic(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_BACKEND", raising=False)
    get_settings.cache_clear()
    s = get_settings()
    assert s.llm_backend == "anthropic"


def test_copilot_backend_router_returns_copilot_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LLM_BACKEND", "copilot")
    monkeypatch.setenv("COPILOT_ROUTER_EFFORT", "low")
    get_settings.cache_clear()
    llm = get_router_llm()
    assert isinstance(llm, CopilotCLIChatModel)
    assert llm.effort == "low"


def test_copilot_backend_coder_uses_higher_effort(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LLM_BACKEND", "copilot")
    monkeypatch.setenv("COPILOT_CODER_EFFORT", "high")
    get_settings.cache_clear()
    llm = get_coder_llm()
    assert isinstance(llm, CopilotCLIChatModel)
    assert llm.effort == "high"


def test_copilot_backend_propagates_binary_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LLM_BACKEND", "copilot")
    monkeypatch.setenv("COPILOT_BINARY", "/opt/copilot/bin/copilot")
    get_settings.cache_clear()
    llm = get_router_llm()
    assert llm.binary == "/opt/copilot/bin/copilot"


def test_copilot_backend_propagates_model_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LLM_BACKEND", "copilot")
    monkeypatch.setenv("COPILOT_CODER_MODEL", "gpt-5.2")
    get_settings.cache_clear()
    llm = get_coder_llm()
    assert llm.model == "gpt-5.2"


def test_anthropic_backend_still_works(monkeypatch: pytest.MonkeyPatch) -> None:
    """The original Anthropic path is preserved for environments that have keys."""
    monkeypatch.setenv("LLM_BACKEND", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-fake-for-construction")
    get_settings.cache_clear()
    # We only check that construction succeeds and the type is right; no real call.
    llm = get_router_llm()
    assert llm.__class__.__name__ == "ChatAnthropic"
