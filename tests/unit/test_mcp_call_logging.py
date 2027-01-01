from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from alice_agent.core.config.manager import ConfigManager
from alice_agent.core.mcp.manager import McpManager


class FakeWorker:
    def __init__(self, *, fail: bool = False, tool_error: bool = False) -> None:
        self.server_id = "demo"
        self.state = "ready"
        self.fail = fail
        self.tool_error = tool_error

    async def call_tool(self, tool_name, args):
        if self.fail:
            raise RuntimeError("boom")
        return SimpleNamespace(
            content=[
                SimpleNamespace(type="text", text="failed detail" if self.tool_error else "ok")
            ],
            isError=self.tool_error,
        )


@pytest.mark.asyncio
async def test_mcp_call_logs_tool_payload_and_status(tmp_path: Path, caplog) -> None:
    manager = McpManager(ConfigManager(root=tmp_path))
    manager.workers["demo"] = FakeWorker()
    with caplog.at_level(logging.INFO, logger="alice_agent.core.mcp.manager"):
        result = await manager.call_tool("demo", "get_archive_info", {"aid": "BV1QJ2Cz3Edq"})
    assert not result.is_error
    message = next(rec.getMessage() for rec in caplog.records if "MCP 调用" in rec.getMessage())
    assert "[demo]" in message
    assert "get_archive_info" in message
    assert '"aid": "BV1QJ2Cz3Edq"' in message
    assert "成功" in message
    assert "POST" not in message

    caplog.clear()
    manager.workers["demo"] = FakeWorker(fail=True)
    with caplog.at_level(logging.WARNING, logger="alice_agent.core.mcp.manager"):
        failed = await manager.call_tool("demo", "get_archive_info", {"aid": "BV1"})
    assert failed.is_error
    message = next(rec.getMessage() for rec in caplog.records if "MCP 调用" in rec.getMessage())
    assert "失败" in message and "boom" in message and '"aid": "BV1"' in message

    caplog.clear()
    manager.workers["demo"] = FakeWorker(tool_error=True)
    with caplog.at_level(logging.WARNING, logger="alice_agent.core.mcp.manager"):
        tool_error = await manager.call_tool("demo", "get_archive_info", {})
    assert tool_error.is_error
    message = next(rec.getMessage() for rec in caplog.records if "MCP 调用" in rec.getMessage())
    assert "失败" in message and "failed detail" in message
