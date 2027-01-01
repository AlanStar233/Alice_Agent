from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from alice_agent.app import AliceApp
from alice_agent.core.provider.base import ChatProvider, LLMChunk


class DelegationProvider(ChatProvider):
    """Parent delegates to a subagent; subagent reads a file and returns a result."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def chat_stream(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
    ) -> AsyncIterator[LLMChunk]:
        system = str(messages[0].get("content") or "")
        tool_messages = [m for m in messages if m.get("role") == "tool"]
        tool_names = [t.get("function", {}).get("name") for t in (tools or [])]
        self.calls.append(
            {
                "system": system,
                "tools": tool_names,
                "roles": [m.get("role") for m in messages],
            }
        )
        if "SUBAGENT-SYSTEM-MARKER" in system:
            if not tool_messages:
                assert "read_file" in tool_names
                assert "list_dir" not in tool_names
                assert "delegate_to_subagent" not in tool_names
                yield LLMChunk(
                    type="tool_call",
                    tool_call={
                        "id": "child_call_1",
                        "type": "function",
                        "function": {
                            "name": "read_file",
                            "arguments": json.dumps({"path": "AGENTS.md"}),
                        },
                    },
                )
                yield LLMChunk(type="done", finish_reason="tool_calls")
            else:
                assert "内部规范" in str(tool_messages[-1].get("content"))
                yield LLMChunk(type="text", text="SUBAGENT-RESULT: 标题合规")
                yield LLMChunk(type="usage", usage={"prompt_tokens": 12, "completion_tokens": 6})
                yield LLMChunk(type="done", finish_reason="stop")
            return

        if not tool_messages:
            assert "delegate_to_subagent" in tool_names
            assert "list_subagents" in tool_names
            assert "可用子代理" in system and "reviewer" in system
            yield LLMChunk(
                type="tool_call",
                tool_call={
                    "id": "parent_call_1",
                    "type": "function",
                    "function": {
                        "name": "delegate_to_subagent",
                        "arguments": json.dumps(
                            {"subagent_id": "reviewer", "task": "请审核这篇稿件的标题"},
                            ensure_ascii=False,
                        ),
                    },
                },
            )
            yield LLMChunk(type="done", finish_reason="tool_calls")
        else:
            yield LLMChunk(
                type="text",
                text="父代理汇总：" + str(tool_messages[-1].get("content")),
            )
            yield LLMChunk(type="usage", usage={"prompt_tokens": 20, "completion_tokens": 8})
            yield LLMChunk(type="done", finish_reason="stop")


@pytest.mark.asyncio
async def test_parent_agent_delegates_to_isolated_subagent(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_text("# 内部规范\n稿件标题必须合规。", encoding="utf-8")
    app = AliceApp(root=tmp_path)
    await app.initialize()
    original = app.provider_manager.chat_stream
    provider = DelegationProvider()
    seen_models: list[str | None] = []

    async def fake_chat_stream(messages, *, model_id=None, tools=None, **kwargs):
        seen_models.append(model_id)
        async for chunk in provider.chat_stream(messages, tools=tools):
            yield chunk

    app.provider_manager.chat_stream = fake_chat_stream  # type: ignore[method-assign]
    try:
        app.config_manager.add_bot(
            {
                "id": "parent-bot",
                "type": "mock",
                "name": "Parent Bot",
                "enable": True,
                "config": {},
            }
        )
        await app.platform_manager.start_bot("parent-bot")
        adapter = app.platform_manager.get_adapter("parent-bot")
        assert adapter is not None
        app.config_manager.update_section(
            "subagents",
            {
                "enabled": True,
                "max_depth": 1,
                "subagents": [
                    {
                        "id": "reviewer",
                        "name": "审核子代理",
                        "description": "独立审核稿件标题与内容合规性",
                        "enabled": True,
                        "model_id": "",
                        "system_prompt": "SUBAGENT-SYSTEM-MARKER",
                        "allowed_tools": ["read_file"],
                        "denied_tools": ["list_dir"],
                        "max_steps": 3,
                        "tool_result_max_chars": 1234,
                        "thinking_level": "high",
                    }
                ],
            },
        )

        published_events: list[tuple[str, dict[str, Any]]] = []
        original_publish = app.hub.publish

        def spy_publish(topic: str, data: Any = None) -> None:
            if isinstance(data, dict):
                published_events.append((topic, dict(data)))
            original_publish(topic, data)

        app.hub.publish = spy_publish  # type: ignore[method-assign]
        event = await adapter.simulate_message("请委派子代理审核", user_id="u1")
        await app.bus.wait_idle(timeout=10)
        reply = adapter.sent_messages[-1]["text"]
        assert "父代理汇总：" in reply
        assert "子代理「审核子代理」结果" in reply
        assert "SUBAGENT-RESULT: 标题合规" in reply

        # Parent and child sessions are both persisted so the subagent can be monitored.
        sessions = await app.store.list_sessions()
        assert len(sessions) == 2
        parent_session = next(item for item in sessions if item["umo"] == event.unified_msg_origin)
        child_session = next(item for item in sessions if item.get("platform") == "subagent")
        assert child_session["adapter_id"] == "reviewer"
        assert "审核子代理" in child_session["title"]
        parent_messages = await app.store.list_messages(parent_session["id"])
        assert any("SUBAGENT-RESULT" in str(m.get("content")) for m in parent_messages)
        child_messages = await app.store.list_messages(child_session["id"])
        assert any("请审核这篇稿件的标题" in str(m.get("content")) for m in child_messages)
        assert any("SUBAGENT-RESULT: 标题合规" in str(m.get("content")) for m in child_messages)
        stream_events = [
            data
            for topic, data in published_events
            if topic == "session_stream" and data.get("session_id") == child_session["id"]
        ]
        assert any(item.get("type") == "start" for item in stream_events)
        assert any(
            item.get("type") == "text_delta" and "SUBAGENT-RESULT" in str(item.get("text"))
            for item in stream_events
        )
        assert any(item.get("type") == "finished" for item in stream_events)

        child_calls = [
            call for call in provider.calls if "SUBAGENT-SYSTEM-MARKER" in call["system"]
        ]
        parent_calls = [
            call for call in provider.calls if "SUBAGENT-SYSTEM-MARKER" not in call["system"]
        ]
        assert child_calls and parent_calls
        assert "read_file" in child_calls[0]["tools"]
        assert "list_dir" not in child_calls[0]["tools"]
        assert "delegate_to_subagent" not in child_calls[0]["tools"]
        # Parent history is not passed into the child; only the delegated task is present.
        assert all(
            call["roles"] == ["system", "user"] or "tool" in call["roles"] for call in child_calls
        )

        parent_trace = await app.store.get_trace(event.trace_id)
        names = [item["event"] for item in parent_trace]
        assert "subagent_start" in names and "subagent_end" in names
        start = next(item for item in parent_trace if item["event"] == "subagent_start")
        end = next(item for item in parent_trace if item["event"] == "subagent_end")
        assert start["data"]["subagent_id"] == "reviewer"
        assert start["data"]["child_session_id"] == child_session["id"]
        assert end["data"]["child_session_id"] == child_session["id"]
        assert end["data"]["ok"] is True
        assert end["data"]["usage"]["prompt_tokens"] == 12
        child_trace = await app.store.get_trace(start["data"]["child_trace_id"])
        child_names = [item["event"] for item in child_trace]
        assert "agent_start" in child_names
        assert "agent_tool_call" in child_names
        child_start = next(item for item in child_trace if item["event"] == "agent_start")
        assert child_start["data"]["model"] == "mock/echo"
        assert child_start["data"]["message"] == "请审核这篇稿件的标题"
    finally:
        app.provider_manager.chat_stream = original  # type: ignore[method-assign]
        await app.stop()


@pytest.mark.asyncio
async def test_subagent_depth_limit_and_disabled_config(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from alice_agent.core.agent.tools.base import ToolContext
    from alice_agent.core.agent.tools.manager import ToolManager

    app = AliceApp(root=tmp_path)
    await app.initialize()
    try:
        app.config_manager.update_section(
            "subagents",
            {
                "enabled": True,
                "max_depth": 1,
                "subagents": [
                    {
                        "id": "worker",
                        "name": "Worker",
                        "description": "work",
                        "enabled": True,
                        "model_id": "",
                        "system_prompt": "",
                        "allowed_tools": [],
                        "denied_tools": [],
                        "max_steps": 3,
                        "tool_result_max_chars": -1,
                        "thinking_level": "inherit",
                    }
                ],
            },
        )
        event = SimpleNamespace(
            unified_msg_origin="mock:bot:friend:u1",
            trace_id="trace-parent",
            get_platform_id=lambda: "bot",
            get_sender_id=lambda: "u1",
            get_extra=lambda key, default=None: {
                "subagent_depth": 1,
                "resolved_model_id": "mock/echo",
            }.get(key, default),
        )
        ctx = ToolContext(
            event=event,
            session_id="s1",
            config_manager=app.config_manager,
            session_store=app.store,
            provider_manager=app.provider_manager,
            agent_runtime=app.agent_runtime,
            workspace=tmp_path,
        )
        tools = ToolManager(app.config_manager)
        result = await tools.execute(
            "delegate_to_subagent",
            {"subagent_id": "worker", "task": "do something"},
            ctx,
        )
        assert result.is_error
        assert "最大委派深度" in result.content

        app.config_manager.update_section("subagents", {"enabled": False})
        disabled = await tools.execute(
            "delegate_to_subagent",
            {"subagent_id": "worker", "task": "do something"},
            ctx,
        )
        assert disabled.is_error
        assert "已关闭" in disabled.content
    finally:
        await app.stop()


@pytest.mark.asyncio
async def test_admin_can_create_subagent_from_session_tool(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from alice_agent.core.agent.tools.base import ToolContext
    from alice_agent.core.agent.tools.manager import ToolManager

    app = AliceApp(root=tmp_path)
    await app.initialize()
    try:

        def make_ctx(admin: bool) -> ToolContext:
            extras = {"is_admin": admin}
            event = SimpleNamespace(
                unified_msg_origin="mock:bot:friend:admin1",
                trace_id=f"trace-create-{'admin' if admin else 'user'}",
                message_obj=SimpleNamespace(message_type="friend"),
                get_sender_id=lambda: "admin1",
                get_platform_id=lambda: "bot",
                get_extra=lambda key, default=None: extras.get(key, default),
            )
            return ToolContext(
                event=event,
                session_id="s1",
                config_manager=app.config_manager,
                session_store=app.store,
                provider_manager=app.provider_manager,
                agent_runtime=app.agent_runtime,
                workspace=tmp_path,
            )

        tools = ToolManager(app.config_manager)
        denied = await tools.execute(
            "create_subagent",
            {
                "id": "denied-agent",
                "name": "Denied",
                "description": "not allowed",
            },
            make_ctx(False),
        )
        assert denied.is_error
        assert "管理员权限" in denied.content
        assert app.config_manager.get_subagent("denied-agent") is None

        created = await tools.execute(
            "create_subagent",
            {
                "id": "fact-checker",
                "name": "事实核验子代理",
                "description": "独立核验稿件中的事实与引用来源",
                "model_id": "mock/echo",
                "system_prompt": "你是事实核验子代理",
                "allowed_tools": ["read_file", "search_text"],
                "denied_tools": ["write_file"],
                "max_steps": 5,
                "tool_result_max_chars": 2000,
                "thinking_level": "medium",
            },
            make_ctx(True),
        )
        assert not created.is_error, created.content
        subagent = app.config_manager.get_subagent("fact-checker")
        assert subagent is not None
        assert subagent["name"] == "事实核验子代理"
        assert subagent["allowed_tools"] == ["read_file", "search_text"]
        assert subagent["denied_tools"] == ["write_file"]
        assert subagent["max_steps"] == 5
        assert subagent["thinking_level"] == "medium"
        audits = await app.store.list_audit_logs(limit=20, action="agent_create_subagent")
        assert any(row["target"] == "fact-checker" for row in audits)
        trace = await app.store.get_trace("trace-create-admin")
        assert any(item["event"] == "subagent_created" for item in trace)

        duplicate = await tools.execute(
            "create_subagent",
            {"id": "fact-checker", "name": "dup", "description": "dup"},
            make_ctx(True),
        )
        assert duplicate.is_error
        assert "已存在" in duplicate.content
    finally:
        await app.stop()
