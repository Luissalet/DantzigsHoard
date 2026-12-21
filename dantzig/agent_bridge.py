"""``/api/agent/tools`` and ``/api/agent/call``: the family's shared route over the same tools as the stdio MCP server.

The Hub's proxy (``hub_call_app``, ``hub_app_tools``, resumable errands) talks HTTP to a running app. Dantzig's tools
live in ``mcp_server.py``; this router lists and runs them in process, so the Hub, Faustus over stdio and the web app
all reach one implementation. The bearer token is ``<DATA_DIR>/mcp-token`` (the file the Hub reads)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from . import plan_proposals, service
from .hoard_link.agentkit import UnknownTool, make_agent_router
from .hoard_link.tokens import read_or_create_token

INSTRUCTIONS = ("Dantzig's Hoard: resource scheduling and product configuration with explicit constraints and verified "
                "results. Family deliveries (plan_from_parts) are idempotent by request_id; family_delivery_get returns "
                "the receipt of an earlier one.")


def _server():
    from .mcp_server import mcp      # imported on first use: it registers the configurator and the skills
    return mcp


def tool_catalog() -> list[dict[str, Any]]:
    out = []
    for info in _server()._tool_manager.list_tools():
        entry: dict[str, Any] = {"name": info.name, "description": info.description or "",
                                 "inputSchema": info.parameters or {"type": "object", "properties": {}}}
        if info.annotations is not None:
            entry["annotations"] = info.annotations.model_dump(by_alias=True, exclude_none=True)
        out.append(entry)
    return out


async def _run(name: str, arguments: dict[str, Any]) -> Any:
    from mcp.server.mcpserver import Context
    mcp = _server()
    if mcp._tool_manager.get_tool(name) is None:
        raise UnknownTool(name)
    context = Context(mcp_server=mcp, subscriptions=getattr(mcp, "_subscriptions", None))
    try:
        return await mcp._tool_manager.call_tool(name, arguments or {}, context, convert_result=False)
    except Exception as exc:  # noqa: BLE001 - give the router the tool's own error, not the MCP wrapper
        cause = exc.__cause__
        if isinstance(cause, (KeyError, ValueError, ValidationError)):
            raise cause from None
        if type(exc).__name__ == "ToolError":          # arguments that do not match the schema
            raise ValueError(str(exc)) from None
        raise


def call_tool(name: str, arguments: dict[str, Any]) -> Any:
    """Sync on purpose: the router runs it in the thread pool, so a long solve never holds the web app's loop."""
    return asyncio.run(_run(name, arguments))


def token() -> str:
    return read_or_create_token(Path(service.data_dir()) / "mcp-token")


plan_proposals.wire(call_tool)
router = make_agent_router(tools_fn=tool_catalog, call_fn=call_tool, token_fn=token, instructions=INSTRUCTIONS,
                           app_name="dantzig", data_dir=lambda: str(service.data_dir()), proposals=plan_proposals.proposals)
