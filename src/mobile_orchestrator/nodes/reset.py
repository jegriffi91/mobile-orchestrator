"""Reset: clear ephemeral state keys before the next Coder draft.

Persistent + accumulating keys (including the oscillation primitives) are preserved.
``ast_context`` is intentionally preserved across iterations (see Risk #1 in the plan).
"""

from __future__ import annotations

from typing import Any

from mobile_orchestrator.logging import get_logger
from mobile_orchestrator.state import EPHEMERAL_KEYS, HarnessState

log = get_logger(__name__)


async def reset_node(state: HarnessState) -> dict[str, Any]:
    log.info(
        "reset.clear_ephemerals",
        iteration=state.get("iteration_count", 0),
        keys=sorted(EPHEMERAL_KEYS),
    )
    return dict.fromkeys(EPHEMERAL_KEYS)
