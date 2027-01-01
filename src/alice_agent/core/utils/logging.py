"""Logging setup: millisecond timestamps, colored console output, EventHub bridge."""

from __future__ import annotations

import logging
import os
import re
import sys
from datetime import datetime
from typing import Any

from .event_hub import EventHub

_UNICODE_ESCAPE_RE = re.compile(
    r"\\u([dD][89abAB][0-9a-fA-F]{2})\\u([dD][c-fC-F][0-9a-fA-F]{2})|\\u([0-9a-fA-F]{4})"
)

_LEVEL_COLORS = {
    "DEBUG": "\x1b[90m",  # dim gray
    "INFO": "\x1b[36m",  # cyan
    "WARNING": "\x1b[33m",  # yellow
    "ERROR": "\x1b[31m",  # red
    "CRITICAL": "\x1b[1;31m",  # bold red
}
_RESET = "\x1b[0m"
_DIM = "\x1b[90m"
_CYAN = "\x1b[36m"


def unescape_unicode_escapes(text: str) -> str:
    """Decode ``\\uXXXX`` sequences (including surrogate pairs) for readable logs."""

    def repl(match: re.Match[str]) -> str:
        if match.group(1):
            high = int(match.group(1), 16)
            low = int(match.group(2), 16)
            return chr(0x10000 + ((high - 0xD800) << 10) + (low - 0xDC00))
        return chr(int(match.group(3), 16))

    return _UNICODE_ESCAPE_RE.sub(repl, text)


class MillisecondFormatter(logging.Formatter):
    """Format timestamps as ``YYYY-MM-DD HH:MM:SS.mmm``."""

    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:  # noqa: N802
        dt = datetime.fromtimestamp(record.created)
        return f"{dt.strftime('%Y-%m-%d %H:%M:%S')}.{int(record.msecs):03d}"


class ColorConsoleFormatter(MillisecondFormatter):
    """Millisecond formatter with ANSI color by level for terminal output."""

    def __init__(self, *, use_color: bool = True) -> None:
        super().__init__("%(message)s")
        self.use_color = use_color

    def format(self, record: logging.LogRecord) -> str:
        ts = self.formatTime(record)
        message = record.getMessage()
        if record.exc_info:
            message += "\n" + self.formatException(record.exc_info)
        if not self.use_color:
            return f"{ts} [{record.levelname}] {record.name}: {message}"
        color = _LEVEL_COLORS.get(record.levelname, "")
        level_colored = f"{color}{record.levelname}{_RESET}" if color else record.levelname
        msg_color = color if record.levelno >= logging.WARNING else ""
        msg = f"{msg_color}{message}{_RESET}" if msg_color else message
        return f"{_DIM}{ts}{_RESET} {level_colored} {_CYAN}{record.name}{_RESET}: {msg}"


def _color_enabled() -> bool:
    override = os.environ.get("ALICE_LOG_COLOR", "").strip().lower()
    if override in {"1", "true", "yes", "on"}:
        return True
    if override in {"0", "false", "no", "off"} or "NO_COLOR" in os.environ:
        return False
    try:
        return sys.stderr.isatty()
    except Exception:
        return False


class EventHubLogHandler(logging.Handler):
    def __init__(self, hub: EventHub) -> None:
        super().__init__()
        self.hub = hub
        self._formatter = MillisecondFormatter("%(message)s")
        self.setFormatter(self._formatter)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            ts = self._formatter.formatTime(record)
            message = record.getMessage()
            self.hub.publish(
                "log",
                {
                    "time": record.created,
                    "level": record.levelname,
                    "logger": record.name,
                    "message": message,
                    "text": f"{ts} [{record.levelname}] {record.name}: {message}",
                },
            )
        except Exception:
            pass


