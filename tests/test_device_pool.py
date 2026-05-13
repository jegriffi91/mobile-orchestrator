"""S6: simulator UDIDs must be reserved atomically so two parallel runs don't
both grab the same device.

We use ``O_CREAT | O_EXCL`` on a sidecar file under ``${WORKTREE_ROOT}/.devices/``;
the first writer wins. Release on teardown.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from mobile_orchestrator.device_pool import (
    list_reserved,
    release_device,
    reserve_device,
)


def test_reserve_then_release_round_trip(tmp_path: Path) -> None:
    assert reserve_device("UDID-1", tmp_path) is True
    assert "UDID-1" in list_reserved(tmp_path)
    release_device("UDID-1", tmp_path)
    assert "UDID-1" not in list_reserved(tmp_path)


def test_double_reserve_fails(tmp_path: Path) -> None:
    assert reserve_device("UDID-X", tmp_path) is True
    assert reserve_device("UDID-X", tmp_path) is False


def test_release_missing_is_no_op(tmp_path: Path) -> None:
    release_device("never-reserved", tmp_path)  # no exception


def test_two_distinct_udids_can_be_reserved(tmp_path: Path) -> None:
    assert reserve_device("UDID-A", tmp_path) is True
    assert reserve_device("UDID-B", tmp_path) is True


def test_reserve_rejects_traversal(tmp_path: Path) -> None:
    """The udid is interpolated into a filename — reject path-traversal tokens."""
    with pytest.raises(ValueError):
        reserve_device("../escape", tmp_path)
    with pytest.raises(ValueError):
        reserve_device("a/b", tmp_path)
