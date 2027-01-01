from __future__ import annotations

import asyncio
import inspect
from typing import Any

import pytest

from alice_agent.app import AliceApp


class FakeWSClient:
    """Minimal stand-in for aibot.WSClient used by long-connection tests."""

    instances: list[FakeWSClient] = []

    def __init__(self, options: Any) -> None:
        self.options = options
        self.handlers: dict[str, list[Any]] = {}
        self.replies: list[tuple[str, str, bool]] = []
        self.reply_msg_items: list[Any] = []
        self.connected = False
        FakeWSClient.instances.append(self)

    def on(self, event: str, handler: Any) -> None:
        self.handlers.setdefault(event, []).append(handler)

    async def connect(self) -> FakeWSClient:
        self.connected = True
        self.emit("connected")
        self.emit("authenticated")
        return self

    def emit(self, event: str, *args: Any) -> None:
        for handler in self.handlers.get(event, []):
            result = handler(*args)
            if inspect.isawaitable(result):
                asyncio.create_task(result)

    async def reply_stream(
        self,
        frame: dict[str, Any],
        stream_id: str,
        content: str,
        finish: bool = False,
        msg_item: Any = None,
    ) -> dict[str, Any]:
        self.replies.append((stream_id, content, finish))
        if msg_item:
            self.reply_msg_items.append(msg_item)
        return {"errcode": 0}

    async def reply_welcome(self, frame: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
        self.replies.append(("welcome", str(body), True))
        return {"errcode": 0}

    async def send_message(self, chatid: str, body: dict[str, Any]) -> dict[str, Any]:
        self.replies.append((chatid, str(body), True))
        return {"errcode": 0}

    def disconnect(self) -> None:
        self.connected = False


@pytest.mark.asyncio
async def test_wecom_long_connection_message_gets_reply(tmp_path, monkeypatch) -> None:
    import aibot

    FakeWSClient.instances.clear()
    monkeypatch.setattr(aibot, "WSClient", FakeWSClient)

    app = AliceApp(root=tmp_path)
    await app.initialize()
    try:
        app.config_manager.add_bot(
            {
                "id": "w-long",
                "type": "wecom_ai_bot",
                "name": "WeCom Long",
                "enable": True,
                "config": {
                    "connection_mode": "long_connection",
                    "wecom_ai_bot_name": "阿洛娜",
                    "bot_id": "bot-1",
                    "secret": "secret-1",
                    "initial_respond_text": "收到！",
                    "merge_interval_ms": 50,
                },
            }
        )
        await app.platform_manager.start_bot("w-long")
        adapter = app.platform_manager.get_adapter("w-long")
        assert adapter.status().state == "connected"
        assert FakeWSClient.instances
        client = FakeWSClient.instances[-1]

        # Simulate the SDK emitting a text message callback (like the real bug report).
        frame = {
            "cmd": "aibot_msg_callback",
            "headers": {"req_id": "req-1"},
            "body": {
                "msgid": "m1",
                "chattype": "single",
                "from": {"userid": "u1"},
                "msgtype": "text",
                "text": {"content": "你好"},
            },
        }
        client.emit("message.text", frame)
        await app.bus.wait_idle(timeout=5)
        # Allow StreamSender background task to flush final frame.
        await asyncio.sleep(0.1)

        assert client.replies, "WeCom long connection should send stream frames"
        assert client.replies[0][1] == "收到！"
        assert client.replies[-1][2] is True
        assert "[mock] 收到：你好" in client.replies[-1][1]
        sessions = await app.store.list_sessions()
        assert sessions
        messages = await app.store.list_messages(sessions[0]["id"])
        assert messages[-1]["role"] == "assistant"
        assert "[mock] 收到：你好" in messages[-1]["content"]
    finally:
        await app.stop()
