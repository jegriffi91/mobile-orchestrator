"""Checkpointer factory.

``MemorySaver`` for local validation, ``AsyncSqliteSaver`` for production. Selected via
the ``CHECKPOINT_BACKEND`` env (``memory`` | ``sqlite``).

The SQLite case returns an async context manager (consumed via ``async with`` in
``graph.py``); the in-memory case returns a plain ``MemorySaver`` so test code that
doesn't want to bother with async context can call ``.compile(checkpointer=...)``
directly.
"""

from __future__ import annotations

import contextlib
import os
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path
from typing import Any

from langgraph.checkpoint.memory import MemorySaver


@asynccontextmanager
async def _memory_ctx() -> AsyncIterator[Any]:
    yield MemorySaver()


def get_checkpointer_ctx(
    *,
    backend: str | None = None,
    db_path: str | None = None,
) -> AbstractAsyncContextManager[Any]:
    """Return an async context manager that yields a configured checkpointer.

    Usage:

        async with get_checkpointer_ctx() as cp:
            graph = builder.compile(checkpointer=cp, interrupt_before=["push"])
            await graph.ainvoke(...)
    """
    backend = backend or os.getenv("CHECKPOINT_BACKEND", "memory")
    if backend == "sqlite":
        # Imported lazily so MemorySaver-only consumers don't pull aiosqlite.
        from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

        resolved = db_path or os.getenv("CHECKPOINT_DB") or "./.checkpoints/mobile_orchestrator.db"
        path = Path(resolved)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Lock down checkpoint DB perms (best-effort; ignore on filesystems without chmod).
        with contextlib.suppress(OSError):
            path.parent.chmod(0o700)
        return AsyncSqliteSaver.from_conn_string(str(path))
    return _memory_ctx()


def memory_checkpointer() -> MemorySaver:
    """Synchronous helper for tests that want a fresh MemorySaver without async."""
    return MemorySaver()
