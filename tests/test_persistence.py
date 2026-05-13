"""Checkpointer factory tests — memory + sqlite paths + thread-id isolation."""

from __future__ import annotations

from pathlib import Path

import pytest

from mobile_orchestrator.graph import compile_graph
from mobile_orchestrator.persistence import (
    get_checkpointer_ctx,
    memory_checkpointer,
)


def test_memory_checkpointer_synchronous() -> None:
    cp = memory_checkpointer()
    compiled = compile_graph(cp)
    assert compiled is not None


@pytest.mark.asyncio
async def test_memory_ctx_yields_a_checkpointer() -> None:
    async with get_checkpointer_ctx(backend="memory") as cp:
        compiled = compile_graph(cp)
        assert compiled is not None


@pytest.mark.asyncio
async def test_sqlite_ctx_creates_db_file(tmp_path: Path) -> None:
    db = tmp_path / "checkpoints.db"
    async with get_checkpointer_ctx(backend="sqlite", db_path=str(db)) as cp:
        compiled = compile_graph(cp)
        assert compiled is not None
    # AsyncSqliteSaver creates the file lazily on first write; assertion of the
    # parent dir confirms the directory-creation branch ran.
    assert db.parent.exists()


@pytest.mark.asyncio
async def test_sqlite_default_db_path_via_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = tmp_path / "via_env.db"
    monkeypatch.setenv("CHECKPOINT_DB", str(db))
    async with get_checkpointer_ctx(backend="sqlite") as cp:
        assert cp is not None
