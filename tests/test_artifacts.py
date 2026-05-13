"""Artifact-writer tests — including the path-traversal defense."""

from __future__ import annotations

from pathlib import Path

import pytest

from mobile_orchestrator.artifacts import (
    iter_dir,
    run_dir,
    write_artifact,
    write_json_artifact,
)


def test_write_artifact_under_iter_dir(tmp_path: Path) -> None:
    path = write_artifact(tmp_path, "MOB-1", 1, "build.log", "hello")
    assert path.parent.name == "iter-1"
    assert path.read_text(encoding="utf-8") == "hello"


def test_write_artifact_bytes(tmp_path: Path) -> None:
    path = write_artifact(tmp_path, "MOB-2", 0, "screen.png", b"\x89PNG")
    assert path.read_bytes().startswith(b"\x89PNG")


def test_write_json_artifact(tmp_path: Path) -> None:
    path = write_json_artifact(tmp_path, "MOB-3", 2, "summary.json", {"a": 1, "b": [1, 2]})
    assert path.read_text(encoding="utf-8").startswith("{")


@pytest.mark.parametrize(
    "thread_id",
    [
        "../escape",
        "foo/bar",
        "with space",
        "a/../b",
        "tab\there",
        "",
        ".",
        "..",
        "...",
    ],
)
def test_unsafe_thread_id_rejected(tmp_path: Path, thread_id: str) -> None:
    """S5: in addition to obvious path escapes, the bare ``.`` / ``..`` / ``...`` /
    empty-string tokens are now rejected. ``.`` previously resolved to the artifact
    root itself, which mingled all runs into the shared root directory."""
    with pytest.raises(ValueError, match="unsafe"):
        iter_dir(tmp_path, thread_id, 0)


def test_run_dir_rejects_unsafe(tmp_path: Path) -> None:
    """``run_dir`` shares the same validator and must reject the same set."""
    for token in ("", ".", "..", "../escape"):
        with pytest.raises(ValueError, match="unsafe"):
            run_dir(tmp_path, token)


def test_legitimate_hidden_name_allowed(tmp_path: Path) -> None:
    """``.hidden`` (with content after the dot) is still legal — it's a name, not a
    traversal token."""
    d = iter_dir(tmp_path, ".hidden", 0)
    assert d.exists()


@pytest.mark.parametrize("name", ["../foo", "a/b", "with space"])
def test_unsafe_artifact_name_rejected(tmp_path: Path, name: str) -> None:
    with pytest.raises(ValueError, match="unsafe"):
        write_artifact(tmp_path, "MOB-OK", 0, name, "x")


def test_negative_iteration_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="iteration"):
        iter_dir(tmp_path, "MOB-OK", -1)


def test_run_dir(tmp_path: Path) -> None:
    d = run_dir(tmp_path, "MOB-RD")
    assert d.is_dir() and d.name == "MOB-RD"
