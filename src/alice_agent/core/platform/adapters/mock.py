"""Mock adapter for local development and end-to-end tests."""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncGenerator
from typing import Any

from alice_agent.core.events.models import (
    AstrMessageEvent,
    Image,
    IncomingMessage,
    MessageChain,
    Plain,
)
from alice_agent.core.platform.base import AdapterContext, PlatformAdapter
from alice_agent.core.platform.registry import registry
from alice_agent.core.utils.message_parser import parse_reference_components


@registry.register
class MockAdapter(PlatformAdapter):
    adapter_type = "mock"
    supports_streaming = True

    def __init__(self, bot_config: dict[str, Any], context: AdapterContext) -> None:
        super().__init__(bot_config, context)
        self.bot_name = str(self.config.get("display_name") or bot_config.get("name") or "Mock Bot")
        self.sent_messages: list[dict[str, Any]] = []
        self.stream_frames: list[dict[str, Any]] = []

    async def start(self) -> None:
        self.set_status("connected", detail="mock adapter ready")

    async def stop(self) -> None:
        self.set_status("stopped")

    async def convert_message(self, raw: Any) -> IncomingMessage:
        payload = raw if isinstance(raw, dict) else {"text": str(raw)}
        text = str(payload.get("text") or "")
        user_id = str(payload.get("user_id") or "local")
        session_key = str(payload.get("session_id") or payload.get("group_id") or user_id)
        components: list[Any] = [Plain(text=text)]
        components.extend(parse_reference_components(payload))
        return IncomingMessage(
            message_id=str(payload.get("message_id") or uuid.uuid4()),
            message_str=text,
            sender_id=user_id,
            sender_name=str(payload.get("user_name") or user_id),
            session_id=session_key,
            platform_name=self.adapter_type,
            adapter_id=self.bot_id,
            raw_message=payload,
            group_id=str(payload.get("group_id") or ""),
            message_type="group" if payload.get("group_id") else "friend",
            message=components,
            timestamp=int(time.time()),
            self_id=self.bot_name,
        )

    @staticmethod
    def _split_chain(
        chain: MessageChain,
    ) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
        images = [comp.model_dump() for comp in chain.chain if isinstance(comp, Image)]
        files = [comp.model_dump() for comp in chain.chain if getattr(comp, "type", "") == "file"]
        cards = [
            comp.model_dump()
            for comp in chain.chain
            if getattr(comp, "type", "") == "template_card"
        ]
        return chain.get_plain_text(), images, files, cards

    async def send(self, event: AstrMessageEvent, chain: MessageChain) -> None:
        text, images, files, cards = self._split_chain(chain)
        record = {
            "umo": event.unified_msg_origin,
            "text": text,
            "images": images,
            "files": files,
            "cards": cards,
            "streaming": False,
            "ts": time.time(),
        }
        self.sent_messages.append(record)
        if self.context.hub is not None:
            self.context.hub.publish("mock.sent", record)

    async def send_streaming(
        self, event: AstrMessageEvent, generator: AsyncGenerator[MessageChain, None]
    ) -> None:
        parts: list[str] = []
        images: list[dict[str, Any]] = []
        files: list[dict[str, Any]] = []
        cards: list[dict[str, Any]] = []
        async for chain in generator:
            text, chain_images, chain_files, chain_cards = self._split_chain(chain)
            if chain_images:
                images.extend(chain_images)
            if chain_files:
                files.extend(chain_files)
            if chain_cards:
                cards.extend(chain_cards)
            if text and chain.type == "progress":
                frame = {
                    "umo": event.unified_msg_origin,
                    "text": text,
                    "finish": False,
                    "progress": True,
                    "ts": time.time(),
                }
                self.stream_frames.append(frame)
                continue
            if text:
                parts.append(text)
                frame = {
                    "umo": event.unified_msg_origin,
                    "text": text,
                    "finish": False,
                    "ts": time.time(),
                }
                self.stream_frames.append(frame)
                if self.context.hub is not None:
                    self.context.hub.publish("mock.stream_frame", frame)
        record = {
            "umo": event.unified_msg_origin,
            "text": "".join(parts),
            "images": images,
            "files": files,
            "cards": cards,
            "streaming": True,
            "ts": time.time(),
        }
        self.sent_messages.append(record)
        self.stream_frames.append(
            {
                "umo": event.unified_msg_origin,
                "text": record["text"],
                "finish": True,
                "ts": time.time(),
            }
        )
        if self.context.hub is not None:
            self.context.hub.publish("mock.sent", record)

    async def send_by_session(self, session: Any, chain: MessageChain) -> None:
        text, images, files, cards = self._split_chain(chain)
        self.sent_messages.append(
            {
                "session": session,
                "text": text,
                "images": images,
                "files": files,
                "cards": cards,
                "streaming": False,
                "ts": time.time(),
            }
        )

    async def simulate_message(
        self,
        text: str,
        user_id: str = "local",
        session_id: str | None = None,
        group_id: str | None = None,
    ) -> AstrMessageEvent:
        raw = {"text": text, "user_id": user_id}
        if session_id:
            raw["session_id"] = session_id
        if group_id:
            raw["group_id"] = group_id
        return await self.emit_message(raw)
