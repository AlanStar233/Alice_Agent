"""Provider abstractions and shared entities."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any


class ProviderError(RuntimeError):
    """Raised when a provider request fails."""


@dataclass
class LLMChunk:
    type: str  # text | reasoning | tool_call | usage | done
    text: str = ""
    tool_call: dict[str, Any] | None = None
    usage: dict[str, Any] | None = None
    finish_reason: str | None = None


@dataclass
class ProviderCapabilities:
    streaming: bool = True
    tools: bool = False
    reasoning: bool = False
    context_window: int = 128000


@dataclass
class ChatProvider(ABC):
    source_config: dict[str, Any] = field(default_factory=dict)
    model_config: dict[str, Any] = field(default_factory=dict)

    @property
    def timeout(self) -> float:
        model_timeout = self.model_config.get("timeout") or 0
        if model_timeout:
            return float(model_timeout)
        return float(self.source_config.get("timeout") or 120)

    @abstractmethod
    def chat_stream(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
    ) -> AsyncIterator[LLMChunk]: ...

    async def list_models(self) -> list[str]:
        return [str(self.model_config.get("model") or "")]

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            streaming=True,
            tools=True,
            reasoning=bool(self.model_config.get("reasoning")),
            context_window=int(self.model_config.get("max_context_tokens") or 128000),
        )
