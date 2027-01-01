from __future__ import annotations

import base64
import hashlib
import json
from types import SimpleNamespace

import pytest

from alice_agent.core.config.manager import ConfigManager
from alice_agent.core.events.models import Image, MessageChain
from alice_agent.core.platform.adapters.wecom_ai_bot.adapter import (
    WebhookStreamState,
    WecomAIBotAdapter,
    _make_stream_json,
)
from alice_agent.core.platform.base import AdapterContext


def _adapter(tmp_path):
    config_manager = ConfigManager(root=tmp_path)
    config_manager.ensure_initialized()
    bot_config = {
        "id": "img-bot",
        "type": "wecom_ai_bot",
        "name": "Img Bot",
        "enable": True,
        "config": {
            "connection_mode": "webhook",
            "token": "tok",
            "encoding_aes_key": base64.b64encode(b"a" * 32).decode().rstrip("="),
            "webhook_uuid": "img-hook",
            "initial_respond_text": "",
        },
    }
    return WecomAIBotAdapter(
        bot_config,
        AdapterContext(config_manager=config_manager, event_sink=lambda e: None),
    )


@pytest.mark.asyncio
async def test_wecom_prepare_image_and_mixed_final_payload(tmp_path) -> None:
    adapter = _adapter(tmp_path)
    raw = b"fake-png-bytes"
    b64 = base64.b64encode(raw).decode()
    items = await adapter._prepare_image_items(
        [Image(base64=f"data:image/png;base64,{b64}"), Image(base64=b64)]
    )
    assert len(items) == 2
    assert items[0]["msgtype"] == "image"
    assert items[0]["image"]["md5"] == hashlib.md5(raw).hexdigest()
    assert items[0]["image"]["base64"] == b64

    payload = json.loads(_make_stream_json("stream-1", "这是说明文字", True, items))
    assert payload["stream"]["content"] == "这是说明文字"
    assert payload["stream"]["finish"] is True
    assert payload["stream"]["msg_item"] == items
    # msg_item only attached on finish frames
    progress_payload = json.loads(_make_stream_json("stream-1", "草稿", False, items))
    assert "msg_item" not in progress_payload["stream"]


@pytest.mark.asyncio
async def test_wecom_webhook_streaming_collects_attachment_with_text(tmp_path) -> None:
    adapter = _adapter(tmp_path)
    adapter._webhook_states["stream-2"] = WebhookStreamState(
        latest_text="", finished=False, created_at=0, updated_at=0
    )
    raw = b"image-bytes"
    b64 = base64.b64encode(raw).decode()

    async def gen():
        yield MessageChain(chain=[Image(base64=b64)], type="attachment")
        yield MessageChain.message("图片说明")

    event = SimpleNamespace(
        stream_id="stream-2", connection_mode="webhook", session_id="s1", trace_id="t1"
    )
    await adapter.send_streaming(event, gen())
    state = adapter._webhook_states["stream-2"]
    assert state.latest_text == "图片说明"
    assert state.finished is True
    assert len(state.msg_items) == 1
    assert state.msg_items[0]["image"]["base64"] == b64
    payload = json.loads(_make_stream_json("stream-2", state.latest_text, True, state.msg_items))
    assert payload["stream"]["content"] == "图片说明"
    assert payload["stream"]["msg_item"][0]["msgtype"] == "image"


