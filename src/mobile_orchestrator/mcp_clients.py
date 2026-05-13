"""MCP client wiring via ``langchain-mcp-adapters``.

Four MCP servers are bundled into a single ``MultiServerMCPClient``: mobile-automator
(HTTP bridge), iOS-GraphRAG (Python stdio), Atlassian (uvx stdio), Figma (npx stdio).

Production callsites use ``invoke_tool(server, name, args)`` which fetches the tool by
name and calls it. **Tests should NOT instantiate this client** — they inject a
canned tool-invoker callable per the architectural-decoupling pattern documented in
the project plan's testing strategy.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from functools import lru_cache
from typing import Any, cast

from mobile_orchestrator.config import Settings, get_settings

# A tool-invoker is the boundary tests stub out. Signature:
#     async def invoker(server: str, name: str, args: dict) -> dict
ToolInvoker = Callable[[str, str, dict[str, Any]], Awaitable[dict[str, Any]]]


def _server_config(settings: Settings) -> dict[str, dict[str, Any]]:
    """Build the ``MultiServerMCPClient`` config dict from settings.

    Kept in its own function so tests can call it without touching the live client.
    """
    return {
        "mobile_automator": {
            "transport": "streamable_http",
            "url": settings.mobile_automator_url,
        },
        "ios_graphrag": {
            "transport": "stdio",
            "command": "python",
            "args": [settings.ios_graphrag_server] if settings.ios_graphrag_server else [],
            "env": (
                {"GRAPH_DB_PATH": settings.ios_graphrag_db_path}
                if settings.ios_graphrag_db_path
                else {}
            ),
        },
        "atlassian": {
            "transport": "stdio",
            "command": "uvx",
            "args": ["mcp-atlassian"],
            "env": {
                "JIRA_URL": settings.jira_url,
                "JIRA_API_TOKEN": settings.jira_api_token.get_secret_value(),
                "JIRA_USER_EMAIL": settings.jira_user_email,
            },
        },
        "figma": {
            "transport": "stdio",
            "command": "npx",
            "args": ["-y", "figma-mcp"],
            "env": {"FIGMA_TOKEN": settings.figma_token.get_secret_value()},
        },
    }


@lru_cache(maxsize=1)
def _client_for_settings(_settings_id: int) -> Any:
    """Cached client; keyed on the id() of the Settings to allow test fixture overrides."""
    from langchain_mcp_adapters.client import MultiServerMCPClient

    # langchain-mcp-adapters' connection union is exhaustive and version-sensitive; the
    # constructor accepts a plain dict at runtime even when stubs claim otherwise.
    config = cast(Any, _server_config(get_settings()))
    return MultiServerMCPClient(config)


async def _get_tool(server: str, name: str) -> Any:
    client = _client_for_settings(id(get_settings()))
    tools = await client.get_tools()
    # Different MCP adapter versions namespace tools differently. Try the common forms.
    candidates = (name, f"{server}__{name}", f"{server}.{name}")
    for t in tools:
        if t.name in candidates:
            return t
    msg = f"tool not found: server={server!r} name={name!r}"
    raise LookupError(msg)


async def production_invoker(
    server: str,
    name: str,
    args: dict[str, Any],
) -> dict[str, Any]:
    """Default invoker — live MCP call.

    Returns a ``dict`` on success. If the MCP adapter hands us a JSON-encoded string
    (some transports do this for ``ContentBlock`` payloads), parse it. Anything else
    (non-dict, non-JSON-string) is a contract violation and raises ``TypeError`` rather
    than silently wrapping — wrapping previously hid drift where downstream
    ``.get("passed")`` lookups returned ``None`` and coerced to ``False``.
    """
    import json

    tool = await _get_tool(server, name)
    result = await tool.ainvoke(args)
    if isinstance(result, dict):
        return result
    if isinstance(result, str):
        try:
            parsed = json.loads(result)
        except json.JSONDecodeError as exc:
            msg = (
                f"MCP tool {server}__{name} returned a non-dict, non-JSON string "
                f"(contract violation). First 200 chars: {result[:200]!r}"
            )
            raise TypeError(msg) from exc
        if not isinstance(parsed, dict):
            msg = (
                f"MCP tool {server}__{name} returned JSON-encoded {type(parsed).__name__}, "
                f"expected dict (contract violation)."
            )
            raise TypeError(msg)
        return parsed
    msg = (
        f"MCP tool {server}__{name} returned {type(result).__name__}, "
        f"expected dict (contract violation)."
    )
    raise TypeError(msg)