_SDK_MESSAGE_TRANSLATIONS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"^Received push message: (.*)$", re.S), r"收到推送消息: \1"),
    (re.compile(r"^Received event callback: (.*)$", re.S), r"收到事件回调: \1"),
    (re.compile(r"^Received unhandled message type: (.*)$", re.S), r"收到未处理的消息类型: \1"),
    (re.compile(r"^Received unknown frame: (.*)$", re.S), r"收到未知帧: \1"),
    (re.compile(r"^Heartbeat sent \(awaiting (\d+) pong\)$"), r"发送心跳（等待第 \1 次回执）"),
    (re.compile(r"^Heartbeat sent$"), "发送心跳"),
    (re.compile(r"^Received heartbeat ack$"), "收到心跳回执"),
    (re.compile(r"^Heartbeat ack error: (.*)$", re.S), r"心跳回执错误: \1"),
    (re.compile(r"^Heartbeat timer started, interval: (\d+)ms$"), r"心跳定时器已启动，间隔 \1ms"),
    (re.compile(r"^Heartbeat timer stopped$"), "心跳定时器已停止"),
    (
        re.compile(
            r"^No heartbeat ack received for (\d+) consecutive pings, connection considered dead$"
        ),
        r"连续 \1 次心跳未收到回执，判定连接已断开",
    ),
    (re.compile(r"^Failed to send heartbeat: (.*)$", re.S), r"发送心跳失败: \1"),
    (re.compile(r"^Connecting to WebSocket: (.*)$", re.S), r"正在连接 WebSocket: \1"),
    (
        re.compile(r"^WebSocket connection established, sending auth\.\.\.$"),
        "WebSocket 已连接，正在发送认证...",
    ),
    (
        re.compile(r"^Failed to create WebSocket connection: (.*)$", re.S),
        r"创建 WebSocket 连接失败: \1",
    ),
    (re.compile(r"^Auth frame sent$"), "认证帧已发送"),
    (re.compile(r"^Failed to send auth frame: (.*)$", re.S), r"发送认证帧失败: \1"),
    (re.compile(r"^Authentication successful$"), "认证成功"),
    (re.compile(r"^Authenticated$"), "已认证"),
    (re.compile(r"^Authentication failed: (.*)$", re.S), r"认证失败: \1"),
    (re.compile(r"^WebSocket connection closed: (.*)$", re.S), r"WebSocket 连接已关闭: \1"),
    (re.compile(r"^WebSocket error: (.*)$", re.S), r"WebSocket 错误: \1"),
    (
        re.compile(r"^Failed to parse WebSocket message: (.*)$", re.S),
        r"解析 WebSocket 消息失败: \1",
    ),
    (
        re.compile(r"^Reconnecting in (\d+)ms \(attempt (\d+)\)\.\.\.$"),
        r"将在 \1ms 后重连（第 \2 次）...",
    ),
    (
        re.compile(r"^Max reconnect attempts reached \((\d+)\), giving up$"),
        r"已达最大重连次数（\1），放弃重连",
    ),
    (
        re.compile(r"^Reply message sent via WebSocket, reqId: (\S+), queue length: (\d+)$"),
        r"回复消息已通过 WebSocket 发送，reqId: \1，队列长度: \2",
    ),
    (
        re.compile(r"^Failed to send reply for reqId (\S+): (.*)$", re.S),
        r"发送回复失败，reqId \1: \2",
    ),
    (
        re.compile(r"^Reply ack timeout \(([^)]+)s\) for reqId: (\S+)$"),
        r"等待回复回执超时（\1s），reqId: \2",
    ),
    (re.compile(r"^Reply ack error: (.*)$", re.S), r"回复回执错误: \1"),
    (re.compile(r"^Reply ack received for reqId: (\S+)$"), r"收到回复回执，reqId: \1"),
    (
        re.compile(
            r"^Reply queue for reqId (\S+) exceeds max size \((\d+)\), rejecting new message$"
        ),
        r"reqId \1 的回复队列超过上限（\2），拒绝新消息",
    ),
    (re.compile(r"^WebSocket connection manually closed$"), "WebSocket 连接已手动关闭"),
    (re.compile(r"^Establishing WebSocket connection\.\.\.$"), "正在建立 WebSocket 连接..."),
    (re.compile(r"^Disconnecting\.\.\.$"), "正在断开连接..."),
    (re.compile(r"^Disconnected$"), "已断开连接"),
    (re.compile(r"^Client already connected$"), "客户端已连接"),
    (re.compile(r"^Client not connected$"), "客户端未连接"),
    (re.compile(r"^Downloading file\.\.\.$"), "正在下载文件..."),
    (re.compile(r"^File downloaded successfully$"), "文件下载成功"),
    (re.compile(r"^File download failed: (.*)$", re.S), r"文件下载失败: \1"),
    (re.compile(r"^Downloading and decrypting file\.\.\.$"), "正在下载并解密文件..."),
    (re.compile(r"^File downloaded and decrypted successfully$"), "文件下载并解密成功"),
    (re.compile(r"^File download/decrypt failed: (.*)$", re.S), r"文件下载/解密失败: \1"),
    (
        re.compile(r"^No aes_key provided, returning raw file data$"),
        "未提供 aes_key，返回原始文件数据",
    ),
    (re.compile(r"^Failed to handle message: (.*)$", re.S), r"处理消息失败: \1"),
]