@pytest.mark.asyncio
async def test_wecom_long_connection_upload_and_proactive_image() -> None:
    from alice_agent.core.platform.adapters.wecom_ai_bot.long_connection import (
        WecomLongConnection,
    )

    class FakeManager:
        def __init__(self) -> None:
            self.commands: list[tuple[str, dict]] = []

        async def send_reply(self, req_id: str, body: dict, cmd: str) -> dict:
            self.commands.append((cmd, body))
            if cmd == "aibot_upload_media_init":
                return {"errcode": 0, "body": {"upload_id": "up-1"}}
            if cmd == "aibot_upload_media_finish":
                return {"errcode": 0, "body": {"media_id": "media-1", "type": "image"}}
            return {"errcode": 0, "body": {}}

    class FakeClient:
        def __init__(self) -> None:
            self._ws_manager = FakeManager()
            self.sent_messages: list[tuple[str, dict]] = []

        async def send_message(self, chatid: str, body: dict) -> dict:
            self.sent_messages.append((chatid, body))
            return {"errcode": 0}

    raw = b"\xff\xd8\xff\xe0" + b"0" * 1000
    conn = WecomLongConnection(bot_id="b", secret="s")
    fake = FakeClient()
    conn.client = fake
    media_id = await conn.upload_media(raw, media_type="image", filename="pic.jpg")
    assert media_id == "media-1"
    cmds = [cmd for cmd, _ in fake._ws_manager.commands]
    assert cmds == [
        "aibot_upload_media_init",
        "aibot_upload_media_chunk",
        "aibot_upload_media_finish",
    ]
    chunk_body = fake._ws_manager.commands[1][1]
    assert chunk_body["upload_id"] == "up-1"
    assert chunk_body["chunk_index"] == 0
    assert chunk_body["base64_data"]

    await conn.send_image_proactive("user-1", raw, "pic.jpg")
    assert fake.sent_messages[-1] == (
        "user-1",
        {"msgtype": "image", "image": {"media_id": "media-1"}},
    )

    with pytest.raises(RuntimeError, match="29,000,000"):
        await conn.upload_media(b"x" * 29_000_001, media_type="file", filename="too-big.bin")

    fake.sent_messages.clear()
    fake._ws_manager.commands.clear()
    await conn.send_file_proactive("user-1", b"%PDF-demo", "report.pdf")
    assert fake._ws_manager.commands[0][1]["type"] == "file"
    assert fake._ws_manager.commands[0][1]["filename"] == "report.pdf"
    assert fake.sent_messages == [("user-1", {"msgtype": "file", "file": {"media_id": "media-1"}})]

    fake.sent_messages.clear()
    fake._ws_manager.commands.clear()
    await conn.send_video_proactive("user-1", b"fake-mp4", "demo.mp4", title="测试视频")
    assert fake._ws_manager.commands[0][1]["type"] == "video"
    assert fake.sent_messages[-1] == (
        "user-1",
        {"msgtype": "video", "video": {"media_id": "media-1", "title": "测试视频"}},
    )


@pytest.mark.asyncio
async def test_wecom_long_streaming_sends_attached_file_proactively(tmp_path) -> None:
    from alice_agent.core.events.models import File
    from alice_agent.core.platform.adapters.wecom_ai_bot.sender import StreamSender

    config_manager = ConfigManager(root=tmp_path)
    config_manager.ensure_initialized()
    adapter = WecomAIBotAdapter(
        {
            "id": "file-bot",
            "type": "wecom_ai_bot",
            "name": "File Bot",
            "enable": True,
            "config": {"connection_mode": "long_connection", "merge_interval_ms": 10},
        },
        AdapterContext(config_manager=config_manager, event_sink=lambda e: None),
    )
    report = tmp_path / "report.txt"
    report.write_text("报告", encoding="utf-8")
    sent_files: list[tuple[str, bytes, str]] = []

    class FakeConn:
        async def send_file_proactive(self, chatid: str, raw: bytes, filename: str = "file.bin"):
            sent_files.append((chatid, raw, filename))
            return {"errcode": 0}

    adapter._long_conn = FakeConn()  # type: ignore[assignment]
    frames: list[tuple[str, bool]] = []

    async def fake_send(content: str, finish: bool) -> bool:
        frames.append((content, finish))
        return True

    sender = StreamSender(
        fake_send,
        merge_interval_ms=10,
        finish_retry_attempts=0,
        stream_id="file-stream",
    )
    sender.start()
    event = SimpleNamespace(
        stream_id="file-stream",
        connection_mode="long_connection",
        sink=sender,
        session_id="user-1",
        trace_id="trace-file",
        frame={},
    )

    async def gen():
        yield MessageChain(chain=[File(file="report.txt", name="研判报告.txt")], type="attachment")
        yield MessageChain.message("报告如下")

    await adapter.send_streaming(event, gen())
    assert sent_files == [("user-1", "报告".encode(), "研判报告.txt")]
    assert frames[-1] == ("报告如下", True)


