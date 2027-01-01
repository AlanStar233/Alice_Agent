"""Deterministic mock provider for local demos and tests."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

from ..base import ChatProvider, LLMChunk


class MockProvider(ChatProvider):
    async def list_models(self) -> list[str]:
        return ["echo", "reasoning"]

    async def transcribe(self, data: bytes, filename: str, *, language: str | None = None) -> str:
        return f"[mock transcript] {filename} ({len(data)} bytes)"

    async def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            seed = sum(ord(ch) for ch in str(text)) % 97
            vectors.append([round(((seed + idx * 13) % 29) / 29.0, 4) for idx in range(16)])
        return vectors

    async def chat_stream(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        thinking_level: str | None = None,
    ) -> AsyncIterator[LLMChunk]:
        last_user = ""
        for message in reversed(messages):
            if message.get("role") == "user":
                last_user = _content_to_text(message.get("content"))
                break
        if self.model_config.get("reasoning"):
            yield LLMChunk(type="reasoning", text="正在分析用户问题……")
            await asyncio.sleep(0)
        reply = f"[mock] 收到：{last_user}" if last_user else "[mock] 你好，我是 Alice。"
        chunk_size = int(self.source_config.get("chunk_size") or 6)
        for idx in range(0, len(reply), chunk_size):
            yield LLMChunk(type="text", text=reply[idx : idx + chunk_size])
            await asyncio.sleep(0)
        prompt_tokens = sum(len(str(m.get("content") or "")) for m in messages) // 4
        yield LLMChunk(
            type="usage",
            usage={
                "prompt_tokens": prompt_tokens,
                "completion_tokens": len(reply) // 4,
            },
        )
        yield LLMChunk(type="done", finish_reason="stop")


def _content_to_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(str(part.get("text") or "") for part in content if isinstance(part, dict))
    return str(content or "")
