from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import pytest

from alice_agent.app import AliceApp
from alice_agent.core.provider.base import ChatProvider, LLMChunk


class ScriptedProvider(ChatProvider):
    """First step calls read_file, second step summarizes the tool result."""

    def __init__(self) -> None:
        self.calls: list[list[dict[str, Any]]] = []
        self._call = 0

    async def chat_stream(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
    ) -> AsyncIterator[LLMChunk]:
        self.calls.append(messages)
        self._call += 1
        if self._call == 1:
            # Verify tool schemas were provided and AGENTS.md injected.
            assert tools and any(t["function"]["name"] == "read_file" for t in tools)
            assert any(m["role"] == "system" and "AGENTS.md" in str(m["content"]) for m in messages)
            yield LLMChunk(
                type="tool_call",
                tool_call={
                    "id": "call_1",
                    "type": "function",
                    "function": {
                        "name": "read_file",
                        "arguments": json.dumps({"path": "AGENTS.md"}),
                    },
                },
            )
            yield LLMChunk(type="done", finish_reason="tool_calls")
        else:
            tool_messages = [m for m in messages if m.get("role") == "tool"]
            assert tool_messages and "内部规范" in str(tool_messages[-1]["content"])
            for part in ["根据规范", "：", "标题不超过 20 字。"]:
                yield LLMChunk(type="text", text=part)
            yield LLMChunk(type="usage", usage={"prompt_tokens": 10, "completion_tokens": 5})
            yield LLMChunk(type="done", finish_reason="stop")


@pytest.mark.asyncio
async def test_agent_tool_loop_progress_and_persistence(tmp_path) -> None:
    (tmp_path / "AGENTS.md").write_text("# 内部规范\n稿件必须遵守内部规范。", encoding="utf-8")
    # Point skills dirs at a temp dir (avoid touching user home).
    app = AliceApp(root=tmp_path)
    await app.initialize()
    try:
        app.config_manager.update_section("skills", {"directories": [str(tmp_path / "skills")]})
        app.config_manager.add_bot(
            {"id": "mock-tools", "type": "mock", "name": "Tools", "enable": True, "config": {}}
        )
        await app.platform_manager.start_bot("mock-tools")
        adapter = app.platform_manager.get_adapter("mock-tools")

        scripted = ScriptedProvider()
        original_chat_stream = app.provider_manager.chat_stream

        async def fake_chat_stream(messages, *, model_id=None, tools=None):
            async for chunk in scripted.chat_stream(messages, tools=tools):
                yield chunk

        app.provider_manager.chat_stream = fake_chat_stream  # type: ignore[method-assign]
        try:
            event = await adapter.simulate_message("研判这篇稿件", user_id="reviewer")
            await app.bus.wait_idle(timeout=10)
        finally:
            app.provider_manager.chat_stream = original_chat_stream  # type: ignore[method-assign]

        # Progress frame was sent during tool call, but final answer excludes it.
        progress_frames = [f for f in adapter.stream_frames if f.get("progress")]
        assert any("正在调用工具：read_file" in f["text"] for f in progress_frames)
        reply = adapter.sent_messages[-1]["text"]
        assert reply == "根据规范：标题不超过 20 字。"
        assert "正在调用工具" not in reply

        sessions = await app.store.list_sessions()
        assert len(sessions) == 1
        messages = await app.store.list_messages(sessions[0]["id"])
        roles = [m["role"] for m in messages]
        assert roles == ["user", "assistant", "tool", "assistant"]
        assert messages[1]["meta"]["tool_calls"][0]["function"]["name"] == "read_file"
        assert messages[2]["meta"]["tool_call_id"] == "call_1"

        trace = await app.store.get_trace(event.trace_id)
        names = [t["event"] for t in trace]
        assert "agent_tool_call" in names and "agent_tool_result" in names
        assert "first_token" in names
        assert len(scripted.calls) == 2
    finally:
        await app.stop()
