"""WeCom AI Bot event subclass with stream/req metadata."""

from __future__ import annotations

from typing import Any

from alice_agent.core.events.models import (
    AstrMessageEvent,
    IncomingMessage,
    PlatformMetadata,
)


class WecomAIBotMessageEvent(AstrMessageEvent):
    def __init__(
        self,
        message_str: str,
        message_obj: IncomingMessage,
        platform_meta: PlatformMetadata,
        session_id: str,
        adapter: Any,
        *,
        stream_id: str,
        req_id: str,
        connection_mode: str,
        frame: dict[str, Any] | None = None,
        callback_params: dict[str, str] | None = None,
        sink: Any = None,
        is_wake: bool = True,
    ) -> None:
        super().__init__(
            message_str,
            message_obj,
            platform_meta,
            session_id,
            adapter,
            is_wake=is_wake,
            trace_id=None,
        )
        self.stream_id = stream_id
        self.req_id = req_id
        self.connection_mode = connection_mode
        self.frame = frame or {}
        self.callback_params = callback_params or {}
        self.sink = sink
