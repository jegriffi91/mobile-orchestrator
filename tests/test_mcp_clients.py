"""C7: ``production_invoker`` must raise on non-dict responses rather than
silently wrapping them in ``{"raw": ...}``.

The wrap-and-continue pattern hid contract drift: every downstream ``result.get("passed")``
turned into ``None`` (interpreted as ``False``) without surfacing the upstream issue.
"""

from __future__ import annotations

import json

import pytest

from mobile_orchestrator import mcp_clients

# Capture the real invoker at module import time, before the autouse
# ``_no_live_mcp`` fixture replaces it. These tests need to exercise the
# production code path itself, not the test refusal.
_real_invoker = mcp_clients.production_invoker


class _FakeTool:
    name = "fake"

    def __init__(self, result: object) -> None:
        self._result = result

    async def ainvoke(self, _args: object) -> object:
        return self._result


@pytest.mark.asyncio
async def test_production_invoker_returns_dict_unchanged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    expected = {"passed": True, "output": "ok"}

    async def fake_get_tool(_server: str, _name: str) -> object:
        return _FakeTool(expected)

    monkeypatch.setattr(mcp_clients, "_get_tool", fake_get_tool)
    real_invoker = _real_invoker
    out = await real_invoker("mobile_automator", "start_build", {})
    assert out == expected


@pytest.mark.asyncio
async def test_production_invoker_parses_json_string_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If the MCP returns a JSON-encoded string (some adapters do), parse it
    rather than wrapping. Real-world responses from langchain-mcp-adapters
    sometimes come back as serialized text."""
    expected = {"taskId": "T-1", "status": "pending"}

    async def fake_get_tool(_server: str, _name: str) -> object:
        return _FakeTool(json.dumps(expected))

    monkeypatch.setattr(mcp_clients, "_get_tool", fake_get_tool)
    out = await _real_invoker("mobile_automator", "start_build", {})
    assert out == expected


@pytest.mark.asyncio
async def test_production_invoker_raises_on_non_dict_non_json_string(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Plain-text non-JSON responses are a contract violation and must raise."""

    async def fake_get_tool(_server: str, _name: str) -> object:
        return _FakeTool("just some text, definitely not json")

    monkeypatch.setattr(mcp_clients, "_get_tool", fake_get_tool)
    with pytest.raises(TypeError, match=r"non-dict|contract"):
        await _real_invoker("ios_graphrag", "global_codebase_search", {})


@pytest.mark.asyncio
async def test_production_invoker_raises_on_non_string_non_dict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_get_tool(_server: str, _name: str) -> object:
        return _FakeTool([1, 2, 3])

    monkeypatch.setattr(mcp_clients, "_get_tool", fake_get_tool)
    with pytest.raises(TypeError):
        await _real_invoker("mobile_automator", "list_devices", {})
