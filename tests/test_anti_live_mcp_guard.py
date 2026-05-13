"""C5: the autouse ``_no_live_mcp`` fixture must actually fire when a node forgets
to inject a ``FakeInvoker``.

Originally ``_common.get_invoker`` imported ``production_invoker`` by NAME at module
load time, so ``monkeypatch.setattr(mcp_clients, ...)`` in the fixture didn't update
the already-bound reference and the safety net was silent.
"""

from __future__ import annotations

import pytest

from mobile_orchestrator.nodes._common import get_invoker


@pytest.mark.asyncio
async def test_default_invoker_refuses_when_test_fixture_patched_module() -> None:
    """Without an explicit override, ``get_invoker()`` must return the fixture-installed
    ``_refuse`` function (not the original production invoker), so any node test that
    accidentally omits the FakeInvoker injection fails LOUD instead of silently
    talking to the live MCP."""
    invoker = get_invoker()
    with pytest.raises(RuntimeError, match="production_invoker called during a test"):
        await invoker("mobile_automator", "start_build", {})


@pytest.mark.asyncio
async def test_explicit_override_bypasses_refusal() -> None:
    """An explicitly-injected invoker still works (the guard only fires on the default)."""

    async def fake(server: str, name: str, args: dict) -> dict:
        return {"ok": True, "server": server, "tool": name}

    invoker = get_invoker(fake)
    result = await invoker("mobile_automator", "start_build", {})
    assert result["ok"] is True
