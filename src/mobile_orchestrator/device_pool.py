"""Atomic simulator-UDID reservation.

Two parallel orchestrator runs against the same device pool would otherwise both
grab the alphabetically-first matching simulator. We drop a sidecar file under
``${WORKTREE_ROOT}/.devices/<udid>`` using ``O_CREAT | O_EXCL`` so the first
writer wins; the loser tries the next candidate.

Release is deliberate — terminal nodes (push approved, human_intervention) call
``release_device`` to free the simulator for the next run.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

_SAFE_UDID = re.compile(r"^[A-Za-z0-9._-]+$")


def _udid_path(udid: str, root: Path) -> Path:
    if not _SAFE_UDID.match(udid):
        msg = f"unsafe udid for reservation: {udid!r}"
        raise ValueError(msg)
    return _reserve_dir(root) / udid


def _reserve_dir(root: Path) -> Path:
    d = root / ".devices"
    d.mkdir(parents=True, exist_ok=True)
    return d


def reserve_device(udid: str, root: Path) -> bool:
    """Try to reserve ``udid``. Returns True on success, False if already taken."""
    path = _udid_path(udid, root)
    try:
        fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return False
    os.close(fd)
    return True


def release_device(udid: str, root: Path) -> None:
    """Idempotent release."""
    try:
        path = _udid_path(udid, root)
    except ValueError:
        return
    path.unlink(missing_ok=True)


def list_reserved(root: Path) -> list[str]:
    """Return UDIDs currently held. Useful for the cleanup CLI."""
    reserve_dir = root / ".devices"
    if not reserve_dir.exists():
        return []
    return sorted(p.name for p in reserve_dir.iterdir() if p.is_file())
