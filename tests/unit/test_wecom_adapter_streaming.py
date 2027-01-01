from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from alice_agent.core.config.manager import ConfigManager
from alice_agent.core.events.models import MessageChain, Plain
from alice_agent.core.platform.adapters.wecom_ai_bot.adapter import WecomAIBotAdapter
from alice_agent.core.platform.adapters.wecom_ai_bot.sender import StreamSender
from alice_agent.core.platform.base import AdapterContext


@pytest.mark.asyncio
async def test_wecom_send_streaming_progress_replaced_by_answer(tmp_path) -> None:
    config_manager = ConfigManager(root=tmp_path)
    config_manager.ensure_initialized()
    bot_config = {
        "id": "w-bot",
        "type": "wecom_ai_bot",
        "name": "WeCom Bot",
        "enable": True,
        "config": {
            "connection_mode": "long_connection",
            "initial_respond_text": "收到！",
            "merge_interval_ms": 10,
        },
    }
    context = AdapterContext(config_manager=config_manager, event_sink=lambda event: None)
    adapter = WecomAIBotAdapter(bot_config, context)
    frames: list[tuple[str, bool]] = []

    async def fake_send(content: str, finish: bool) -> bool:
        frames.append((content, finish))
        return True

    sender = StreamSender(
        fake_send,
        merge_interval_ms=10,
        finish_retry_attempts=0,
        initial_text="收到！",
        stream_id="stream-1",
    )
    sender.start()
    event = SimpleNamespace(
        stream_id="stream-1",
        connection_mode="long_connection",
        sink=sender,
        session_id="s1",
        trace_id="t1",
        frame={},
    )

    async def gen():
        yield MessageChain(chain=[Plain(text="正在调用工具：read_file")], type="progress")
        # Simulate a tool call lasting longer than the merge window.
        await asyncio.sleep(0.04)
        yield MessageChain.message("研判")
        yield MessageChain.message("完成")

    await adapter.send_streaming(event, gen())

    assert frames[0] == ("收到！", False)
    assert any("正在调用工具" in content for content, _ in frames)
    assert frames[-1] == ("研判完成", True)
    assert all("正在调用工具" not in content for content, finish in frames if finish)
    assert adapter._sinks.get("stream-1") is None


@pytest.mark.asyncio
async def test_wecom_incoming_image_and_mixed_attachments(tmp_path) -> None:
    from alice_agent.core.events.models import Image, Plain

    config_manager = ConfigManager(root=tmp_path)
    config_manager.ensure_initialized()
    adapter = WecomAIBotAdapter(
        {
            "id": "w-bot",
            "type": "wecom_ai_bot",
            "name": "WeCom Bot",
            "enable": True,
            "config": {"connection_mode": "long_connection"},
        },
        AdapterContext(config_manager=config_manager, event_sink=lambda event: None),
    )

    jpeg = b"\xff\xd8\xff\xe0" + b"hello-jpeg"
    calls: list[tuple[str, str | None]] = []

    class FakeConn:
        async def download_file(self, url: str, aes_key: str | None = None):
            calls.append((url, aes_key))
            if url.endswith("mixed"):
                return jpeg + b"-2", "second.jpg"
            return jpeg, "cover.jpg"

    adapter._long_conn = FakeConn()  # type: ignore[assignment]
    incoming = await adapter.convert_message(
        {
            "message_data": {
                "msgtype": "image",
                "image": {"url": "https://media.example/img", "aeskey": "key-1"},
                "from": {"userid": "u1"},
                "chattype": "single",
                "msgid": "m1",
            }
        }
    )
    assert incoming.message_str == "[图片]"
    assert calls[-1] == ("https://media.example/img", "key-1")
    image = next(c for c in incoming.message if isinstance(c, Image))
    assert image.mime_type == "image/jpeg"
    saved = tmp_path / image.file
    assert saved.is_file() and saved.read_bytes() == jpeg
    assert image.file.startswith("data/incoming/")

    mixed = await adapter.convert_message(
        {
            "message_data": {
                "msgtype": "mixed",
                "mixed": {
                    "msg_item": [
                        {"msgtype": "text", "text": {"content": "看这张图"}},
                        {
                            "msgtype": "image",
                            "image": {"url": "https://media.example/mixed", "aeskey": "key-2"},
                        },
                    ]
                },
                "from": {"userid": "u1"},
                "chattype": "single",
                "msgid": "m2",
            }
        }
    )
    assert mixed.message_str == "看这张图"
    assert any(isinstance(c, Plain) and c.text == "看这张图" for c in mixed.message)
    mixed_image = next(c for c in mixed.message if isinstance(c, Image))
    assert (tmp_path / mixed_image.file).read_bytes() == jpeg + b"-2"


