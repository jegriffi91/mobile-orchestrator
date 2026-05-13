"""Disk-backed artifact writer.

Build logs, test stdout, UI hierarchy dumps, and screenshots are MB-to-GB-sized.
Inlining them into state would balloon the checkpointer. Instead, this module writes
them under ``${ARTIFACT_DIR}/${thread_id}/iter-${n}/<kind>.<ext>`` and returns the path.

Path validation is deliberate: defends against CVE-2026-34070-style path traversal even
when filenames come from upstream tools that might one day pass attacker-controlled input.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

_SAFE_NAME = re.compile(r"^[A-Za-z0-9._-]+$")
# Bare traversal tokens that match _SAFE_NAME but still resolve outside the intended
# child directory. ``.`` collapses to the parent, ``..`` escapes, ``...``-style strings
# are filesystem-legal but never legitimate JIRA keys.
_FORBIDDEN_TOKENS = frozenset({"", ".", "..", "...", "...."})


def _safe(component: str, kind: str) -> str:
    if component in _FORBIDDEN_TOKENS or not _SAFE_NAME.match(component):
        msg = f"unsafe {kind!r}: {component!r}"
        raise ValueError(msg)
    return component


def iter_dir(artifact_root: Path, thread_id: str, iteration: int) -> Path:
    """Return the iteration directory, creating it if needed. Validates path safety."""
    root = artifact_root.expanduser().resolve()
    tid = _safe(thread_id, "thread_id")
    if iteration < 0:
        msg = f"iteration must be >= 0, got {iteration}"
        raise ValueError(msg)
    target = (root / tid / f"iter-{iteration}").resolve()
    if not str(target).startswith(str(root) + "/") and target != root:
        msg = f"artifact path escaped root: {target}"
        raise ValueError(msg)
    target.mkdir(parents=True, exist_ok=True)
    return target


def write_artifact(
    artifact_root: Path,
    thread_id: str,
    iteration: int,
    name: str,
    content: bytes | str,
) -> Path:
    """Write ``content`` under the iteration directory. Returns the absolute path."""
    safe_name = _safe(name, "name")
    target = iter_dir(artifact_root, thread_id, iteration) / safe_name
    if isinstance(content, str):
        target.write_text(content, encoding="utf-8")
    else:
        target.write_bytes(content)
    return target


def write_json_artifact(
    artifact_root: Path,
    thread_id: str,
    iteration: int,
    name: str,
    payload: Any,
) -> Path:
    text = json.dumps(payload, indent=2, sort_keys=True, default=str)
    return write_artifact(artifact_root, thread_id, iteration, name, text)


def run_dir(artifact_root: Path, thread_id: str) -> Path:
    """Return the per-thread run directory (parent of ``iter-*`` subdirs)."""
    root = artifact_root.expanduser().resolve()
    tid = _safe(thread_id, "thread_id")
    target = (root / tid).resolve()
    if not str(target).startswith(str(root) + "/") and target != root:
        msg = f"artifact path escaped root: {target}"
        raise ValueError(msg)
    target.mkdir(parents=True, exist_ok=True)
    return target
