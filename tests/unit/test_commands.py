from __future__ import annotations

import pytest

from alice_agent.core.agent.prompt import build_messages
from alice_agent.core.commands import parse_command, split_argv


def test_parse_command_prefixes_mentions_and_argv() -> None:
    assert parse_command("/help") == ("help", "", "/")
    assert parse_command("@普拉娜 /remember session 我喜欢简短") == (
        "remember",
        "session 我喜欢简短",
        "/",
    )
    assert parse_command("！status", ["/", "！"]) == ("status", "", "！")
    assert parse_command("普通消息 /help") is None
    assert parse_command("   ") is None
    assert split_argv('agent "多个 词"') == ["agent", "多个 词"]


def test_build_messages_skips_command_messages() -> None:
    history = [
        {
            "role": "user",
            "content": "/help",
            "meta": {"exclude_from_context": True, "command": "help"},
        },
        {
            "role": "assistant",
            "content": "可用指令...",
            "meta": {"exclude_from_context": True, "command_result": True},
        },
        {"role": "user", "content": "帮我研判稿件", "meta": {}},
        {"role": "assistant", "content": "好的", "meta": {}},
    ]
    messages = build_messages("system", history, "继续")
    joined = "\n".join(str(m.get("content")) for m in messages)
    assert "/help" not in joined
    assert "可用指令" not in joined
    assert "帮我研判稿件" in joined


@pytest.mark.asyncio
async def test_mcp_command_lists_tools_and_descriptions() -> None:
    from types import SimpleNamespace

    from alice_agent.core.commands.base import CommandContext
    from alice_agent.core.commands.builtin import cmd_mcp

    class FakeMcp:
        def status(self):
            return [
                {
                    "id": "bilibili-backend",
                    "name": "bilibili-backend",
                    "transport": "streamable_http",
                    "state": "ready",
                    "error": "",
                    "tools": [
                        {
                            "name": "get_archive_info",
                            "full_name": "mcp__bilibili-backend__get_archive_info",
                            "description": "根据 aid/bvid 获取稿件基础信息",
                        },
                        {
                            "name": "get_archive_reports",
                            "full_name": "mcp__bilibili-backend__get_archive_reports",
                            "description": "查询稿件举报记录",
                        },
                    ],
                }
            ]

    runtime = SimpleNamespace(tool_manager=SimpleNamespace(mcp_manager=FakeMcp()))
    ctx = CommandContext(
        name="mcp",
        args="",
        argv=[],
        event=None,
        config_manager=None,
        session_store=None,
        session={},
        is_admin=True,
        runtime=runtime,
    )
    result = await cmd_mcp(ctx)
    assert "bilibili-backend" in result.content
    assert "mcp__bilibili-backend__get_archive_info" in result.content
    assert "根据 aid/bvid 获取稿件基础信息" in result.content
    assert "查询稿件举报记录" in result.content

    detail_ctx = CommandContext(
        **{**ctx.__dict__, "args": "bilibili-backend", "argv": ["bilibili-backend"]}
    )
    detail = await cmd_mcp(detail_ctx)
    assert "get_archive_info" in detail.content
