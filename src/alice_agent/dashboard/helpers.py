"""Shared dashboard HTTP helpers, constants and response utilities."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from fastapi.responses import JSONResponse


class ApiError(Exception):
    def __init__(
        self,
        status_code: int,
        message: str,
        *,
        code: str = "api_error",
        details: Any = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message
        self.code = code
        self.details = details


def ok(data: Any = None) -> JSONResponse:
    return JSONResponse({"data": data, "error": None})


def fail(
    status_code: int, message: str, code: str = "api_error", details: Any = None
) -> JSONResponse:
    return JSONResponse(
        {"data": None, "error": {"code": code, "message": message, "details": details}},
        status_code=status_code,
    )


API_KEY_SCOPES = ["chat", "sessions", "projects", "im", "system", "*"]


def _hash_api_key(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


PROVIDER_SOURCE_TEMPLATES = [
    {
        "id": "openai",
        "name": "OpenAI",
        "type": "openai_compatible",
        "api_base": "https://api.openai.com/v1",
        "description": "OpenAI 官方 API（OpenAI-compatible）",
    },
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "type": "openai_compatible",
        "api_base": "https://api.deepseek.com/v1",
        "description": "DeepSeek 开放平台",
    },
    {
        "id": "dashscope",
        "name": "阿里云百炼 / DashScope",
        "type": "openai_compatible",
        "api_base": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "description": "DashScope OpenAI 兼容模式",
    },
    {
        "id": "moonshot",
        "name": "Moonshot / Kimi",
        "type": "openai_compatible",
        "api_base": "https://api.moonshot.cn/v1",
        "description": "Moonshot 开放平台",
    },
    {
        "id": "openrouter",
        "name": "OpenRouter",
        "type": "openai_compatible",
        "api_base": "https://openrouter.ai/api/v1",
        "description": "OpenRouter 聚合网关",
    },
    {
        "id": "ollama",
        "name": "Ollama（本地）",
        "type": "openai_compatible",
        "api_base": "http://127.0.0.1:11434/v1",
        "description": "本地 Ollama OpenAI 兼容接口",
    },
    {
        "id": "custom",
        "name": "自定义 OpenAI-compatible",
        "type": "openai_compatible",
        "api_base": "",
        "description": "任意兼容 /chat/completions 的网关",
    },
]


_TRUNCATION_PATH_RE = re.compile(
    r"\.\.\.\[truncated \d+ chars; full output saved to ([^\]]+)\]\.\.\."
)


def expand_truncated_tool_messages(
    messages: list[dict[str, Any]], data_dir: Path | str
) -> list[dict[str, Any]]:
    """Replace saved truncated tool results with their full output for display."""
    allowed_dir = (Path(data_dir) / "temp" / "tool_results").resolve()
    for message in messages:
        if message.get("role") != "tool":
            continue
        content = str(message.get("content") or "")
        match = _TRUNCATION_PATH_RE.search(content)
        if not match:
            continue
        path = Path(match.group(1).strip()).expanduser().resolve()
        if not path.is_relative_to(allowed_dir) or not path.is_file():
            continue
        try:
            if path.stat().st_size > 20_000_000:
                continue
            full = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        message["content"] = full
        meta = message.get("meta")
        meta = dict(meta) if isinstance(meta, dict) else {}
        meta["expanded_from_truncated"] = True
        meta["full_output_path"] = str(path)
        message["meta"] = meta
    return messages
