"""Tests for the macOS notification module.

Notifications are best-effort: failures must NEVER raise into the calling node.
Tests cover the success path (osascript called with the right args), the
not-on-mac fallback (silent log), and the failure-is-swallowed contract.
"""

from __future__ import annotations

import pytest

from mobile_orchestrator import notify as notify_module


@pytest.mark.asyncio
async def test_notify_invokes_default_notifier(monkeypatch: pytest.MonkeyPatch) -> None:
    """The exported ``notify(...)`` dispatches to the module-level ``_notifier``."""
    captured: list[tuple[str, str, str]] = []

    async def fake(title: str, body: str, kind: str) -> None:
        captured.append((title, body, kind))

    monkeypatch.setattr(notify_module, "_notifier", fake)
    await notify_module.notify("Title", "Body text", kind="pause")
    assert captured == [("Title", "Body text", "pause")]


@pytest.mark.asyncio
async def test_notify_swallows_exceptions(monkeypatch: pytest.MonkeyPatch) -> None:
    """Notifier failures must not propagate — a broken notification never
    breaks the run."""

    async def boom(*_a: object, **_kw: object) -> None:
        raise RuntimeError("simulated osascript failure")

    monkeypatch.setattr(notify_module, "_notifier", boom)
    # Should NOT raise.
    await notify_module.notify("t", "b", kind="success")


@pytest.mark.asyncio
async def test_osascript_notifier_skips_when_binary_absent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Linux / minimal images don't have osascript; default backend just no-ops."""
    monkeypatch.setattr(notify_module, "_which", lambda _: None)
    spawned: list = []
    monkeypatch.setattr(notify_module, "_run_osascript", lambda *a, **k: spawned.append(a))
    await notify_module._osascript_notifier("t", "b", "success")
    assert spawned == []


@pytest.mark.asyncio
async def test_osascript_notifier_calls_subprocess_when_available(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spawned: list[tuple[str, str, str]] = []

    async def fake_run(title: str, body: str, kind: str) -> None:
        spawned.append((title, body, kind))

    monkeypatch.setattr(notify_module, "_which", lambda _: "/usr/bin/osascript")
    monkeypatch.setattr(notify_module, "_run_osascript", fake_run)
    await notify_module._osascript_notifier("Run paused", "MOB-1 ready", "pause")
    assert spawned == [("Run paused", "MOB-1 ready", "pause")]
