from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from alice_agent.app import AliceApp
from alice_agent.dashboard.server import create_app


async def _setup_bot(app: AliceApp, bot_id: str = "cmd-bot"):
    app.config_manager.add_bot(
        {"id": bot_id, "type": "mock", "name": "Cmd Bot", "enable": True, "config": {}}
    )
    await app.platform_manager.start_bot(bot_id)
    return app.platform_manager.get_adapter(bot_id)


@pytest.mark.asyncio
async def test_help_command_without_model_and_trace(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    await app.initialize()
    try:
        adapter = await _setup_bot(app)
        event = await adapter.simulate_message("/help", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        reply = adapter.sent_messages[-1]["text"]
        assert "可用指令" in reply
        assert "/remember" in reply
        usage = await app.store.usage_summary()
        assert usage.get("requests", 0) == 0
        sessions = await app.store.list_sessions()
        messages = await app.store.list_messages(sessions[0]["id"])
        assert [m["role"] for m in messages] == ["user", "assistant"]
        assert messages[0]["meta"]["exclude_from_context"] is True
        assert messages[0]["meta"]["command"] == "help"
        assert messages[1]["meta"]["command_result"] is True
        trace = await app.store.get_trace(event.trace_id)
        names = [e["event"] for e in trace]
        assert "command_invoked" in names
        assert "command_result" in names
        assert "response_sent" in names
        pipeline_end = next(e for e in trace if e["event"] == "pipeline_end")
        assert pipeline_end["data"]["status"] == "completed"
    finally:
        await app.stop()


@pytest.mark.asyncio
async def test_command_admin_permission_and_memory_commands(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    await app.initialize()
    try:
        adapter = await _setup_bot(app, "cmd-bot-2")
        await adapter.simulate_message("/reload", user_id="u1", group_id="g1")
        await app.bus.wait_idle(timeout=5)
        assert "权限不足" in adapter.sent_messages[-1]["text"]

        # Admin can be granted by sender userid, friend UMO or UMO alias.
        sender_umo = "mock:cmd-bot-2:friend:u1"
        app.config_manager.update_section("commands", {"admin_user_ids": [sender_umo]})
        await adapter.simulate_message("/model", user_id="u1", group_id="g1")
        await app.bus.wait_idle(timeout=5)
        assert "当前默认模型" in adapter.sent_messages[-1]["text"]
        app.config_manager.update_section("commands", {"admin_user_ids": []})

        await adapter.simulate_message("/remember session 本会话要简短", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        assert "已记住" in adapter.sent_messages[-1]["text"]

        await adapter.simulate_message("/remember agent 全局都要检查标题", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        assert "pending" in adapter.sent_messages[-1]["text"]
        agent_rows = await app.store.list_memories(scope="global", status="pending")
        assert len(agent_rows) == 1
        memory_id = agent_rows[0]["id"]

        await adapter.simulate_message("/memories", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        memories_reply = adapter.sent_messages[-1]["text"]
        assert "本会话要简短" in memories_reply
        assert "全局都要检查标题" in memories_reply

        await adapter.simulate_message(f"/forget {memory_id}", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        assert "已忘记" in adapter.sent_messages[-1]["text"]
        assert await app.store.get_memory(memory_id) is None

        # Unknown command and disabled command paths.
        await adapter.simulate_message("/not-exist", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        assert "未知指令" in adapter.sent_messages[-1]["text"]

        await adapter.simulate_message("你好", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        app.config_manager.update_section("commands", {"disabled": ["reset"]})
        await adapter.simulate_message("/reset", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        assert "已被管理员禁用" in adapter.sent_messages[-1]["text"]

        app.config_manager.update_section("commands", {"disabled": []})
        await adapter.simulate_message("/reset", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        assert "已清空当前会话上下文" in adapter.sent_messages[-1]["text"]
        session = (await app.store.list_sessions())[0]
        messages = await app.store.list_messages(session["id"])
        # Only /reset command + reply remain after clearing.
        assert len(messages) == 2
        assert messages[0]["content"] == "/reset"
    finally:
        await app.stop()


def test_commands_api_list_and_toggle(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    with TestClient(create_app(app)) as client:
        client.post("/api/v1/auth/setup", json={"password": "secret123"})
        friend_umo = "wecom_ai_bot:测试Bot:friend:user-1"
        client.put("/api/v1/aliases", json={"umo": friend_umo, "alias": "测试用户"})
        options = client.get("/api/v1/commands/options").json()["data"]
        assert any(
            row["value"] == friend_umo and row["title"] == "测试用户"
            for row in options["admin_users"]
        )
        data = client.get("/api/v1/commands").json()["data"]
        names = {c["name"] for c in data["commands"]}
        assert {"help", "status", "remember", "tools", "reload"} <= names
        assert next(c for c in data["commands"] if c["name"] == "help")["enabled"] is True
        client.put("/api/v1/config/commands", json={"disabled": ["help"]})
        data2 = client.get("/api/v1/commands").json()["data"]
        assert next(c for c in data2["commands"] if c["name"] == "help")["enabled"] is False
        assert "help" in data2["disabled"]


@pytest.mark.asyncio
async def test_stop_command_cancels_active_turn(tmp_path: Path) -> None:
    import asyncio

    from alice_agent.core.provider.base import LLMChunk

    app = AliceApp(root=tmp_path)
    await app.initialize()
    original = app.provider_manager.chat_stream

    async def slow_stream(messages, *, model_id=None, tools=None):
        yield LLMChunk(type="text", text="开始分析")
        await asyncio.sleep(5)
        yield LLMChunk(type="text", text="完成")
        yield LLMChunk(type="done", finish_reason="stop")

    app.provider_manager.chat_stream = slow_stream  # type: ignore[method-assign]
    try:
        adapter = await _setup_bot(app, "stop-bot")
        slow_event = await adapter.simulate_message("请慢慢分析", user_id="u1")
        await asyncio.sleep(0.25)
        started = time.monotonic()
        await adapter.simulate_message("/stop", user_id="u1")
        await app.bus.wait_idle(timeout=3)
        elapsed = time.monotonic() - started
        assert elapsed < 2.0
        assert "已停止当前会话" in adapter.sent_messages[-1]["text"]
        trace = await app.store.get_trace(slow_event.trace_id)
        names = [e["event"] for e in trace]
        assert "pipeline_cancelled" in names
        end = next(e for e in trace if e["event"] == "pipeline_end")
        assert end["data"]["status"] == "cancelled"
    finally:
        app.provider_manager.chat_stream = original  # type: ignore[method-assign]
        await app.stop()


@pytest.mark.asyncio
async def test_prompt_template_command_expands_and_runs_agent(tmp_path: Path) -> None:
    prompts = tmp_path / "data" / "prompts"
    prompts.mkdir(parents=True, exist_ok=True)
    (prompts / "review.md").write_text(
        "---\n"
        "description: Review a draft\n"
        "argument-hint: '<focus> [extra]'\n"
        "---\n"
        "请按 ${1:-规范} 研判，补充要求：$2；全部参数：$@",
        encoding="utf-8",
    )
    app = AliceApp(root=tmp_path)
    await app.initialize()
    try:
        adapter = await _setup_bot(app, "tpl-bot")
        event = await adapter.simulate_message("/review 标题 从严", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        reply = adapter.sent_messages[-1]["text"]
        assert "请按 标题 研判" in reply
        assert "从严" in reply
        sessions = await app.store.list_sessions()
        messages = await app.store.list_messages(sessions[0]["id"])
        assert messages[0]["role"] == "user"
        assert "请按 标题 研判" in messages[0]["content"]
        trace = await app.store.get_trace(event.trace_id)
        names = [e["event"] for e in trace]
        assert "prompt_template_expanded" in names
        assert "response_sent" in names
    finally:
        await app.stop()


def test_prompt_template_api_crud(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    with TestClient(create_app(app)) as client:
        client.post("/api/v1/auth/setup", json={"password": "secret123"})
        saved = client.put(
            "/api/v1/prompt-templates/weekly",
            json={"description": "周报", "argument_hint": "[days]", "content": "生成周报 $1"},
        ).json()["data"]
        assert saved["name"] == "weekly"
        rows = client.get("/api/v1/prompt-templates").json()["data"]
        assert any(row["name"] == "weekly" for row in rows)
        assert client.delete("/api/v1/prompt-templates/weekly").status_code == 200
        assert client.delete("/api/v1/prompt-templates/weekly").status_code == 404


@pytest.mark.asyncio
async def test_delete_branch_command(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    await app.initialize()
    try:
        adapter = await _setup_bot(app, "del-bot")
        await adapter.simulate_message("hello", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        await adapter.simulate_message("/clone", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        umo = "mock:del-bot:friend:u1"
        branches = await app.store.list_sessions_for_umo(umo)
        assert len(branches) == 2
        target = branches[1]["id"]
        await adapter.simulate_message(f"/delete_branch {target[:8]}", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        assert "已删除当前分支" in adapter.sent_messages[-1]["text"]
        remaining = await app.store.list_sessions_for_umo(umo)
        assert len(remaining) == 1
        assert str(await app.store.get_active_session_id(umo)) == str(remaining[0]["id"])

        last = remaining[0]["id"]
        await adapter.simulate_message(f"/delete_branch {last}", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        assert "唯一分支" in adapter.sent_messages[-1]["text"]
        assert len(await app.store.list_sessions_for_umo(umo)) == 1
    finally:
        await app.stop()