def translate_sdk_message(text: str) -> str:
    """Translate common wecom-aibot-python-sdk log messages into Chinese."""
    for pattern, replacement in _SDK_MESSAGE_TRANSLATIONS:
        if pattern.match(text):
            return pattern.sub(replacement, text)
    return text


class SDKLoggerBridge:
    """Adapter from wecom-aibot-python-sdk's Logger protocol to Python logging."""

    def __init__(self, name: str = "alice_agent.wecom.sdk") -> None:
        self._logger = logging.getLogger(name)

    @staticmethod
    def _clean(message: Any, args: tuple[Any, ...]) -> str:
        text = str(message)
        if args:
            try:
                text = text % args
            except Exception:
                text = text + " " + " ".join(str(a) for a in args)
        return translate_sdk_message(unescape_unicode_escapes(text))

    def debug(self, message: str, *args: object) -> None:
        self._logger.debug(self._clean(message, args))

    def info(self, message: str, *args: object) -> None:
        self._logger.info(self._clean(message, args))

    def warn(self, message: str, *args: object) -> None:
        self._logger.warning(self._clean(message, args))

    def error(self, message: str, *args: object) -> None:
        self._logger.error(self._clean(message, args))


_configured = False
_ACCESS_REQUEST_RE = re.compile(r'"([A-Z]+) (\S+) HTTP/[^"]+" (\d{3})')
_STATIC_ASSET_PREFIXES = (
    "/assets/",
    "/favicon",
    "/apple-touch-icon",
    "/robots.txt",
    "/manifest",
)
_STATIC_ASSET_SUFFIXES = (
    ".js",
    ".mjs",
    ".css",
    ".map",
    ".woff",
    ".woff2",
    ".ttf",
    ".otf",
    ".eot",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".avif",
    ".svg",
    ".ico",
)


class AccessLogNoiseFilter(logging.Filter):
    """Drop successful non-XHR static asset requests from uvicorn access logs."""

    @staticmethod
    def _is_static_asset(path: str) -> bool:
        clean = path.lower().split("?", 1)[0]
        if clean.startswith(_STATIC_ASSET_PREFIXES):
            return True
        return clean.endswith(_STATIC_ASSET_SUFFIXES)

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            return True
        match = _ACCESS_REQUEST_RE.search(message)
        if not match:
            return True
        method, path, status_text = match.groups()
        try:
            status = int(status_text)
        except ValueError:
            return True
        if method not in {"GET", "HEAD"} or status >= 400:
            return True
        if path.startswith(("/api/", "/webhooks/")):
            return True
        return not self._is_static_asset(path)


def setup_logging(level: str, hub: EventHub) -> None:
    global _configured
    root = logging.getLogger()
    root.setLevel(getattr(logging, str(level).upper(), logging.INFO))
    if not _configured:
        stream_handler = logging.StreamHandler(sys.stderr)
        stream_handler.setFormatter(ColorConsoleFormatter(use_color=_color_enabled()))
        if hasattr(sys.stderr, "reconfigure"):
            try:
                sys.stderr.reconfigure(encoding="utf-8")
            except Exception:
                pass
        root.addHandler(stream_handler)
        _configured = True
    # Attach one hub handler (replace previous if re-called).
    for handler in list(root.handlers):
        if isinstance(handler, EventHubLogHandler):
            root.removeHandler(handler)
    root.addHandler(EventHubLogHandler(hub))
    # MCP SDK / HTTP transport logs raw URLs (POST /mcp); tool call details are
    # logged with payload and status by McpManager instead.
    for noisy_logger in ("httpx", "httpcore"):
        logging.getLogger(noisy_logger).setLevel(logging.WARNING)
    access_logger = logging.getLogger("uvicorn.access")
    if not any(isinstance(item, AccessLogNoiseFilter) for item in access_logger.filters):
        access_logger.addFilter(AccessLogNoiseFilter())


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)


def event_dict(**kwargs: Any) -> dict[str, Any]:
    return kwargs
