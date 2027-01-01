from __future__ import annotations

import sys
from pathlib import Path

import pytest

from alice_agent.core.agent.tools.base import ToolContext
from alice_agent.core.agent.tools.manager import ToolManager
from alice_agent.core.config.manager import ConfigManager
from alice_agent.core.mcp.manager import McpManager

SERVER_SCRIPT = '''
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("calc-server")

@mcp.tool()
def add(a: int, b: int) -> int:
    """Add two integers."""
    return a + b

@mcp.tool()
def echo_text(text: str) -> str:
    """Echo text back."""
    return f"echo:{text}"

if __name__ == "__main__":
    mcp.run()
'''


@pytest.mark.asyncio
async def test_mcp_stdio_server_discovery_and_call(tmp_path: Path) -> None:
    server_file = tmp_path / "calc_server.py"
    server_file.write_text(SERVER_SCRIPT, encoding="utf-8")
    manager = ConfigManager(root=tmp_path)
    manager.ensure_initialized()
    manager.update_section(
        "mcp",
        {
            "servers": [
                {
                    "id": "calc",
                    "name": "Calc",
                    "transport": "stdio",
                    "command": sys.executable,
                    "args": [str(server_file)],
                    "env": {},
                    "enabled": True,
                    "timeout": 20,
                }
            ]
        },
    )
    mcp_manager = McpManager(manager)
    await mcp_manager.start()
    try:
        status = mcp_manager.status()
        assert len(status) == 1
        assert status[0]["state"] == "ready", status[0]
        tool_names = {t["name"] for t in status[0]["tools"]}
        assert {"add", "echo_text"} <= tool_names
        add_tool = next(t for t in status[0]["tools"] if t["name"] == "add")
        assert "Add two integers" in add_tool["description"]
        assert set(add_tool["parameters"]["properties"]) >= {"a", "b"}

        tools = ToolManager(manager, mcp_manager=mcp_manager)
        ctx = ToolContext(config_manager=manager, workspace=tmp_path)
        # Default deferred exposure hides MCP tools until searched/activated.
        available = {t.name for t in tools.list_tools(ctx)}
        assert "mcp__calc__add" not in available
        assert "search_tools" in available and "codemode" in available
        found = tools.search_tools(ctx, "add two integers", limit=5)
        assert any(row["name"] == "mcp__calc__add" for row in found)
        ctx.event = type(
            "E",
            (),
            {
                "extras": {},
                "get_extra": lambda self, key, default=None: self.extras.get(key, default),
                "set_extra": lambda self, key, value: self.extras.__setitem__(key, value),
            },
        )()
        activated = await tools.execute("search_tools", {"query": "add integers"}, ctx)
        assert not activated.is_error and "mcp__calc__add" in activated.content
        available_after = {t.name for t in tools.list_tools(ctx)}
        assert "mcp__calc__add" in available_after
        # Direct mode still exposes everything.
        manager.update_section("tools", {"mcp_exposure": "direct"})
        available = {t.name for t in tools.list_tools(ctx)}
        assert "mcp__calc__add" in available
        # Docstring description is passed to the model's tool schema / prompt.
        schema = next(
            t for t in tools.openai_tools(ctx) if t["function"]["name"] == "mcp__calc__add"
        )
        assert "Add two integers" in schema["function"]["description"]
        assert "Add two integers" in tools.describe_tools(ctx)

        result = await tools.execute("mcp__calc__add", {"a": 2, "b": 3}, ctx)
        assert not result.is_error
        assert result.content.strip() == "5"

        result = await tools.execute("mcp__calc__echo_text", {"text": "hello"}, ctx)
        assert result.content.strip() == "echo:hello"

        # Permission deny hides MCP tool
        manager.update_section("tools", {"deny": ["mcp__calc__add"]})
        result = await tools.execute("mcp__calc__add", {"a": 2, "b": 3}, ctx)
        assert result.is_error and "不可用" in result.content
    finally:
        await mcp_manager.stop()


@pytest.mark.asyncio
async def test_mcp_outage_does_not_block_app_startup(tmp_path: Path) -> None:
    import time

    from alice_agent.app import AliceApp

    app = AliceApp(root=tmp_path)
    app.config_manager.update_section(
        "mcp",
        {
            "servers": [
                {
                    "id": "offline",
                    "name": "Offline",
                    "transport": "streamable_http",
                    "url": "http://127.0.0.1:9/mcp",
                    "headers": {},
                    "enabled": True,
                    "timeout": 1,
                }
            ]
        },
    )
    started = time.monotonic()
    await app.initialize()
    elapsed = time.monotonic() - started
    try:
        assert elapsed < 3.0
        assert app._initialized is True
        status = app.mcp_manager.status()
        assert any(row["id"] == "offline" for row in status)
    finally:
        await app.stop()
