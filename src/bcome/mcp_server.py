"""`bcome mcp`: the tools of `mcp_tools` served over stdio with the official MCP SDK (D36, D48).

The SDK is an optional extra (`bcome-eks[mcp]`), imported only here and only when serving, so the core
install and ordinary startup don't pay for it.
"""
from __future__ import annotations

import json
from typing import Any

from bcome import __version__
from bcome.errors import BcomeError
from bcome.mcp_tools import AgentTools


def build_server(tools: AgentTools) -> Any:
    """The SDK's low-level server: schemas come from bcome's own data, not from Python signatures."""
    import anyio
    import mcp.types as types
    from mcp.server.lowlevel import Server

    read_only = types.ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True,
                                      openWorldHint=True)

    async def list_tools(ctx: Any, params: Any) -> Any:
        return types.ListToolsResult(tools=[
            types.Tool(name=s.name, title=s.title, description=s.description, inputSchema=s.input_schema,
                       outputSchema={"type": "object"}, annotations=read_only)
            for s in tools.specs()])

    async def call_tool(ctx: Any, params: Any) -> Any:
        try:
            data = await anyio.to_thread.run_sync(tools.call, params.name, params.arguments or {})
        except BcomeError as exc:  # D8 for agents: a message and a hint, never a traceback
            text = exc.message + (f"\n→ {exc.hint}" if exc.hint else "")
            return types.CallToolResult(content=[types.TextContent(text=text)], isError=True)
        text = json.dumps(data, default=str)
        return types.CallToolResult(content=[types.TextContent(text=text)], structuredContent=json.loads(text))

    instructions = (f"bcome: read-only answers about Kubernetes environments as this team describes them "
                    f"({', '.join(tools.environments)}). When something is wrong, call status first, then explain "
                    f"the paths it names. find turns a name into a path; query asks one question of many places.")
    return Server("bcome", version=__version__, instructions=instructions,
                  on_list_tools=list_tools, on_call_tool=call_tool)


def serve(tools: AgentTools) -> None:
    """Serve over the process's stdin and stdout until the client goes away."""
    import anyio
    from mcp.server.stdio import stdio_server

    server = build_server(tools)

    async def main() -> None:
        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())
    anyio.run(main)
