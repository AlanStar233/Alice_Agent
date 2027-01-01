"""Unified event, message and result models shared by all adapters."""

from __future__ import annotations

from collections.abc import AsyncGenerator, AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field


class Plain(BaseModel):
    type: str = "plain"
    text: str = ""


class At(BaseModel):
    type: str = "at"
    qq: str = ""
    name: str = ""


class Image(BaseModel):
    type: str = "image"
    file: str = ""
    url: str = ""
    base64: str = ""
    mime_type: str = "image/png"


class File(BaseModel):
    type: str = "file"
    file: str = ""
    name: str = ""


class Record(BaseModel):
    type: str = "record"
    file: str = ""


class Json(BaseModel):
    type: str = "json"
    data: dict[str, Any] = Field(default_factory=dict)


class TemplateCard(BaseModel):
    type: str = "template_card"
    card: dict[str, Any] = Field(default_factory=dict)


class Quote(BaseModel):
    type: str = "quote"
    sender_name: str = ""
    message_id: str = ""
    content: str = ""


class Forward(BaseModel):
    type: str = "forward"
    title: str = "合并转发"
    content: str = ""
    message_count: int = 0


class MessageChain(BaseModel):
    chain: list[Any] = Field(default_factory=list)
    type: str | None = None

    @classmethod
    def message(cls, text: str, type: str | None = None) -> MessageChain:
        return cls(chain=[Plain(text=text)], type=type)

    def get_plain_text(self) -> str:
        return "".join(
            c.text if isinstance(c, Plain) else (getattr(c, "text", "") or "") for c in self.chain
        )

    def squash_plain(self) -> None:
        merged: list[Any] = []
        for comp in self.chain:
            if merged and isinstance(comp, Plain) and isinstance(merged[-1], Plain):
                merged[-1] = Plain(text=merged[-1].text + comp.text)
            elif isinstance(comp, Plain) and not comp.text:
                continue
            else:
                merged.append(comp)
        self.chain = merged

    def __bool__(self) -> bool:
        return bool(self.chain)


class MessageEventResult:
    """Pipeline result: either a complete chain or an async stream of chains."""

    def __init__(
        self,
        chain: list[Any] | None = None,
        *,
        result_content_type: Literal["normal", "streaming", "streaming_finish"] = "normal",
        async_stream: AsyncIterator[MessageChain] | None = None,
    ) -> None:
        self.chain: list[Any] = chain or []
        self.result_content_type = result_content_type
        self.async_stream = async_stream

    def is_model_result(self) -> bool:
        return True


@dataclass
class PlatformMetadata:
    name: str
    description: str
    id: str
    support_streaming_message: bool = True
    support_proactive_message: bool = True
    supported_components: list[str] = field(default_factory=list)


@dataclass
class IncomingMessage:
    message_id: str
    message_str: str
    sender_id: str
    sender_name: str
    session_id: str
    platform_name: str
    adapter_id: str
    raw_message: Any = None
    group_id: str = ""
    message_type: str = "friend"  # friend | group
    message: list[Any] = field(default_factory=list)
    timestamp: int = 0
    self_id: str = ""


class AstrMessageEvent:
    """Platform-neutral event passed through the pipeline to the Agent runtime."""

    def __init__(
        self,
        message_str: str,
        message_obj: IncomingMessage,
        platform_meta: PlatformMetadata,
        session_id: str,
        adapter: Any,
        *,
        is_wake: bool = False,
        trace_id: str | None = None,
    ) -> None:
        self.message_str = message_str
        self.message_obj = message_obj
        self.platform_meta = platform_meta
        self.session_id = session_id
        self.adapter = adapter
        self.is_wake = is_wake
        self.trace_id = trace_id or uuid4().hex
        self.unified_msg_origin = self._build_umo(message_obj, platform_meta, session_id)
        self._result: MessageEventResult | None = None
        self._extras: dict[str, Any] = {}
        self._stopped = False
        self._has_send_oper = False
        self.requires_stream_break_on_tool_start = False

    @staticmethod
    def _build_umo(message_obj: IncomingMessage, meta: PlatformMetadata, session_id: str) -> str:
        return f"{meta.name}:{meta.id}:{message_obj.message_type}:{session_id}"

    # ---- accessors -----------------------------------------------------
    def get_sender_id(self) -> str:
        return self.message_obj.sender_id

    def get_sender_name(self) -> str:
        return self.message_obj.sender_name

    def get_group_id(self) -> str:
        return self.message_obj.group_id

    def get_session_id(self) -> str:
        return self.session_id

    def get_platform_name(self) -> str:
        return self.platform_meta.name

    def get_platform_id(self) -> str:
        return self.platform_meta.id

    def get_message_str(self) -> str:
        return self.message_str

    def get_extra(self, key: str, default: Any = None) -> Any:
        return self._extras.get(key, default)

    def set_extra(self, key: str, value: Any) -> None:
        self._extras[key] = value

    # ---- result / control ----------------------------------------------
    def set_result(self, result: MessageEventResult) -> None:
        self._result = result

    def get_result(self) -> MessageEventResult | None:
        return self._result

    def stop_event(self) -> None:
        self._stopped = True

    def is_stopped(self) -> bool:
        return self._stopped

    # ---- delivery ------------------------------------------------------
    async def send(self, message: MessageChain) -> None:
        self._has_send_oper = True
        await self.adapter.send(self, message)

    async def send_streaming(
        self, generator: AsyncGenerator[MessageChain, None], use_fallback: bool = False
    ) -> None:
        self._has_send_oper = True
        await self.adapter.send_streaming(self, generator)

    async def send_typing(self) -> None:
        return None

    async def stop_typing(self) -> None:
        return None

    def __repr__(self) -> str:
        return (
            f"<AstrMessageEvent umo={self.unified_msg_origin} "
            f"trace={self.trace_id} wake={self.is_wake}>"
        )
