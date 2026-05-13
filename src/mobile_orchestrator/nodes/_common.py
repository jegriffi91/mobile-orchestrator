"""Shared helpers for node modules.

The two big patterns: (1) ``invoker`` injection so tests can replace the live MCP call
boundary, and (2) failure-signature canonicalization so the oscillation primitives
(``stuck_counter``, ``error_signature_history``) work consistently across the build and
test nodes.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable

from mobile_orchestrator import mcp_clients
from mobile_orchestrator.mcp_clients import ToolInvoker
from mobile_orchestrator.state import HarnessState, TestFailure


def get_invoker(override: ToolInvoker | None = None) -> ToolInvoker:
    """Return ``override`` if supplied, else look up the production invoker fresh.

    The fresh lookup matters: tests patch ``mcp_clients.production_invoker`` via the
    autouse ``_no_live_mcp`` fixture; binding the function by name at import time
    would cache the original reference and silently bypass the patch.
    """
    if override is not None:
        return override
    return mcp_clients.production_invoker


def sha256_text(text: str) -> str:
    """Compute the canonical diff-hash. Strips trailing whitespace for stability."""
    return hashlib.sha256(text.rstrip().encode("utf-8")).hexdigest()


def failure_signature(failures: Iterable[TestFailure]) -> str:
    """Reduce a list of test failures to a deterministic signature.

    Joins ``<file>:<line>:<name>`` lines; identical sets of failures across iterations
    produce identical signatures (the basis for ``stuck_counter`` increment).
    """
    parts: list[str] = []
    for f in failures:
        file = f.get("file") or "?"
        line = f.get("line")
        name = f.get("name") or "?"
        parts.append(f"{file}:{line}:{name}")
    parts.sort()
    return "test|" + ("|".join(parts) if parts else "no-failures-reported")


# Tokens at the start of a line that mark a real build error. xcodebuild emits
# ``foo.swift:42:1: error: ...``; gradle and clang emit similar; CMake emits ``Error: ...``.
_ERROR_LINE_RE = re.compile(r"(?im)^.*?\berror[: ]\s*.+$")


def build_failure_signature(output: str, *, prefix: str = "build|") -> str:
    """Canonical signature for a build-stage failure, derived from build stdout/stderr.

    Strategy: pick the first line that looks like a real compiler error and hash it.
    If no such line exists, hash the trailing 1KiB of output (where most errors land).
    The result is stable for the same root cause across runs but distinct between
    different errors — so ``stuck_counter`` only trips on genuinely repeated failures.
    """
    match = _ERROR_LINE_RE.search(output or "")
    canonical = match.group(0).strip() if match else (output or "").strip()[-1024:]
    digest = hashlib.sha256(canonical.encode("utf-8", errors="replace")).hexdigest()[:16]
    return f"{prefix}{digest}"


def updated_stuck_counter(state: HarnessState, new_signature: str) -> int:
    """Return ``stuck_counter + 1`` if the new sig matches the previous, else 0."""
    history = state.get("error_signature_history", []) or []
    if history and history[-1] == new_signature:
        return state.get("stuck_counter", 0) + 1
    return 0
