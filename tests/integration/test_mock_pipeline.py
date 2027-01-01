from __future__ import annotations

import logging

import pytest

from alice_agent.app import AliceApp


async def _add_mock_bot(app: AliceApp, bot_id: str = "mock1", name: str = "Mock") -> None:
    app.config_manager.add_bot(
        {"id": bot_id, "type": "mock", "name": name, "enable": True, "config": {}}
    )
    await app.platform_manager.start_bot(bot_id)


@pytest.mark.asyncio
async def test_end_to_end_mock_bot_streaming(tmp_path, caplog) -> None:
    app = AliceApp(root=tmp_path)
    await app.initialize()
    try:
        await _add_mock_bot(app)
        adapter = app.platform_manager.get_adapter("mock1")
        with caplog.at_level(logging.INFO):
            event = await adapter.simulate_message("你好，Alina", user_id="u1")
            await app.bus.wait_idle(timeout=5)
        messages = [r.getMessage() for r in caplog.records]
        assert any("收到消息" in m and "你好，Alina" in m for m in messages)
        assert any("回复消息" in m and "[mock] 收到：你好，Alina" in m for m in messages)

        assert adapter.sent_messages, "bot should send a reply"
        reply = adapter.sent_messages[-1]["text"]
        assert "[mock] 收到：你好，Alina" in reply
        assert adapter.stream_frames and adapter.stream_frames[-1]["finish"] is True

        sessions = await app.store.list_sessions()
        assert len(sessions) == 1
        messages = await app.store.list_messages(sessions[0]["id"])
        roles = [m["role"] for m in messages]
        assert roles == ["user", "assistant"]
        assert messages[1]["content"] == reply

        trace = await app.store.get_trace(event.trace_id)
        names = [t["event"] for t in trace]
        assert "agent_start" in names
        assert "first_token" in names
        assert "agent_end" in names
        assert "response_sent" in names
        assert "pipeline_end" in names

        summary = await app.store.usage_summary()
        assert summary["requests"] == 1
    finally:
        await app.stop()


@pytest.mark.asyncio
async def test_whitelist_blocks_and_multi_bot_sessions_are_isolated(tmp_path) -> None:
    app = AliceApp(root=tmp_path)
    await app.initialize()
    try:
        app.config_manager.add_bot(
            {
                "id": "b1",
                "type": "mock",
                "name": "B1",
                "enable": True,
                "config": {"whitelist": ["allowed-user"]},
            }
        )
        app.config_manager.add_bot(
            {"id": "b2", "type": "mock", "name": "B2", "enable": True, "config": {}}
        )
        await app.platform_manager.start_bot("b1")
        await app.platform_manager.start_bot("b2")
        b1 = app.platform_manager.get_adapter("b1")
        b2 = app.platform_manager.get_adapter("b2")

        await b1.simulate_message("blocked", user_id="intruder")
        await app.bus.wait_idle(timeout=5)
        assert b1.sent_messages == []

        await b1.simulate_message("hello from allowed", user_id="allowed-user")
        await b2.simulate_message("hello from other", user_id="allowed-user")
        await app.bus.wait_idle(timeout=5)
        assert len(b1.sent_messages) == 1
        assert len(b2.sent_messages) == 1
        sessions = await app.store.list_sessions()
        assert len(sessions) == 2
        assert all(s["adapter_id"] in {"b1", "b2"} for s in sessions)
    finally:
        await app.stop()


@pytest.mark.asyncio
async def test_reasoning_visible_toggle(tmp_path) -> None:
    app = AliceApp(root=tmp_path)
    await app.initialize()
    try:
        app.config_manager.update_section(
            "providers",
            {
                "models": [
                    {
                        "id": "mock/reasoning",
                        "provider_source_id": "mock",
                        "model": "reasoning",
                        "enable": True,
                        "max_context_tokens": 128000,
                        "reasoning": True,
                    }
                ],
                "default_model": "mock/reasoning",
            },
        )
        await _add_mock_bot(app, "m2")
        adapter = app.platform_manager.get_adapter("m2")
        app.config_manager.update_section("agent", {"reasoning_visible": True})
        await adapter.simulate_message("think please", user_id="u2")
        await app.bus.wait_idle(timeout=5)
        reply = adapter.sent_messages[-1]["text"]
        assert "正在分析用户问题" in reply
        sessions = await app.store.list_sessions()
        messages = await app.store.list_messages(sessions[0]["id"])
        assistant = next(m for m in messages if m["role"] == "assistant")
        assert "正在分析用户问题" in assistant["meta"].get("reasoning_content", "")
    finally:
        await app.stop()