@pytest.mark.asyncio
async def test_wecom_stop_streaming_finishes_with_notice(tmp_path) -> None:
    config_manager = ConfigManager(root=tmp_path)
    config_manager.ensure_initialized()
    adapter = WecomAIBotAdapter(
        {
            "id": "w-stop",
            "type": "wecom_ai_bot",
            "name": "WeCom Bot",
            "enable": True,
            "config": {"connection_mode": "long_connection"},
        },
        AdapterContext(config_manager=config_manager, event_sink=lambda event: None),
    )
    finished: list[str] = []

    class FakeSink:
        latest_text = "已经输出的部分内容"

        async def finish(self, final_text: str | None = None) -> bool:
            finished.append(final_text or "")
            return True

    adapter._sinks["s1"] = FakeSink()  # type: ignore[assignment]
    event = SimpleNamespace(stream_id="s1", session_id="user-1")
    await adapter.stop_streaming(event)
    assert finished and "已经输出的部分内容" in finished[0]
    assert "已停止本次任务" in finished[0]
    assert "s1" not in adapter._sinks


@pytest.mark.asyncio
async def test_wecom_proactive_push_text_image_and_card(tmp_path) -> None:
    config_manager = ConfigManager(root=tmp_path)
    config_manager.ensure_initialized()
    adapter = WecomAIBotAdapter(
        {
            "id": "w-push",
            "type": "wecom_ai_bot",
            "name": "WeCom Push",
            "enable": True,
            "config": {"connection_mode": "long_connection"},
        },
        AdapterContext(config_manager=config_manager, event_sink=lambda event: None),
    )
    sent: list[tuple[str, object]] = []

    class FakeConn:
        async def send_markdown(self, chatid: str, content: str):
            sent.append(("markdown", (chatid, content)))

        async def send_image_proactive(self, chatid: str, raw: bytes, filename: str = "image.jpg"):
            sent.append(("image", (chatid, filename, len(raw))))

        async def send_template_card(self, chatid: str, card: dict):
            sent.append(("card", (chatid, card)))

    adapter._long_conn = FakeConn()  # type: ignore[assignment]
    from alice_agent.core.events.models import MessageChain, Plain, TemplateCard

    await adapter.send_by_session(
        {"target_id": "user-1", "session_id": "user-1"}, MessageChain(chain=[Plain(text="hi")])
    )
    assert sent[-1] == ("markdown", ("user-1", "hi"))

    card = {
        "card_type": "text_notice",
        "main_title": {"title": "推送"},
        "card_action": {"type": 1, "url": "https://example.com"},
    }
    await adapter.send_by_session(
        {"target_id": "user-1"}, MessageChain(chain=[TemplateCard(card=card)])
    )
    assert sent[-1] == ("card", ("user-1", card))


@pytest.mark.asyncio
async def test_wecom_incoming_voice_transcribed_and_saved(tmp_path) -> None:
    from alice_agent.core.events.models import File, Plain

    config_manager = ConfigManager(root=tmp_path)
    config_manager.ensure_initialized()

    class FakeProviderManager:
        async def transcribe_audio(
            self, data, filename, *, model_id=None, language=None, trace_id=None
        ):
            assert data.startswith(b"#!AMR")
            return "这是语音转写文本"

    adapter = WecomAIBotAdapter(
        {
            "id": "w-voice",
            "type": "wecom_ai_bot",
            "name": "WeCom Voice",
            "enable": True,
            "config": {"connection_mode": "long_connection", "auto_transcribe_voice": True},
        },
        AdapterContext(
            config_manager=config_manager,
            event_sink=lambda event: None,
            provider_manager=FakeProviderManager(),
        ),
    )
    amr = b"#!AMR\n" + b"fake-audio"

    class FakeConn:
        async def download_file(self, url: str, aes_key: str | None = None):
            assert url == "https://media.example/voice"
            assert aes_key == "voice-key"
            return amr, "voice.amr"

    adapter._long_conn = FakeConn()  # type: ignore[assignment]
    incoming = await adapter.convert_message(
        {
            "message_data": {
                "msgtype": "voice",
                "voice": {"url": "https://media.example/voice", "aeskey": "voice-key"},
                "from": {"userid": "u1"},
                "chattype": "single",
                "msgid": "v1",
            }
        }
    )
    assert incoming.message_str == "这是语音转写文本"
    assert any(isinstance(c, Plain) and c.text == "这是语音转写文本" for c in incoming.message)
    voice_file = next(c for c in incoming.message if isinstance(c, File))
    assert voice_file.name == "voice.amr"
    assert voice_file.file.startswith("data/incoming/")
    assert (tmp_path / voice_file.file).read_bytes() == amr
