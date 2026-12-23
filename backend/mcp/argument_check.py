"""Refuse the arguments a tool does not declare, instead of dropping them.

The SDK validates the declared arguments and silently ignores the others, at every depth. An
LLM that writes `closed` for `is_closed`, or `account_id` for `account_ids` in a report, then
reads a success: it reports a change never made, or figures that were never filtered.
"""

import json
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent


def unknown_arguments(schema: dict, value: Any, definitions: dict, path: str = "") -> list[str]:
    """Dotted names of the keys of value that the JSON schema of a tool does not declare.

    Only objects with listed properties are strict: a free dictionary accepts any key.
    definitions is the "$defs" of the whole schema. Types are not checked here (the SDK
    does), so a value of an unexpected shape simply has no unknown key.
    """
    if "$ref" in schema:
        schema = definitions.get(schema["$ref"].rsplit("/", 1)[-1], {})
    if "anyOf" in schema:
        for option in schema["anyOf"]:
            if option.get("type") != "null":
                return unknown_arguments(option, value, definitions, path)
        return []
    # A client may send a list or an object as its JSON text: the SDK parses it, so do we.
    if isinstance(value, str) and schema.get("type") != "string" and ("properties" in schema or "items" in schema):
        try:
            value = json.loads(value)
        except ValueError:
            return []
    if isinstance(value, list):
        items = schema.get("items", {})
        return [
            name
            for index, item in enumerate(value)
            for name in unknown_arguments(items, item, definitions, f"{path}{index}.")
        ]
    properties = schema.get("properties")
    if not isinstance(value, dict) or properties is None:
        return []
    names = []
    for key, item in value.items():
        if key in properties:
            names += unknown_arguments(properties[key], item, definitions, f"{path}{key}.")
        elif not schema.get("additionalProperties"):
            names.append(f"{path}{key}")
    return names


class UnknownArgumentsMiddleware:
    """MCP server middleware answering a tool error when a call carries an undeclared argument."""

    def __init__(self) -> None:
        """Start without a server: bind() gives it once the server exists."""
        self._server: MCPServer | None = None

    def bind(self, server: MCPServer) -> None:
        """Give the server whose tool schemas are the reference."""
        self._server = server

    async def __call__(self, ctx: Any, call_next: Any) -> Any:
        """Check the arguments of tools/call before the tool runs; other requests pass through."""
        if ctx.method == "tools/call" and self._server is not None:
            params = ctx.params or {}
            tools = {tool.name: tool for tool in await self._server.list_tools()}
            tool = tools.get(params.get("name"))
            if tool is not None:
                schema = tool.input_schema
                names = unknown_arguments(schema, params.get("arguments") or {}, schema.get("$defs", {}))
                if names:
                    message = (
                        f"Paramètre inconnu : {', '.join(names)}. Rien n'a été fait. "
                        f"Paramètres de {tool.name} : {', '.join(schema.get('properties', {})) or 'aucun'}."
                    )
                    return CallToolResult(content=[TextContent(type="text", text=message)], is_error=True)
        return await call_next(ctx)
