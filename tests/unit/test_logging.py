from __future__ import annotations

import logging
import re

import pytest

from alice_agent.core.utils.event_hub import EventHub
from alice_agent.core.utils.logging import (
    ColorConsoleFormatter,
    EventHubLogHandler,
    MillisecondFormatter,
    SDKLoggerBridge,
    translate_sdk_message,
    unescape_unicode_escapes,
)


def _record(level: int, message: str, name: str = "alice_agent.test") -> logging.LogRecord:
    return logging.LogRecord(
        name=name,
        level=level,
        pathname=__file__,
        lineno=1,
        msg=message,
        args=(),
        exc_info=None,
        func="test",
    )


def test_unescape_unicode_escapes_handles_chinese_and_emoji() -> None:
    assert unescape_unicode_escapes(r"\u4f60\u597d") == "你好"
    assert (
        unescape_unicode_escapes(r'{"text": {"content": "\u7a3f\u4ef6"}}')
        == '{"text": {"content": "稿件"}}'
    )
    # surrogate pair for emoji
    assert unescape_unicode_escapes(r"\ud83d\ude00") == "😀"
    # plain text untouched
    assert unescape_unicode_escapes("已经中文") == "已经中文"


def test_millisecond_formatter_and_colors() -> None:
    formatter = MillisecondFormatter("%(message)s")
    text = formatter.formatTime(_record(logging.INFO, "hi"))
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}", text)

    plain = ColorConsoleFormatter(use_color=False).format(_record(logging.INFO, "中文消息"))
    assert "中文消息" in plain
    assert "\x1b[" not in plain
    assert re.match(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3} \[INFO\]", plain)

    colored = ColorConsoleFormatter(use_color=True).format(_record(logging.ERROR, "出错了"))
    assert "\x1b[" in colored
    assert "出错了" in colored
    # No wide padding between level and logger/message.
    stripped = re.sub(r"\x1b\[[0-9;]*m", "", colored)
    assert re.match(
        r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3} ERROR alice_agent\.test: 出错了$", stripped
    )


def test_event_hub_log_handler_publishes_log_record() -> None:
    hub = EventHub()
    handler = EventHubLogHandler(hub)
    logger = logging.getLogger("alice_agent.test_hub")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        logger.info("消息内容 %s", "中文")
    finally:
        logger.removeHandler(handler)
    logs = hub.recent_logs()
    assert logs
    last = logs[-1]
    assert last["level"] == "INFO"
    assert last["message"] == "消息内容 中文"
    assert "消息内容 中文" in last["text"]
    assert re.search(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}", last["text"])


def test_sdk_logger_bridge_unescapes_and_routes(caplog) -> None:
    bridge = SDKLoggerBridge("alice_agent.test_sdk")
    with caplog.at_level(logging.DEBUG, logger="alice_agent.test_sdk"):
        bridge.debug(r'Received push message: {"text": {"content": "\u7a3f\u4ef6"}}')
        bridge.warn("警告")
    assert any(
        "稿件" in rec.getMessage() and rec.levelno == logging.DEBUG for rec in caplog.records
    )
    assert any(
        rec.getMessage() == "警告" and rec.levelno == logging.WARNING for rec in caplog.records
    )


def test_sdk_message_translations(caplog) -> None:
    assert translate_sdk_message("Heartbeat sent") == "发送心跳"
    assert translate_sdk_message("Received heartbeat ack") == "收到心跳回执"
    assert (
        translate_sdk_message("Heartbeat sent (awaiting 2 pong)") == "发送心跳（等待第 2 次回执）"
    )
    assert translate_sdk_message("Reply ack received for reqId: abc") == "收到回复回执，reqId: abc"
    assert translate_sdk_message("WebSocket connection closed: bye") == "WebSocket 连接已关闭: bye"
    assert "收到推送消息" in translate_sdk_message(
        'Received push message: {"text":{"content":"\u7a3f\u4ef6"}}'
    )

    bridge = SDKLoggerBridge("alice_agent.test_sdk_cn")
    with caplog.at_level(logging.DEBUG, logger="alice_agent.test_sdk_cn"):
        bridge.debug("Heartbeat sent")
        bridge.debug(r'Received push message: {"text": {"content": "\u7a3f\u4ef6"}}')
    messages = [rec.getMessage() for rec in caplog.records]
    assert "发送心跳" in messages
    assert any("收到推送消息" in m and "稿件" in m for m in messages)


@pytest.mark.asyncio
async def test_event_hub_close_streams_terminates_sse_subscribers() -> None:
    import asyncio

    hub = EventHub()

    async def collect():
        items = []
        async for event in hub.stream(heartbeat_seconds=10):
            items.append(event)
        return items

    task = asyncio.create_task(collect())
    await asyncio.sleep(0)
    hub.close_streams()
    items = await asyncio.wait_for(task, timeout=2)
    assert items == []
    # publishing after close is ignored and doesn't raise
    hub.publish("log", {"message": "ignored"})


def test_access_log_noise_filter_drops_static_assets_only() -> None:
    from alice_agent.core.utils.logging import AccessLogNoiseFilter

    filt = AccessLogNoiseFilter()

    def access_record(method: str, path: str, status: int) -> logging.LogRecord:
        return logging.LogRecord(
            name="uvicorn.access",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg='%s - "%s %s HTTP/%s" %d',
            args=("127.0.0.1:1234", method, path, "1.1", status),
            exc_info=None,
            func="access",
        )

    assert not filt.filter(
        access_record("GET", "/assets/outfit-latin-500-normal-B4qcjdHo.woff2", 200)
    )
    assert not filt.filter(access_record("GET", "/favicon.ico", 200))
    assert not filt.filter(access_record("GET", "/assets/index.js?v=1", 304))
    # API / webhook XHR requests stay visible.
    assert filt.filter(access_record("GET", "/api/v1/sessions", 200))
    assert filt.filter(access_record("POST", "/api/v1/open/chat", 200))
    assert filt.filter(access_record("POST", "/webhooks/wecom/bot1", 200))
    # Failed asset requests stay visible for troubleshooting.
    assert filt.filter(access_record("GET", "/assets/missing.js", 404))