@pytest.mark.asyncio
async def test_wecom_template_card_proactive_and_streaming(tmp_path) -> None:
    from alice_agent.core.events.models import TemplateCard
    from alice_agent.core.platform.adapters.wecom_ai_bot.long_connection import (
        WecomLongConnection,
    )
    from alice_agent.core.platform.adapters.wecom_ai_bot.sender import StreamSender

    class FakeClient:
        def __init__(self) -> None:
            self.sent_messages: list[tuple[str, dict]] = []
            self.updated_cards: list[tuple[dict, dict, list | None]] = []

        async def send_message(self, chatid: str, body: dict) -> dict:
            self.sent_messages.append((chatid, body))
            return {"errcode": 0}

        async def update_template_card(self, frame, card, userids=None):
            self.updated_cards.append((frame, card, userids))
            return {"errcode": 0}

    conn = WecomLongConnection(bot_id="b", secret="s")
    fake_client = FakeClient()
    conn.client = fake_client
    card = {"card_type": "text_notice", "main_title": {"title": "研判结果"}}
    await conn.send_template_card("user-1", card)
    assert fake_client.sent_messages == [
        ("user-1", {"msgtype": "template_card", "template_card": card})
    ]
    frame = {"headers": {"req_id": "req-card"}}
    updated = {"card_type": "text_notice", "main_title": {"title": "已确认"}}
    await conn.update_template_card(frame, updated, ["user-1"])
    assert fake_client.updated_cards == [(frame, updated, ["user-1"])]

    config_manager = ConfigManager(root=tmp_path)
    config_manager.ensure_initialized()
    adapter = WecomAIBotAdapter(
        {
            "id": "card-bot",
            "type": "wecom_ai_bot",
            "name": "Card Bot",
            "enable": True,
            "config": {"connection_mode": "long_connection", "merge_interval_ms": 10},
        },
        AdapterContext(config_manager=config_manager, event_sink=lambda e: None),
    )
    sent_cards: list[tuple[str, dict]] = []

    class FakeConn:
        async def send_template_card(self, chatid: str, card: dict):
            sent_cards.append((chatid, card))
            return {"errcode": 0}

    adapter._long_conn = FakeConn()  # type: ignore[assignment]

    async def fake_send(content: str, finish: bool) -> bool:
        return True

    sender = StreamSender(
        fake_send,
        merge_interval_ms=10,
        finish_retry_attempts=0,
        stream_id="card-stream",
    )
    sender.start()
    event = SimpleNamespace(
        stream_id="card-stream",
        connection_mode="long_connection",
        sink=sender,
        session_id="user-1",
        trace_id="trace-card",
        frame={},
    )

    async def gen():
        yield MessageChain(chain=[TemplateCard(card=card)], type="attachment")
        yield MessageChain.message("结论见卡片")

    await adapter.send_streaming(event, gen())
    assert sent_cards == [("user-1", card)]


@pytest.mark.asyncio
async def test_wecom_template_card_event_updates_card(tmp_path) -> None:
    config_manager = ConfigManager(root=tmp_path)
    config_manager.ensure_initialized()
    adapter = WecomAIBotAdapter(
        {
            "id": "card-bot",
            "type": "wecom_ai_bot",
            "name": "Card Bot",
            "enable": True,
            "config": {"connection_mode": "long_connection"},
        },
        AdapterContext(config_manager=config_manager, event_sink=lambda e: None),
    )
    updates: list[tuple[dict, dict, list | None]] = []

    class FakeConn:
        async def update_template_card(self, frame, card, userids=None):
            updates.append((frame, card, userids))
            return {"errcode": 0}

    adapter._long_conn = FakeConn()  # type: ignore[assignment]
    frame = {"headers": {"req_id": "event-req"}}
    body = {"from": {"userid": "user-1"}}
    event = {
        "eventtype": "template_card_event",
        "template_card_event": {"event_key": "confirm", "task_id": "task_123"},
    }
    await adapter._handle_template_card_event(frame, body, event)
    assert len(updates) == 1
    updated_frame, card, userids = updates[0]
    assert updated_frame == frame
    assert card["task_id"] == "task_123"
    assert card["main_title"]["desc"] == "confirm"
    assert card["card_action"]["type"] == 1
    assert card["card_action"]["url"].startswith("https://")
    assert userids == ["user-1"]
    event_log = tmp_path / "data" / "card_events.jsonl"
    assert event_log.is_file()
    saved = json.loads(event_log.read_text(encoding="utf-8").strip().splitlines()[-1])
    assert saved["event_key"] == "confirm"
    assert saved["task_id"] == "task_123"
    assert saved["userid"] == "user-1"
    assert saved["updated"] is True
