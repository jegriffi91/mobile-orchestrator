"""S7: build_node must fail loud when required iOS build config is missing.

The previous implementation silently dropped ``scheme`` if ``IOS_SCHEME=""`` and
relied on xcodebuild emitting an inscrutable error deep in the build log. We now
fail at the node boundary so the engineer sees the missing-config message
directly.
"""

from __future__ import annotations

import pytest

from mobile_orchestrator.config import get_settings
from mobile_orchestrator.nodes.build import _build_impl


@pytest.mark.asyncio
async def test_ios_build_without_scheme_raises_configuration_error(
    frozen_state, fake_invoker, temp_artifact_dir, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When ``IOS_SCHEME`` is unset for an iOS build, build_node must raise
    a clear error before invoking the MCP."""
    monkeypatch.setenv("IOS_SCHEME", "")
    get_settings.cache_clear()
    state = frozen_state(platform="ios")
    with pytest.raises(ValueError, match=r"IOS_SCHEME|scheme"):
        await _build_impl(state, invoker=fake_invoker)
    # Verify we did NOT issue a build call before failing.
    assert not any(c[1] == "start_build" for c in fake_invoker.calls)


@pytest.mark.asyncio
async def test_ios_build_with_scheme_proceeds(
    frozen_state, fake_invoker, temp_artifact_dir, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("IOS_SCHEME", "MyScheme")
    get_settings.cache_clear()
    fake_invoker.responses = {
        ("mobile_automator", "start_build"): [{"taskId": "T-OK"}],
        ("mobile_automator", "poll_task_status"): [{"status": "done"}],
        ("mobile_automator", "get_task_result"): [{"passed": True, "output": "Build OK\n"}],
    }
    state = frozen_state(platform="ios")
    delta = await _build_impl(state, invoker=fake_invoker)
    assert delta["build_success"] is True
    # And the scheme was actually passed.
    start_call = next(c for c in fake_invoker.calls if c[1] == "start_build")
    assert start_call[2].get("scheme") == "MyScheme"


@pytest.mark.asyncio
async def test_android_build_does_not_require_scheme(
    frozen_state, fake_invoker, temp_artifact_dir, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Android builds use ``module`` + ``variant``, not ``scheme``."""
    monkeypatch.setenv("IOS_SCHEME", "")
    get_settings.cache_clear()
    fake_invoker.responses = {
        ("mobile_automator", "start_build"): [{"taskId": "T-AND"}],
        ("mobile_automator", "poll_task_status"): [{"status": "done"}],
        ("mobile_automator", "get_task_result"): [{"passed": True, "output": "Build OK\n"}],
    }
    state = frozen_state(platform="android")
    delta = await _build_impl(state, invoker=fake_invoker)
    assert delta["build_success"] is True