@pytest.mark.asyncio
async def test_agent_can_reply_text_with_tool_image(tmp_path) -> None:
    import base64
    from collections.abc import AsyncIterator

    from alice_agent.core.agent.tools.base import ToolResult
    from alice_agent.core.provider.base import ChatProvider, LLMChunk

    class ImageToolProvider(ChatProvider):
        def __init__(self) -> None:
            self.calls = 0

        async def chat_stream(self, messages, *, tools=None) -> AsyncIterator[LLMChunk]:
            self.calls += 1
            if self.calls == 1:
                yield LLMChunk(
                    type="tool_call",
                    tool_call={
                        "id": "call_img",
                        "type": "function",
                        "function": {"name": "make_image", "arguments": "{}"},
                    },
                )
                yield LLMChunk(type="done", finish_reason="tool_calls")
            else:
                yield LLMChunk(type="text", text="这是生成的结果图：")
                yield LLMChunk(type="done", finish_reason="stop")

    app = AliceApp(root=tmp_path)
    await app.initialize()
    try:
        app.config_manager.add_bot(
            {"id": "img-bot", "type": "mock", "name": "Img", "enable": True, "config": {}}
        )
        await app.platform_manager.start_bot("img-bot")
        adapter = app.platform_manager.get_adapter("img-bot")

        class MakeImageTool:
            name = "make_image"
            description = "make image"
            parameters = {"type": "object", "properties": {}}

            def openai_schema(self):
                return {
                    "type": "function",
                    "function": {"name": "make_image", "parameters": self.parameters},
                }

            async def run(self, args, ctx):
                return ToolResult(
                    content="图片已生成",
                    images=[
                        Image(
                            base64=base64.b64encode(b"pngdata").decode(),
                            mime_type="image/png",
                        )
                    ],
                )

        from alice_agent.core.events.models import Image

        app.tool_manager.register_tool(MakeImageTool())
        provider = ImageToolProvider()
        original = app.provider_manager.chat_stream

        async def fake_chat_stream(messages, *, model_id=None, tools=None):
            async for chunk in provider.chat_stream(messages, tools=tools):
                yield chunk

        app.provider_manager.chat_stream = fake_chat_stream  # type: ignore[method-assign]
        try:
            await adapter.simulate_message("给我生成一张图", user_id="u1")
            await app.bus.wait_idle(timeout=5)
        finally:
            app.provider_manager.chat_stream = original  # type: ignore[method-assign]

        reply = adapter.sent_messages[-1]
        assert reply["text"] == "这是生成的结果图："
        assert len(reply["images"]) == 1
        assert reply["images"][0]["base64"] == base64.b64encode(b"pngdata").decode()

        sessions = await app.store.list_sessions()
        messages = await app.store.list_messages(sessions[0]["id"])
        assistant = [m for m in messages if m["role"] == "assistant"][-1]
        assert len(assistant["meta"].get("images", [])) == 1
        assert assistant["meta"]["images"][0]["base64"] == base64.b64encode(b"pngdata").decode()
    finally:
        await app.stop()


@pytest.mark.asyncio
async def test_session_store_publishes_message_events(tmp_path) -> None:
    import asyncio

    from alice_agent.core.session.store import SessionStore
    from alice_agent.core.utils.event_hub import EventHub

    hub = EventHub()
    store = SessionStore(tmp_path / "events.db", hub=hub)
    await store.initialize()
    try:
        session = await store.get_or_create_session("mock:b:friend:u1")
        async with hub.subscribe() as queue:
            await store.add_message(session["id"], "user", "你好", trace_id="trace-1")
            event = await asyncio.wait_for(queue.get(), timeout=2)
        assert event["topic"] == "session_message"
        assert event["data"]["session_id"] == session["id"]
        assert event["data"]["trace_id"] == "trace-1"
        assert event["data"]["role"] == "user"
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_session_stream_events_for_live_web_console(tmp_path) -> None:

    app = AliceApp(root=tmp_path)
    await app.initialize()
    try:
        await _add_mock_bot(app, "stream-bot")
        adapter = app.platform_manager.get_adapter("stream-bot")
        async with app.hub.subscribe(buffer_size=500) as queue:
            event = await adapter.simulate_message("流式展示", user_id="u9")
            await app.bus.wait_idle(timeout=5)
            events = []
            while not queue.empty():
                events.append(queue.get_nowait())
        streams = [e["data"] for e in events if e.get("topic") == "session_stream"]
        assert streams, "session_stream events should be published"
        types = [s["type"] for s in streams]
        assert types[0] == "start"
        assert types[-1] == "finished"
        deltas = [s["text"] for s in streams if s["type"] == "text_delta"]
        assert len(deltas) >= 2
        assert "".join(deltas) == "[mock] 收到：流式展示"
        sessions = await app.store.list_sessions()
        session_id = sessions[0]["id"]
        assert all(s["session_id"] == session_id for s in streams)
        assert all(s["trace_id"] == event.trace_id for s in streams)
    finally:
        await app.stop()


@pytest.mark.asyncio
async def test_rate_limit_is_configurable(tmp_path) -> None:
    app = AliceApp(root=tmp_path)
    await app.initialize()
    try:
        await _add_mock_bot(app, "rl-bot")
        adapter = app.platform_manager.get_adapter("rl-bot")
        app.config_manager.update_section(
            "rate_limit", {"enabled": True, "max_events": 1, "window_seconds": 60}
        )
        await adapter.simulate_message("first", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        await adapter.simulate_message("second", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        assert len(adapter.sent_messages) == 1

        traces = await app.store.list_traces(limit=10)
        events = []
        for trace in traces:
            events.extend(await app.store.get_trace(trace["trace_id"]))
        assert any(e["event"] == "rate_limited" for e in events)

        app.config_manager.update_section("rate_limit", {"enabled": False})
        await adapter.simulate_message("third", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        assert len(adapter.sent_messages) == 2
    finally:
        await app.stop()
