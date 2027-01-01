from __future__ import annotations

import copy
from pathlib import Path
from types import SimpleNamespace

import pytest

from alice_agent.app import AliceApp
from alice_agent.core.agent.tools.base import ToolContext
from alice_agent.core.agent.tools.manager import ToolManager
from alice_agent.core.config.manager import ConfigManager
from alice_agent.core.provider.base import LLMChunk
from alice_agent.core.session.store import SessionStore


@pytest.mark.asyncio
async def test_new_session_identity_prompt_and_alias_tool(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    await app.initialize()
    original = app.provider_manager.chat_stream
    captured: list[list[dict]] = []

    async def fake_chat_stream(messages, *, model_id=None, tools=None):
        captured.append(copy.deepcopy(messages))
        yield LLMChunk(type="text", text="好的，请问怎么称呼你？")
        yield LLMChunk(type="done", finish_reason="stop")

    app.provider_manager.chat_stream = fake_chat_stream  # type: ignore[method-assign]
    try:
        app.config_manager.add_bot(
            {
                "id": "identity-bot",
                "type": "mock",
                "name": "Identity Bot",
                "enable": True,
                "config": {"ask_identity": True},
            }
        )
        await app.platform_manager.start_bot("identity-bot")
        adapter = app.platform_manager.get_adapter("identity-bot")
        assert adapter is not None

        first_event = await adapter.simulate_message("你好", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        first_prompt = captured[0][0]["content"]
        assert "set_chat_alias" in first_prompt
        assert "当前是新会话" in first_prompt
        trace = await app.store.get_trace(first_event.trace_id)
        prompt_event = next(e for e in trace if e["event"] == "prompt_built")
        assert prompt_event["data"]["identity_guidance"] is True

        await adapter.simulate_message("谢谢", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        second_prompt = captured[1][0]["content"]
        assert "当前是新会话，系统尚未记录可读的称呼信息" not in second_prompt
    finally:
        app.provider_manager.chat_stream = original  # type: ignore[method-assign]
        await app.stop()


@pytest.mark.asyncio
async def test_set_chat_alias_tool_sets_sender_and_group_aliases(tmp_path: Path) -> None:
    config = ConfigManager(root=tmp_path)
    config.ensure_initialized()
    store = SessionStore(tmp_path / "data" / "alice.db")
    await store.initialize()
    try:
        event = SimpleNamespace(
            unified_msg_origin="wecom_ai_bot:bot1:group:g1",
            trace_id="trace-alias-1",
            message_obj=SimpleNamespace(message_type="group"),
            get_sender_id=lambda: "u1",
            get_platform_name=lambda: "wecom_ai_bot",
            get_platform_id=lambda: "bot1",
        )
        ctx = ToolContext(
            event=event,
            session_id="s1",
            config_manager=config,
            session_store=store,
            workspace=tmp_path,
        )
        tools = ToolManager(config)
        sender_res = await tools.execute(
            "set_chat_alias", {"alias": "小明", "target": "sender"}, ctx
        )
        assert not sender_res.is_error
        group_res = await tools.execute(
            "set_chat_alias", {"alias": "社区运营群", "target": "group"}, ctx
        )
        assert not group_res.is_error
        aliases = config.get_umo_aliases()
        assert aliases["wecom_ai_bot:bot1:friend:u1"] == "小明"
        assert aliases["wecom_ai_bot:bot1:group:g1"] == "社区运营群"
        audits = await store.list_audit_logs(limit=20, action="chat_alias_set")
        assert len(audits) >= 2
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_ask_identity_skipped_when_alias_exists(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    await app.initialize()
    original = app.provider_manager.chat_stream
    captured: list[list[dict]] = []

    async def fake_chat_stream(messages, *, model_id=None, tools=None):
        captured.append(copy.deepcopy(messages))
        yield LLMChunk(type="text", text="ok")
        yield LLMChunk(type="done", finish_reason="stop")

    app.provider_manager.chat_stream = fake_chat_stream  # type: ignore[method-assign]
    try:
        app.config_manager.add_bot(
            {
                "id": "identity-bot2",
                "type": "mock",
                "name": "Identity Bot 2",
                "enable": True,
                "config": {"ask_identity": True},
            }
        )
        await app.platform_manager.start_bot("identity-bot2")
        adapter = app.platform_manager.get_adapter("identity-bot2")
        assert adapter is not None
        umo = "mock:identity-bot2:friend:u1"
        app.config_manager.set_umo_alias(umo, "小明")
        await adapter.simulate_message("你好", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        prompt = captured[0][0]["content"]
        assert "当前是新会话，系统尚未记录可读的称呼信息" not in prompt
    finally:
        app.provider_manager.chat_stream = original  # type: ignore[method-assign]
        await app.stop()
