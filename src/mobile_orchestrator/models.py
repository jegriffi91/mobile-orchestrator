"""LLM client factories.

Two callsites: the Router (cheap, fast) and the Coder (heavier). Each factory
dispatches based on ``LLM_BACKEND``:

- ``anthropic`` — ``ChatAnthropic`` via API key. Original v1 path.
- ``copilot`` — ``CopilotCLIChatModel``: shells to the GitHub Copilot CLI. Used
  when no Anthropic key is available (e.g. enterprise environments where Copilot
  is the only sanctioned LLM).

Tests override these factories with ``FakeChatModel`` / ``_FakeLLM`` via
monkeypatching ``models.get_router_llm`` / ``models.get_coder_llm``.
"""

from __future__ import annotations

from typing import Any

from mobile_orchestrator.config import Settings, get_settings


def _build_anthropic(model_id: str, *, temperature: float, max_tokens: int, api_key: str) -> Any:
    """Construct a ``ChatAnthropic`` while sidestepping its loose typing surface.

    The ``langchain-anthropic`` package shifts kwarg names between minors and exposes
    optional fields as positional-only in mypy's view; rather than fight the stubs we
    funnel through a typed builder.
    """
    from langchain_anthropic import ChatAnthropic

    kwargs: dict[str, Any] = {
        "model": model_id,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if api_key:
        kwargs["api_key"] = api_key
    return ChatAnthropic(**kwargs)


def _build_copilot(
    *,
    model: str,
    effort: str,
    binary: str,
    timeout_s: float,
) -> Any:
    from mobile_orchestrator.copilot_backend import CopilotCLIChatModel

    return CopilotCLIChatModel(
        model=model or None,
        effort=effort,
        binary=binary,
        timeout_s=timeout_s,
    )


def get_router_llm(settings: Settings | None = None) -> Any:
    """Cheap/fast model for the Router Node."""
    s = settings or get_settings()
    if s.llm_backend == "copilot":
        return _build_copilot(
            model=s.copilot_router_model,
            effort=s.copilot_router_effort,
            binary=s.copilot_binary,
            timeout_s=s.copilot_timeout_s,
        )
    return _build_anthropic(
        s.router_model_id,
        temperature=0.0,
        max_tokens=512,
        api_key=s.anthropic_api_key.get_secret_value(),
    )


def get_coder_llm(settings: Settings | None = None) -> Any:
    """Heavier model for the Coder Node (Sonnet default / Opus opt-in for Anthropic;
    medium effort by default for Copilot)."""
    s = settings or get_settings()
    if s.llm_backend == "copilot":
        return _build_copilot(
            model=s.copilot_coder_model,
            effort=s.copilot_coder_effort,
            binary=s.copilot_binary,
            timeout_s=s.copilot_timeout_s,
        )
    return _build_anthropic(
        s.coder_model_id,
        temperature=0.2,
        max_tokens=8192,
        api_key=s.anthropic_api_key.get_secret_value(),
    )
