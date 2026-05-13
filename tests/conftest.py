"""Pytest fixtures for unit + e2e tests.

Two design choices documented in the plan:

1. **MCP tool invokers are injected**, not patched. Tests build a ``FakeInvoker`` with
   canned responses keyed by ``(server, tool_name)`` and call node ``_impl`` functions
   directly. We never instantiate ``MultiServerMCPClient`` in unit tests.
2. **LLMs are replaced with a deterministic stub**. ``FakeChatModel`` walks a list of
   canned response strings and returns them in order. Tests assert on the resulting
   state deltas, not on prompt formatting.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from mobile_orchestrator.config import Settings, get_settings


@dataclass
class FakeAIMessage:
    """Minimal stand-in for ``langchain_core.messages.AIMessage``."""

    content: str
    id: str = "fake"


@dataclass
class FakeChatModel:
    """Deterministic LLM stub. Walks a list of response strings in order.

    Tests pass this where production code would inject a ``ChatAnthropic`` instance.
    Each ``ainvoke`` records the messages it received and returns the next canned reply
    wrapped in a ``FakeAIMessage``.
    """

    responses: list[str] = field(default_factory=list)
    calls: list[Any] = field(default_factory=list)

    async def ainvoke(self, messages: Any, **_: Any) -> FakeAIMessage:
        self.calls.append(messages)
        if not self.responses:
            return FakeAIMessage(content="")
        return FakeAIMessage(content=self.responses.pop(0))


@dataclass
class FakeInvoker:
    """Canned MCP tool responses keyed by ``(server, tool)``.

    Each key maps to a list of dicts; calls consume the list in order. After exhaustion,
    the invoker returns the last response repeatedly so loops don't crash.
    """

    responses: dict[tuple[str, str], list[dict[str, Any]]] = field(default_factory=dict)
    calls: list[tuple[str, str, dict[str, Any]]] = field(default_factory=list)

    async def __call__(
        self,
        server: str,
        name: str,
        args: dict[str, Any],
    ) -> dict[str, Any]:
        self.calls.append((server, name, dict(args)))
        key = (server, name)
        queue = self.responses.get(key) or []
        if not queue:
            return {}
        if len(queue) == 1:
            return queue[0]
        return queue.pop(0)


@pytest.fixture
def fake_llm() -> FakeChatModel:
    return FakeChatModel()


@pytest.fixture
def fake_invoker() -> FakeInvoker:
    return FakeInvoker()


@pytest.fixture
def temp_artifact_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point ``ARTIFACT_DIR`` at a tmp path and reset the settings cache.

    Also seeds ``IOS_SCHEME`` so build-node unit tests don't trip the scheme
    validation by default. Tests that specifically exercise the missing-scheme
    path override the env explicitly.
    """
    monkeypatch.setenv("ARTIFACT_DIR", str(tmp_path))
    monkeypatch.setenv("CANONICAL_REPO_PATH", str(tmp_path / "canonical"))
    monkeypatch.setenv("IOS_SCHEME", "TestScheme")
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


@pytest.fixture
def settings_override(monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    """Allow tests to mutate env, then return a fresh Settings instance."""
    get_settings.cache_clear()
    yield get_settings()
    get_settings.cache_clear()


@pytest.fixture
def frozen_state() -> Any:
    """Factory: ``state = frozen_state(jira_issue_id='MOB-1', category='logic')``.

    Builds a ``HarnessState``-shaped dict with sane defaults so each test only specifies
    the fields it actually cares about.
    """

    def _make(**overrides: Any) -> dict[str, Any]:
        base: dict[str, Any] = {
            "jira_issue_id": "MOB-TEST-1",
            "jira_summary": "Test ticket",
            "jira_description": "A test description.",
            "acceptance_criteria": [],
            "platform": "ios",
            "category": "logic",
            "repo_root": "/tmp/mobile-orchestrator-test",
            "derived_data_path": "/tmp/mobile-orchestrator-test/.derived-data",
            "device_udid": "TEST-UDID",
            "thread_id": "MOB-TEST-1",
            "messages": [],
            "commit_history": [],
            "iteration_count": 0,
            "seen_diff_hashes": [],
            "error_signature_history": [],
            "stuck_counter": 0,
        }
        base.update(overrides)
        return base

    return _make


@pytest.fixture(autouse=True)
def _set_anthropic_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """Avoid surprise live-API calls if a test accidentally drops the LLM stub."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    # Ensure settings re-read this env for tests that don't explicitly clear.
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def _no_live_mcp(monkeypatch: pytest.MonkeyPatch) -> None:
    """Block the production MCP invoker so a missing override fails loud."""
    from mobile_orchestrator import mcp_clients

    async def _refuse(*_a: Any, **_kw: Any) -> dict[str, Any]:
        msg = (
            "production_invoker called during a test. "
            "Inject a FakeInvoker via the node's _impl() function instead."
        )
        raise RuntimeError(msg)

    monkeypatch.setattr(mcp_clients, "production_invoker", _refuse)
    os.environ.setdefault("CHECKPOINT_BACKEND", "memory")
