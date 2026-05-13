"""Best-effort desktop notifications.

Fires when a run pauses for human review, when a PR opens successfully, and
when the harness gives up. All failure modes are swallowed — a broken
notification never breaks the run.

Default backend is macOS's ``osascript`` (zero infrastructure, works in tmux).
Tests / non-Mac environments override ``_notifier`` to a recording stub.
"""

from __future__ import annotations

import asyncio
import shutil
from collections.abc import Awaitable, Callable
from typing import Literal

from mobile_orchestrator.logging import get_logger

log = get_logger(__name__)

NotifyKind = Literal["pause", "success", "failure"]
Notifier = Callable[[str, str, NotifyKind], Awaitable[None]]


# Indirected for testability — patch these instead of the real shutil/asyncio calls.
def _which(name: str) -> str | None:
    return shutil.which(name)


async def _run_osascript(title: str, body: str, _kind: NotifyKind) -> None:
    """Invoke ``osascript`` to fire a Notification Center notification."""
    # Escape double-quotes minimally; AppleScript doesn't have nice escaping primitives.
    safe_title = title.replace('"', '\\"')
    safe_body = body.replace('"', '\\"')
    script = f'display notification "{safe_body}" with title "{safe_title}"'
    proc = await asyncio.create_subprocess_exec(
        "osascript",
        "-e",
        script,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    await proc.communicate()


async def _osascript_notifier(title: str, body: str, kind: NotifyKind) -> None:
    """Default notifier: silently no-op when osascript isn't on PATH."""
    if _which("osascript") is None:
        log.info("notify.no_backend", title=title, kind=kind)
        return
    await _run_osascript(title, body, kind)


# Module-level dispatch indirection. Tests override via
# ``monkeypatch.setattr(mobile_orchestrator.notify, "_notifier", fake)``.
_notifier: Notifier = _osascript_notifier


async def notify(title: str, body: str, *, kind: NotifyKind) -> None:
    """Fire a notification. Never raises."""
    try:
        await _notifier(title, body, kind)
    except Exception as exc:
        log.warning("notify.failed", error=str(exc), title=title, kind=kind)
