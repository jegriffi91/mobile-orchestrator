"""UI validation: end-to-end flow + network + screenshot check for UI tickets.

Stub for v1: assumes acceptance criteria reference a named Maestro flow. The real wiring
maps each acceptance criterion to a verification step (``run_flow`` + one of the
``verify_network_*`` calls + a screenshot).
"""

from __future__ import annotations

from typing import Any

from mobile_orchestrator.logging import get_logger
from mobile_orchestrator.mcp_clients import ToolInvoker
from mobile_orchestrator.nodes._common import get_invoker
from mobile_orchestrator.state import HarnessState

log = get_logger(__name__)


async def _ui_validation_impl(
    state: HarnessState,
    *,
    invoker: ToolInvoker,
) -> dict[str, Any]:
    # v1 stub: run one canonical flow and propagate its pass/fail. The real
    # implementation will iterate over acceptance criteria, run named flows,
    # verify network payloads, and snapshot screens — see the plan's
    # ui_validation_node row.
    result = await invoker(
        "mobile_automator",
        "start_flow",
        {
            "platform": state.get("platform", "ios"),
            "deviceUdid": state.get("device_udid"),
            "flow": "default-ui-validation",
        },
    )
    ok = bool(result.get("passed", False))
    log.info("ui_validation.stub", ok=ok)
    return {"ui_validation_ok": ok}


async def ui_validation_node(state: HarnessState) -> dict[str, Any]:
    return await _ui_validation_impl(state, invoker=get_invoker())
