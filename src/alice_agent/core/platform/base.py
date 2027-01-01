"""Platform adapter abstraction and registry."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator, Callable
from dataclasses import dataclass
from typing import Any

from alice_agent.core.events.models import (
    AstrMessageEvent,
    IncomingMessage,
    MessageChain,
    PlatformMetadata,
)


@dataclass
class AdapterStatus:
    state: str = "stopped"  # stopped | connecting | connected | error
    detail: str = ""
    last_error: str = ""
    started_at: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "detail": self.detail,
            "last_error": self.last_error,
            "started_at": self.started_at,
        }


class AdapterContext:
    """Dependencies handed to adapters by PlatformManager."""

    def __init__(
        self,
        config_manager: Any,
        event_sink: Callable[[AstrMessageEvent], Any],
        *,
        hub: Any = None,
        session_store: Any = None,
        provider_manager: Any = None,
    ):
        self.config_manager = config_manager
        self.event_sink = event_sink
        self.hub = hub
        self.session_store = session_store
        self.provider_manager = provider_manager


class PlatformAdapter(ABC):
    """Base class for all IM adapters (one instance per bot)."""

    adapter_type: str = ""
    supports_streaming: bool = True

    def __init__(self, bot_config: dict[str, Any], context: AdapterContext) -> None:
        self.bot_config = bot_config
        self.context = context
        self.bot_id = str(bot_config.get("id", ""))
        self.config: dict[str, Any] = dict(bot_config.get("config") or {})
        self.bot_name = str(bot_config.get("name") or self.bot_id)
        self._status = AdapterStatus()

    def meta(self) -> PlatformMetadata:
        return PlatformMetadata(
            name=self.adapter_type,
            description=self.adapter_type,
            id=self.bot_id,
            support_streaming_message=self.supports_streaming,
            support_proactive_message=False,
            supported_components=["plain"],
        )

    def status(self) -> AdapterStatus:
        return self._status

    def set_status(self, state: str, detail: str = "", last_error: str = "") -> None:
        self._status.state = state
        self._status.detail = detail
        self._status.last_error = last_error
        if state == "connected" and self._status.started_at is None:
            import time

            self._status.started_at = time.time()

    @abstractmethod
    async def start(self) -> None: ...

    @abstractmethod
    async def stop(self) -> None: ...

    @abstractmethod
    async def convert_message(self, raw: Any) -> IncomingMessage: ...

    def create_event(self, message: IncomingMessage) -> AstrMessageEvent:
        return AstrMessageEvent(
            message.message_str,
            message,
            self.meta(),
            message.session_id,
            self,
            is_wake=True,
        )

    async def emit_message(self, raw: Any) -> AstrMessageEvent:
        """Convert raw payload and push the event into the EventBus."""
        incoming = await self.convert_message(raw)
        event = self.create_event(incoming)
        result = self.context.event_sink(event)
        if hasattr(result, "__await__"):
            await result
        return event

    @abstractmethod
    async def send(self, event: AstrMessageEvent, chain: MessageChain) -> None: ...

    async def send_streaming(
        self, event: AstrMessageEvent, generator: AsyncGenerator[MessageChain, None]
    ) -> None:
        """Fallback for adapters without real streaming: collect then send."""
        parts: list[Any] = []
        async for chain in generator:
            parts.extend(chain.chain)
        await self.send(event, MessageChain(chain=parts))

    async def stop_streaming(self, event: Any) -> None:
        """Best-effort cleanup when an active turn is cancelled (e.g. /stop)."""
        return None

    @abstractmethod
    async def send_by_session(self, session: Any, chain: MessageChain) -> None: ...
