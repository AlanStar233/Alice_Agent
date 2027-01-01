"""WeCom AI Bot adapter: official SDK long connection + webhook callback modes."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import mimetypes
import time
import uuid
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import aiohttp

from alice_agent.core.events.models import (
    AstrMessageEvent,
    File,
    Forward,
    Image,
    IncomingMessage,
    MessageChain,
    Plain,
    Quote,
    TemplateCard,
)
from alice_agent.core.platform.base import AdapterContext, AdapterStatus, PlatformAdapter
from alice_agent.core.platform.registry import registry
from alice_agent.core.utils.message_parser import parse_reference_components

from .crypto import WecomCrypto, WecomCryptoError
from .event import WecomAIBotMessageEvent
from .long_connection import WecomLongConnection
from .sender import StreamSender

logger = logging.getLogger(__name__)


@dataclass
class WebhookStreamState:
    latest_text: str
    finished: bool = False
    created_at: float = 0.0
    updated_at: float = 0.0
    msg_items: list[dict[str, Any]] = field(default_factory=list)


@registry.register
class WecomAIBotAdapter(PlatformAdapter):
    adapter_type = "wecom_ai_bot"
    supports_streaming = True

    def __init__(self, bot_config: dict[str, Any], context: AdapterContext) -> None:
        super().__init__(bot_config, context)
        self.connection_mode = str(self.config.get("connection_mode") or "long_connection")
        self.bot_name = str(
            self.config.get("wecom_ai_bot_name") or bot_config.get("name") or self.bot_id
        )
        self.initial_respond_text = str(
            self.config.get("initial_respond_text")
            or context.config_manager.get("streaming.initial_respond_text", "")
            or ""
        )
        self.welcome_text = str(self.config.get("friend_message_welcome_text") or "")
        self.merge_interval_ms = int(self.config.get("merge_interval_ms") or 300)
        self.webhook_uuid = str(self.config.get("webhook_uuid") or "")
        self.unified_webhook_mode = bool(self.config.get("unified_webhook_mode", True))
        self.crypto: WecomCrypto | None = None
        if self.connection_mode == "webhook":
            token = str(self.config.get("token") or "")
            aes_key = str(self.config.get("encoding_aes_key") or "")
            if token and aes_key:
                try:
                    self.crypto = WecomCrypto(token, aes_key)
                except WecomCryptoError as exc:
                    logger.error("Invalid WeCom webhook crypto config for %s: %s", self.bot_id, exc)
        self._long_conn: WecomLongConnection | None = None
        self._sinks: dict[str, StreamSender] = {}
        self._long_stream_images: dict[str, list[dict[str, Any]]] = {}
        self._long_stream_files: dict[str, list[dict[str, Any]]] = {}
        self._long_stream_cards: dict[str, list[dict[str, Any]]] = {}
        self._template_card_urls: dict[str, str] = {}
        self._webhook_states: dict[str, WebhookStreamState] = {}

    # ---- lifecycle -----------------------------------------------------
    async def start(self) -> None:
        if self.connection_mode == "webhook":
            if self.crypto is None:
                self.set_status(
                    "error", last_error="Webhook 模式需要配置 token 与 encoding_aes_key"
                )
                raise ValueError("Webhook mode requires token and encoding_aes_key")
            if not self.webhook_uuid:
                self.webhook_uuid = self.bot_id
            self.set_status("connected", detail="webhook ready")
            return
        self._long_conn = WecomLongConnection(
            bot_id=str(self.config.get("bot_id") or ""),
            secret=str(self.config.get("secret") or ""),
            ws_url=str(self.config.get("ws_url") or "wss://openws.work.weixin.qq.com"),
            heartbeat_interval=int(self.config.get("heartbeat_interval") or 30000),
            on_message=self._on_long_message,
            on_event=self._on_long_event,
            status_cb=self._on_long_status,
        )
        self.set_status("connecting", detail="connecting to WeCom")
        try:
            await self._long_conn.start()
        except Exception as exc:  # noqa: BLE001
            self.set_status("error", last_error=str(exc))
            raise

    def _on_long_status(self, status: AdapterStatus) -> None:
        self._status = status
        self._publish_status()

    def _publish_status(self) -> None:
        if self.context.hub is not None:
            self.context.hub.publish(
                "bot_status",
                {"bot_id": self.bot_id, "status": self.status().to_dict()},
            )

    def status(self) -> AdapterStatus:
        if self._long_conn is not None:
            return self._long_conn.status
        return self._status

    async def stop(self) -> None:
        if self._long_conn is not None:
            await self._long_conn.stop()
            self._long_conn = None
        self._sinks.clear()
        self._long_stream_files.clear()
        self._long_stream_cards.clear()
        self._webhook_states.clear()
        self.set_status("stopped")
        self._publish_status()

    # ---- message parsing ----------------------------------------------
    @staticmethod
    def _extract_parts(
        data: dict[str, Any], msgtype: str
    ) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
        image_refs: list[dict[str, Any]] = []
        file_refs: list[dict[str, Any]] = []
        if msgtype == "text":
            content = str((data.get("text") or {}).get("content") or "")
        elif msgtype == "image":
            image_refs.append(data.get("image") or {})
            content = ""
        elif msgtype == "file":
            file_refs.append(data.get("file") or {})
            content = ""
        elif msgtype == "voice":
            content = str((data.get("voice") or {}).get("content") or "").strip()
        elif msgtype == "mixed":
            mixed = data.get("mixed") or {}
            items = mixed.get("msg_item") or data.get("msg_item") or []
            text_parts: list[str] = []
            for item in items:
                item_type = str(item.get("msgtype") or "")
                if item_type == "text":
                    text_parts.append(str((item.get("text") or {}).get("content") or ""))
                elif item_type == "image":
                    image_refs.append(item.get("image") or {})
                elif item_type == "file":
                    file_refs.append(item.get("file") or {})
            content = " ".join(p for p in text_parts if p)
        else:
            content = ""
        return content, image_refs, file_refs

    @staticmethod
    def _extract_text(data: dict[str, Any], msgtype: str) -> str:
        content, images, files = WecomAIBotAdapter._extract_parts(data, msgtype)
        if content:
            return content
        if images:
            return "[图片]"
        if files:
            return "[文件]"
        if msgtype == "voice":
            return "[语音]"
        return f"[{msgtype}]"

    @staticmethod
    def _guess_media_extension(data: bytes, filename: str, kind: str) -> tuple[str, str]:
        suffix = Path(filename).suffix.lower() if filename else ""
        if suffix and len(suffix) <= 10 and suffix[1:].isalnum():
            mime = mimetypes.guess_type(f"file{suffix}")[0] or (
                "image/jpeg" if kind == "image" else "application/octet-stream"
            )
            return suffix, mime
        if data.startswith(b"\xff\xd8\xff"):
            return ".jpg", "image/jpeg"
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            return ".png", "image/png"
        if data.startswith(b"GIF8"):
            return ".gif", "image/gif"
        if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
            return ".webp", "image/webp"
        if data.startswith(b"%PDF"):
            return ".pdf", "application/pdf"
        if data.startswith(b"ID3") or data[:2] in {b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"}:
            return ".mp3", "audio/mpeg"
        if data.startswith(b"#!AMR"):
            return ".amr", "audio/amr"
        if data.startswith(b"RIFF") and data[8:12] == b"WAVE":
            return ".wav", "audio/wav"
        if data.startswith(b"OggS"):
            return ".ogg", "audio/ogg"
        if data[4:8] == b"ftyp":
            return ".m4a", "audio/mp4"
        if kind in {"voice", "audio"}:
            return ".amr", "audio/amr"
        return (".jpg", "image/jpeg") if kind == "image" else (".bin", "application/octet-stream")

    async def _download_wecom_media(
        self, url: str, aes_key: str | None
    ) -> tuple[bytes, str] | None:
        if not url:
            return None
        try:
            if self._long_conn is not None:
                data, filename = await self._long_conn.download_file(url, aes_key)
                return bytes(data), str(filename or "")
            timeout = aiohttp.ClientTimeout(total=25)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(url) as response:
                    if response.status != 200:
                        logger.warning("Failed to download WeCom media: HTTP %s", response.status)
                        return None
                    data = await response.read()
                    filename = Path(url.split("?", 1)[0]).name
            if aes_key:
                from aibot.crypto_utils import decrypt_file

                data = decrypt_file(data, aes_key)
            return data, filename
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to download WeCom media: %s", exc)
            return None

    async def _save_incoming_media(
        self, data: bytes, filename: str, kind: str
    ) -> tuple[str, str, str]:
        ext, mime = self._guess_media_extension(data, filename, kind)
        root = Path(self.context.config_manager.root).resolve()
        target_dir = Path(self.context.config_manager.data_dir) / "incoming"
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"{uuid.uuid4().hex}{ext}"
        target.write_bytes(data)
        relative = target.resolve().relative_to(root).as_posix()
        return relative, mime, filename or f"{kind}{ext}"

    async def _collect_incoming_components(
        self, data: dict[str, Any], msgtype: str
    ) -> tuple[str, list[Any]]:
        content, image_refs, file_refs = self._extract_parts(data, msgtype)
        reference_components = parse_reference_components(data)
        components: list[Any] = []
        voice_component: Any | None = None
        if msgtype == "voice":
            voice_ref = data.get("voice") or {}
            provided = str(voice_ref.get("content") or "").strip()
            content = provided
            if bool(self.config.get("auto_transcribe_voice", True)):
                url = str(
                    voice_ref.get("url")
                    or voice_ref.get("file_url")
                    or voice_ref.get("download_url")
                    or ""
                ).strip()
                if url:
                    downloaded = await self._download_wecom_media(
                        url, voice_ref.get("aeskey") or voice_ref.get("aes_key")
                    )
                    if downloaded is not None:
                        raw, filename = downloaded
                        fallback_name = str(
                            voice_ref.get("file_name") or voice_ref.get("filename") or ""
                        )
                        try:
                            relative, _, display_name = await self._save_incoming_media(
                                raw, filename or fallback_name, "voice"
                            )
                            voice_component = File(file=relative, name=display_name or "语音文件")
                            provider_manager = getattr(self.context, "provider_manager", None)
                            if provider_manager is not None:
                                try:
                                    transcribed = await provider_manager.transcribe_audio(
                                        raw, display_name or filename or "voice.amr"
                                    )
                                    if str(transcribed or "").strip():
                                        content = str(transcribed).strip()
                                except Exception as exc:  # noqa: BLE001
                                    logger.warning(
                                        "Failed to transcribe WeCom voice for %s: %s",
                                        self.bot_id,
                                        exc,
                                    )
                        except OSError as exc:
                            logger.warning("Failed to save incoming WeCom voice: %s", exc)
            if not content:
                content = "[语音]"
        if content:
            components.append(Plain(text=content))

        async def prepare_image(ref: dict[str, Any]) -> Any | None:
            downloaded = await self._download_wecom_media(
                str(ref.get("url") or ""), ref.get("aeskey") or ref.get("aes_key")
            )
            if downloaded is None:
                return None
            raw, filename = downloaded
            fallback_name = str(
                ref.get("file_name") or ref.get("name") or ref.get("filename") or ""
            )
            try:
                relative, mime, _ = await self._save_incoming_media(
                    raw, filename or fallback_name, "image"
                )
            except OSError as exc:
                logger.warning("Failed to save incoming WeCom image: %s", exc)
                return None
            return Image(file=relative, mime_type=mime)

        async def prepare_file(ref: dict[str, Any]) -> Any | None:
            downloaded = await self._download_wecom_media(
                str(ref.get("url") or ""), ref.get("aeskey") or ref.get("aes_key")
            )
            if downloaded is None:
                return None
            raw, filename = downloaded
            fallback_name = str(
                ref.get("file_name") or ref.get("name") or ref.get("filename") or ""
            )
            try:
                relative, _, display_name = await self._save_incoming_media(
                    raw, filename or fallback_name, "file"
                )
            except OSError as exc:
                logger.warning("Failed to save incoming WeCom file: %s", exc)
                return None
            return File(file=relative, name=display_name)

        image_results, file_results = await asyncio.gather(
            asyncio.gather(*(prepare_image(ref) for ref in image_refs[:10])),
            asyncio.gather(*(prepare_file(ref) for ref in file_refs[:10])),
        )
        image_components = [c for c in image_results if c is not None]
        file_components = [c for c in file_results if c is not None]
        components.extend(image_components)
        components.extend(file_components)
        if voice_component is not None:
            components.append(voice_component)
        components.extend(reference_components)

        if not components:
            placeholder = "[图片]" if image_refs else "[文件]" if file_refs else f"[{msgtype}]"
            components.append(Plain(text=placeholder))
            content = placeholder
        elif not content:
            if image_components:
                content = "[图片]"
            elif file_components:
                content = "[文件]"
            elif reference_components:
                if any(isinstance(item, Forward) for item in reference_components):
                    content = "[合并转发]"
                elif any(isinstance(item, Quote) for item in reference_components):
                    content = "[引用消息]"
        return content, components

    async def convert_message(self, raw: Any) -> IncomingMessage:
        payload = raw if isinstance(raw, dict) else {}
        data = payload.get("message_data") or {}
        msgtype = str(data.get("msgtype") or "text")
        sender_info = data.get("from") or {}
        user_id = str(sender_info.get("userid") or "unknown")
        chattype = str(data.get("chattype") or "single")
        is_group = chattype == "group"
        target_id = str(data.get("chatid") or user_id) if is_group else user_id
        content, components = await self._collect_incoming_components(data, msgtype)
        incoming = IncomingMessage(
            message_id=str(data.get("msgid") or uuid.uuid4()),
            message_str=content,
            sender_id=user_id,
            sender_name=user_id,
            session_id=target_id,
            platform_name=self.adapter_type,
            adapter_id=self.bot_id,
            raw_message=payload,
            group_id=str(data.get("chatid") or "") if is_group else "",
            message_type="group" if is_group else "friend",
            message=components,
            timestamp=int(data.get("create_time") or time.time()),
            self_id=self.bot_name,
        )
        return incoming

    def create_event(self, message: IncomingMessage) -> AstrMessageEvent:
        payload = message.raw_message if isinstance(message.raw_message, dict) else {}
        return WecomAIBotMessageEvent(
            message_str=message.message_str,
            message_obj=message,
            platform_meta=self.meta(),
            session_id=message.session_id,
            adapter=self,
            stream_id=str(
                payload.get("stream_id") or f"{message.session_id}_{uuid.uuid4().hex[:10]}"
            ),
            req_id=str(payload.get("req_id") or ""),
            connection_mode=str(payload.get("connection_mode") or self.connection_mode),
            frame=payload.get("frame"),
            callback_params=payload.get("callback_params") or {},
            sink=payload.get("sink"),
        )

    # ---- long connection handlers -------------------------------------
    async def _on_long_message(self, frame: dict[str, Any]) -> None:
        body = frame.get("body") or {}
        headers = frame.get("headers") or {}
        req_id = str(headers.get("req_id") or "")
        sender_info = body.get("from") or {}
        user_id = str(sender_info.get("userid") or "unknown")
        chattype = str(body.get("chattype") or "single")
        target_id = str(body.get("chatid") or user_id) if chattype == "group" else user_id
        stream_id = f"{target_id}_{uuid.uuid4().hex[:10]}"
        long_conn = self._long_conn
        if long_conn is None:
            return

        image_items: list[dict[str, Any]] = []
        self._long_stream_images[stream_id] = image_items
        self._long_stream_files[stream_id] = []
        self._long_stream_cards[stream_id] = []

        async def send_fn(content: str, finish: bool) -> Any:
            return await long_conn.reply_stream(
                frame,
                stream_id,
                content,
                finish,
                msg_item=image_items if image_items else None,
            )

        sender = StreamSender(
            send_fn,
            merge_interval_ms=self.merge_interval_ms,
            finish_retry_attempts=int(
                self.context.config_manager.get("streaming.finish_retry_attempts", 3)
            ),
            initial_text=self.initial_respond_text,
            stream_id=stream_id,
        )
        sender.start()
        self._sinks[stream_id] = sender
        payload = {
            "source": "long_connection",
            "message_data": body,
            "frame": frame,
            "stream_id": stream_id,
            "req_id": req_id,
            "connection_mode": "long_connection",
            "sink": sender,
        }
        try:
            await self.emit_message(payload)
        except Exception:
            logger.exception("Failed to dispatch WeCom long connection message")
            self._sinks.pop(stream_id, None)
            self._long_stream_images.pop(stream_id, None)
            self._long_stream_files.pop(stream_id, None)
            self._long_stream_cards.pop(stream_id, None)

    async def _on_long_event(self, frame: dict[str, Any]) -> None:
        body = frame.get("body") or {}
        event = body.get("event") or {}
        event_type = event.get("eventtype") if isinstance(event, dict) else None
        if event_type == "enter_chat" and self.welcome_text and self._long_conn:
            try:
                await self._long_conn.reply_welcome(frame, self.welcome_text)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to send WeCom welcome message: %s", exc)
        elif event_type == "template_card_event" and self._long_conn:
            await self._handle_template_card_event(frame, body, event)
        else:
            logger.debug("Unhandled WeCom event: %s", event_type)

    async def _handle_template_card_event(
        self, frame: dict[str, Any], body: dict[str, Any], event: dict[str, Any]
    ) -> None:
        interaction = event.get("template_card_event") or event
        event_key = str(interaction.get("event_key") or "")
        task_id = str(interaction.get("task_id") or "")
        userid = str((body.get("from") or {}).get("userid") or "")
        logger.info(
            "WeCom template card button clicked: key=%s task_id=%s user=%s",
            event_key,
            task_id,
            userid,
        )
        card_url = self._template_card_urls.get(task_id, "") or "https://work.weixin.qq.com/"
        updated_card: dict[str, Any] = {
            "card_type": "text_notice",
            "main_title": {"title": "已收到操作", "desc": event_key[:30] or "按钮交互"},
            "sub_title_text": "按钮操作已记录，可继续在会话中发送消息。",
            "card_action": {"type": 1, "url": card_url},
        }
        if task_id:
            updated_card["task_id"] = task_id
        record: dict[str, Any] = {
            "time": time.time(),
            "event_key": event_key,
            "task_id": task_id,
            "userid": userid,
            "updated": False,
        }
        try:
            await self._long_conn.update_template_card(
                frame, updated_card, [userid] if userid else None
            )
            record["updated"] = True
        except Exception as exc:  # noqa: BLE001
            record["error"] = str(exc)
            logger.warning("Failed to update WeCom template card: %s", exc)
        try:
            await asyncio.to_thread(self._append_card_event, record)
        except Exception:
            logger.exception("Failed to persist WeCom card event")
        if self.context.hub is not None:
            self.context.hub.publish("card_event", record)

    def _append_card_event(self, record: dict[str, Any]) -> None:
        path = Path(self.context.config_manager.data_dir) / "card_events.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")

    # ---- sending -------------------------------------------------------
    async def send(self, event: AstrMessageEvent, chain: MessageChain) -> None:
        text, images, files, cards = self._split_chain(chain)
        image_items = await self._prepare_image_items(images)
        file_items = await self._prepare_file_items(files)
        card_items = self._prepare_card_items(cards)
        stream_id = getattr(event, "stream_id", "") or event.session_id
        if getattr(event, "connection_mode", self.connection_mode) == "long_connection":
            sink = getattr(event, "sink", None) or self._sinks.get(stream_id)
            target = str(getattr(event, "session_id", "") or "")
            if sink is not None:
                stream_images = self._long_stream_images.setdefault(stream_id, [])
                stream_files = self._long_stream_files.setdefault(stream_id, [])
                stream_cards = self._long_stream_cards.setdefault(stream_id, [])
                if image_items:
                    self._append_unique_images(stream_images, image_items)
                    sent, errors = await self._send_images_proactive(target, stream_images)
                    if sent == len(stream_images) and sent > 0:
                        stream_images.clear()
                    if sent:
                        logger.info("已通过主动消息发送图片 %d 张（chat_id=%s）", sent, target)
                    if errors and sent < len(image_items):
                        logger.warning("图片主动发送失败，将回退到 stream msg_item: %s", errors)
                if file_items:
                    self._append_unique_files(stream_files, file_items)
                    sent_files, file_errors = await self._send_files_proactive(target, stream_files)
                    if sent_files == len(stream_files) and sent_files > 0:
                        stream_files.clear()
                        logger.info(
                            "已通过主动消息发送文件 %d 个（chat_id=%s）", sent_files, target
                        )
                    elif file_errors:
                        logger.warning("文件主动发送失败: %s", file_errors)
                if card_items:
                    self._append_unique_cards(stream_cards, card_items)
                    sent_cards, card_errors = await self._send_cards_proactive(target, stream_cards)
                    if sent_cards == len(stream_cards) and sent_cards > 0:
                        stream_cards.clear()
                        logger.info(
                            "已通过主动消息发送模板卡片 %d 张（chat_id=%s）",
                            sent_cards,
                            target,
                        )
                    elif card_errors:
                        logger.warning("模板卡片主动发送失败: %s", card_errors)
                sink.update(text)
                await sink.finish()
                self._sinks.pop(stream_id, None)
                self._long_stream_images.pop(stream_id, None)
                self._long_stream_files.pop(stream_id, None)
                self._long_stream_cards.pop(stream_id, None)
                return
            if self._long_conn and getattr(event, "frame", None):
                images_delivered = 0
                if image_items:
                    images_delivered, errors = await self._send_images_proactive(
                        target, image_items
                    )
                    if errors and images_delivered < len(image_items):
                        logger.warning("图片主动发送失败，将回退到 stream msg_item: %s", errors)
                if file_items:
                    sent_files, file_errors = await self._send_files_proactive(target, file_items)
                    if sent_files:
                        logger.info(
                            "已通过主动消息发送文件 %d 个（chat_id=%s）", sent_files, target
                        )
                    if file_errors:
                        logger.warning("文件主动发送失败: %s", file_errors)
                if card_items:
                    sent_cards, card_errors = await self._send_cards_proactive(target, card_items)
                    if sent_cards:
                        logger.info(
                            "已通过主动消息发送模板卡片 %d 张（chat_id=%s）",
                            sent_cards,
                            target,
                        )
                    if card_errors:
                        logger.warning("模板卡片主动发送失败: %s", card_errors)
                remaining_images = image_items[:10] if images_delivered < len(image_items) else None
                await self._long_conn.reply_stream(
                    event.frame,
                    stream_id,
                    text,
                    True,
                    msg_item=remaining_images,
                )
            return
        if file_items:
            logger.warning(
                "Webhook 模式暂不支持主动发送文件消息，已忽略 %d 个文件", len(file_items)
            )
        if card_items:
            logger.warning(
                "Webhook 模式暂不支持主动发送模板卡片，已忽略 %d 张卡片", len(card_items)
            )
        state = self._webhook_states.get(stream_id)
        if state is None:
            state = WebhookStreamState(
                latest_text=text,
                finished=True,
                created_at=time.time(),
                updated_at=time.time(),
            )
            self._webhook_states[stream_id] = state
        else:
            state.latest_text += text
            state.finished = True
            state.updated_at = time.time()
        if image_items:
            self._append_unique_images(state.msg_items, image_items)
            state.updated_at = time.time()

    async def send_streaming(
        self, event: AstrMessageEvent, generator: AsyncGenerator[MessageChain, None]
    ) -> None:
        stream_id = getattr(event, "stream_id", "") or event.session_id
        if getattr(event, "connection_mode", self.connection_mode) == "long_connection":
            sink = getattr(event, "sink", None) or self._sinks.get(stream_id)
            if sink is None:
                logger.warning("Missing stream sink for %s; falling back to collect", stream_id)
                await super().send_streaming(event, generator)
                return
            answer_text = ""
            showing_progress = False
            stream_images = self._long_stream_images.setdefault(stream_id, [])
            stream_files = self._long_stream_files.setdefault(stream_id, [])
            stream_cards = self._long_stream_cards.setdefault(stream_id, [])
            async for chain in generator:
                text, images, files, cards = self._split_chain(chain)
                if images:
                    self._append_unique_images(
                        stream_images, await self._prepare_image_items(images)
                    )
                if files:
                    self._append_unique_files(stream_files, await self._prepare_file_items(files))
                if cards:
                    self._append_unique_cards(stream_cards, self._prepare_card_items(cards))
                if not text:
                    continue
                if chain.type == "progress":
                    prefix = f"{answer_text}\n\n" if answer_text else ""
                    sink.set_text(prefix + text)
                    showing_progress = True
                    continue
                answer_text += text
                if showing_progress:
                    sink.set_text(answer_text)
                    showing_progress = False
                else:
                    sink.update(text)
            proactive_images = 0
            image_errors: list[str] = []
            image_count = len(stream_images)
            proactive_files = 0
            file_errors: list[str] = []
            file_count = len(stream_files)
            proactive_cards = 0
            card_errors: list[str] = []
            card_count = len(stream_cards)
            target = str(getattr(event, "session_id", "") or "")
            if stream_images:
                proactive_images, image_errors = await self._send_images_proactive(
                    target, stream_images
                )
                if proactive_images == image_count and proactive_images > 0:
                    # Avoid duplicate images if WeCom also renders stream msg_item.
                    stream_images.clear()
                    logger.info(
                        "已通过企业微信主动消息发送图片 %d 张（chat_id=%s）",
                        proactive_images,
                        target,
                    )
                elif proactive_images < image_count:
                    logger.warning(
                        "部分图片主动发送失败（成功 %d/%d），回退到 stream msg_item: %s",
                        proactive_images,
                        image_count,
                        image_errors,
                    )
            if stream_files:
                proactive_files, file_errors = await self._send_files_proactive(
                    target, stream_files
                )
                if proactive_files == file_count and proactive_files > 0:
                    stream_files.clear()
                    logger.info(
                        "已通过企业微信主动消息发送文件 %d 个（chat_id=%s）",
                        proactive_files,
                        target,
                    )
                elif file_errors:
                    logger.warning(
                        "部分文件主动发送失败（成功 %d/%d）: %s",
                        proactive_files,
                        file_count,
                        file_errors,
                    )
            if stream_cards:
                proactive_cards, card_errors = await self._send_cards_proactive(
                    target, stream_cards
                )
                if proactive_cards == card_count and proactive_cards > 0:
                    stream_cards.clear()
                    logger.info(
                        "已通过企业微信主动消息发送模板卡片 %d 张（chat_id=%s）",
                        proactive_cards,
                        target,
                    )
                elif card_errors:
                    logger.warning(
                        "部分模板卡片主动发送失败（成功 %d/%d）: %s",
                        proactive_cards,
                        card_count,
                        card_errors,
                    )
            ok = await sink.finish()
            self._sinks.pop(stream_id, None)
            self._long_stream_images.pop(stream_id, None)
            self._long_stream_files.pop(stream_id, None)
            self._long_stream_cards.pop(stream_id, None)
            await self._record_stream_stats(
                event,
                sink,
                ok,
                image_count=image_count,
                proactive_images=proactive_images,
                image_errors=image_errors,
                file_count=file_count,
                proactive_files=proactive_files,
                file_errors=file_errors,
                card_count=card_count,
                proactive_cards=proactive_cards,
                card_errors=card_errors,
            )
            return

        # Webhook mode: state is polled by the WeCom server; update latest snapshot.
        state = self._webhook_states.get(stream_id)
        if state is None:
            state = WebhookStreamState(
                latest_text=self.initial_respond_text,
                finished=False,
                created_at=time.time(),
                updated_at=time.time(),
            )
            self._webhook_states[stream_id] = state
        answer_text = ""
        showing_progress = False
        async for chain in generator:
            text, images, files, cards = self._split_chain(chain)
            if files:
                logger.warning("Webhook 模式暂不支持主动发送文件消息，已忽略 %d 个文件", len(files))
            if cards:
                logger.warning("Webhook 模式暂不支持主动发送模板卡片，已忽略 %d 张卡片", len(cards))
            if images:
                self._append_unique_images(state.msg_items, await self._prepare_image_items(images))
                state.updated_at = time.time()
            if not text:
                continue
            if chain.type == "progress":
                prefix = f"{answer_text}\n\n" if answer_text else ""
                state.latest_text = prefix + text
                state.updated_at = time.time()
                showing_progress = True
                continue
            answer_text += text
            state.latest_text = answer_text
            showing_progress = False
            state.updated_at = time.time()
        state.finished = True
        state.updated_at = time.time()

    @staticmethod
    def _split_chain(
        chain: MessageChain,
    ) -> tuple[str, list[Image], list[File], list[TemplateCard]]:
        if not chain or not chain.chain:
            return "", [], [], []
        parts: list[str] = []
        images: list[Image] = []
        files: list[File] = []
        cards: list[TemplateCard] = []
        for comp in chain.chain:
            if isinstance(comp, Plain):
                parts.append(comp.text)
            elif isinstance(comp, Image):
                images.append(comp)
            elif isinstance(comp, File):
                files.append(comp)
            elif isinstance(comp, TemplateCard):
                cards.append(comp)
            elif getattr(comp, "type", "") == "at":
                parts.append(f"@{getattr(comp, 'name', '')} ")
            elif getattr(comp, "type", "") not in ("plain", "json"):
                logger.warning(
                    "WeCom ignores unsupported component: %s", getattr(comp, "type", comp)
                )
        return "".join(parts), images, files, cards

    @classmethod
    def _chain_text(cls, chain: MessageChain) -> str:
        return cls._split_chain(chain)[0]

    async def _prepare_image_items(self, images: list[Image]) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for comp in images:
            raw_b64 = comp.base64 or ""
            try:
                if raw_b64:
                    if raw_b64.startswith("data:") and "," in raw_b64:
                        raw_b64 = raw_b64.split(",", 1)[1]
                    raw = base64.b64decode(raw_b64)
                elif comp.url:
                    timeout = aiohttp.ClientTimeout(total=15)
                    async with aiohttp.ClientSession(timeout=timeout) as session:
                        async with session.get(comp.url) as response:
                            if response.status != 200:
                                logger.warning(
                                    "Failed to download image for WeCom: HTTP %s %s",
                                    response.status,
                                    comp.url,
                                )
                                continue
                            raw = await response.read()
                    raw_b64 = base64.b64encode(raw).decode()
                elif comp.file:
                    path = Path(comp.file).expanduser()
                    if not path.is_absolute():
                        path = Path(self.context.config_manager.root) / path
                    raw = path.read_bytes()
                    raw_b64 = base64.b64encode(raw).decode()
                else:
                    continue
                md5 = hashlib.md5(raw).hexdigest()
                items.append(
                    {
                        "msgtype": "image",
                        "image": {"base64": raw_b64, "md5": md5},
                    }
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to prepare WeCom image item: %s", exc)
        return items

    @staticmethod
    def _append_unique_images(
        target: list[dict[str, Any]], new_items: list[dict[str, Any]]
    ) -> None:
        seen = {
            str(item.get("image", {}).get("md5") or "") for item in target if isinstance(item, dict)
        }
        for item in new_items:
            md5 = str(item.get("image", {}).get("md5") or "")
            if md5 and md5 in seen:
                continue
            if len(target) >= 10:
                break
            target.append(item)
            if md5:
                seen.add(md5)

    async def _prepare_file_items(self, files: list[File]) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        root = Path(self.context.config_manager.root).resolve()
        for comp in files:
            raw_path = str(comp.file or "").strip()
            if not raw_path:
                continue
            try:
                path = Path(raw_path).expanduser()
                if not path.is_absolute():
                    path = root / path
                if not path.is_file():
                    logger.warning("WeCom file attachment not found: %s", raw_path)
                    continue
                raw = path.read_bytes()
                if len(raw) > 50 * 1024 * 1024:
                    logger.warning("WeCom file attachment too large: %s", raw_path)
                    continue
                name = str(comp.name or path.name)
                items.append(
                    {
                        "name": name,
                        "bytes": raw,
                        "md5": hashlib.md5(raw).hexdigest(),
                        "file": raw_path,
                    }
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to prepare WeCom file attachment: %s", exc)
        return items

    @staticmethod
    def _append_unique_files(target: list[dict[str, Any]], new_items: list[dict[str, Any]]) -> None:
        seen = {
            (str(item.get("name") or ""), str(item.get("md5") or ""))
            for item in target
            if isinstance(item, dict)
        }
        for item in new_items:
            key = (str(item.get("name") or ""), str(item.get("md5") or ""))
            if key in seen:
                continue
            if len(target) >= 10:
                break
            target.append(item)
            seen.add(key)

    @staticmethod
    def _prepare_card_items(cards: list[TemplateCard]) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for comp in cards:
            card = dict(comp.card or {})
            if card.get("card_type"):
                items.append(card)
        return items

    @staticmethod
    def _append_unique_cards(target: list[dict[str, Any]], new_items: list[dict[str, Any]]) -> None:
        seen = {json.dumps(item, ensure_ascii=False, sort_keys=True) for item in target}
        for item in new_items:
            key = json.dumps(item, ensure_ascii=False, sort_keys=True)
            if key in seen:
                continue
            if len(target) >= 10:
                break
            target.append(item)
            seen.add(key)

    async def _send_cards_proactive(
        self, chat_id: str, card_items: list[dict[str, Any]]
    ) -> tuple[int, list[str]]:
        if not self._long_conn or not chat_id:
            return 0, ["long connection or chat_id unavailable"]
        sent = 0
        errors: list[str] = []
        for card in card_items[:10]:
            try:
                await self._long_conn.send_template_card(chat_id, card)
                task_id = str(card.get("task_id") or "")
                card_url = str((card.get("card_action") or {}).get("url") or "")
                if task_id and card_url:
                    self._template_card_urls[task_id] = card_url
                sent += 1
            except Exception as exc:  # noqa: BLE001
                errors.append(str(exc))
                logger.warning("WeCom proactive template card send failed: %s", exc)
        return sent, errors

    async def _send_files_proactive(
        self, chat_id: str, file_items: list[dict[str, Any]]
    ) -> tuple[int, list[str]]:
        if not self._long_conn or not chat_id:
            return 0, ["long connection or chat_id unavailable"]
        sent = 0
        errors: list[str] = []
        for item in file_items[:10]:
            filename = str(item.get("name") or "file.bin")
            suffix = Path(filename).suffix.lower()
            try:
                if suffix in {".mp4", ".mov", ".m4v", ".webm"}:
                    try:
                        await self._long_conn.send_video_proactive(
                            chat_id,
                            item["bytes"],
                            filename=filename,
                            title=Path(filename).stem,
                        )
                    except Exception as video_exc:  # noqa: BLE001
                        logger.warning(
                            "WeCom proactive video send failed, falling back to file: %s",
                            video_exc,
                        )
                        await self._long_conn.send_file_proactive(
                            chat_id, item["bytes"], filename=filename
                        )
                else:
                    await self._long_conn.send_file_proactive(
                        chat_id, item["bytes"], filename=filename
                    )
                sent += 1
            except Exception as exc:  # noqa: BLE001
                errors.append(str(exc))
                logger.warning("WeCom proactive file send failed: %s", exc)
        return sent, errors

    async def _send_images_proactive(
        self, chat_id: str, image_items: list[dict[str, Any]]
    ) -> tuple[int, list[str]]:
        if not self._long_conn or not chat_id:
            return 0, ["long connection or chat_id unavailable"]
        sent = 0
        errors: list[str] = []
        for item in image_items[:10]:
            try:
                b64 = str((item.get("image") or {}).get("base64") or "")
                if not b64:
                    continue
                raw = base64.b64decode(b64)
                ext = ".png" if raw.startswith(b"\x89PNG") else ".jpg"
                await self._long_conn.send_image_proactive(chat_id, raw, filename=f"image{ext}")
                sent += 1
            except Exception as exc:  # noqa: BLE001
                errors.append(str(exc))
                logger.warning("WeCom proactive image send failed: %s", exc)
        return sent, errors

    async def _record_stream_stats(
        self,
        event: AstrMessageEvent,
        sink: StreamSender,
        ok: bool,
        image_count: int = 0,
        proactive_images: int = 0,
        image_errors: list[str] | None = None,
        file_count: int = 0,
        proactive_files: int = 0,
        file_errors: list[str] | None = None,
        card_count: int = 0,
        proactive_cards: int = 0,
        card_errors: list[str] | None = None,
    ) -> None:
        store = self.context.session_store
        data = {
            "bot_id": self.bot_id,
            "stream_id": sink.stream_id,
            "frames": len(sink.sent_frames),
            "final_sent": ok,
            "images": image_count,
            "proactive_images": proactive_images,
            "image_errors": (image_errors or [])[-3:],
            "files": file_count,
            "proactive_files": proactive_files,
            "file_errors": (file_errors or [])[-3:],
            "cards": card_count,
            "proactive_cards": proactive_cards,
            "card_errors": (card_errors or [])[-3:],
            "errors": sink.errors[-3:],
            "avg_ack_ms": round(sum(sink.frame_ack_ms) / len(sink.frame_ack_ms), 2)
            if sink.frame_ack_ms
            else 0,
        }
        if store is not None:
            try:
                await store.record_trace(event.trace_id, "stream_stats", data)
            except Exception:
                pass
        if self.context.hub is not None:
            self.context.hub.publish("stream_stats", data)

    # ---- webhook callback ---------------------------------------------
    def matches_webhook_key(self, key: str) -> bool:
        if self.connection_mode != "webhook":
            return False
        return key in {self.webhook_uuid, self.bot_id}

    def verify_webhook(
        self, msg_signature: str, timestamp: str, nonce: str, echostr: str
    ) -> tuple[str, int]:
        if self.crypto is None:
            return "webhook not configured", 400
        try:
            return self.crypto.verify_url(msg_signature, timestamp, nonce, echostr), 200
        except WecomCryptoError as exc:
            logger.warning("WeCom URL verification failed: %s", exc)
            return "verify fail", 400

    async def handle_webhook_post(
        self,
        body: bytes,
        *,
        msg_signature: str,
        timestamp: str,
        nonce: str,
    ) -> tuple[str, int]:
        if self.crypto is None:
            return "webhook not configured", 400
        try:
            data = self.crypto.decrypt_http_message(body, msg_signature, timestamp, nonce)
        except WecomCryptoError as exc:
            logger.warning("WeCom callback decrypt failed: %s", exc)
            return "invalid message", 400

        msgtype = str(data.get("msgtype") or "")
        if msgtype in ("text", "image", "mixed", "voice", "file"):
            sender_info = data.get("from") or {}
            user_id = str(sender_info.get("userid") or "unknown")
            chattype = str(data.get("chattype") or "single")
            target_id = str(data.get("chatid") or user_id) if chattype == "group" else user_id
            stream_id = f"{target_id}_{uuid.uuid4().hex[:10]}"
            self._webhook_states[stream_id] = WebhookStreamState(
                latest_text=self.initial_respond_text,
                finished=False,
                created_at=time.time(),
                updated_at=time.time(),
            )
            payload = {
                "source": "webhook",
                "message_data": data,
                "stream_id": stream_id,
                "req_id": "",
                "connection_mode": "webhook",
                "callback_params": {"timestamp": timestamp, "nonce": nonce},
            }
            await self.emit_message(payload)
            if self.initial_respond_text:
                plain = _make_stream_json(stream_id, self.initial_respond_text, False)
                return self.crypto.encrypt_http_message(plain, nonce, timestamp), 200
            return "success", 200

        if msgtype == "stream":
            stream_id = str((data.get("stream") or {}).get("id") or "")
            self._cleanup_webhook_states()
            state = self._webhook_states.get(stream_id)
            if state is None:
                plain = _make_stream_json(stream_id, "", True)
                return self.crypto.encrypt_http_message(plain, nonce, timestamp), 200
            plain = _make_stream_json(
                stream_id,
                state.latest_text,
                state.finished,
                state.msg_items if state.finished and state.msg_items else None,
            )
            return self.crypto.encrypt_http_message(plain, nonce, timestamp), 200

        if msgtype == "event":
            event = data.get("event") or {}
            event_type = event.get("eventtype") if isinstance(event, dict) else None
            if event_type == "enter_chat" and self.welcome_text:
                plain = json.dumps(
                    {"msgtype": "text", "text": {"content": self.welcome_text}},
                    ensure_ascii=False,
                )
                return self.crypto.encrypt_http_message(plain, nonce, timestamp), 200
            return "success", 200
        return "success", 200

    def _cleanup_webhook_states(self, ttl_seconds: float = 120.0) -> None:
        cutoff = time.time() - ttl_seconds
        stale = [
            key
            for key, state in self._webhook_states.items()
            if state.finished and state.updated_at < cutoff
        ]
        for key in stale:
            self._webhook_states.pop(key, None)

    async def stop_streaming(self, event: Any) -> None:
        stream_id = str(getattr(event, "stream_id", "") or getattr(event, "session_id", "") or "")
        sink = self._sinks.pop(stream_id, None) or getattr(event, "sink", None)
        self._long_stream_images.pop(stream_id, None)
        self._long_stream_files.pop(stream_id, None)
        self._long_stream_cards.pop(stream_id, None)
        if sink is not None:
            current = str(getattr(sink, "latest_text", "") or "")
            final = f"{current}\n\n> 已停止本次任务" if current else "已停止本次任务"
            try:
                await sink.finish(final)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to stop WeCom stream: %s", exc)
            return
        state = self._webhook_states.get(stream_id)
        if state is not None:
            current = state.latest_text or ""
            state.latest_text = f"{current}\n\n> 已停止本次任务" if current else "已停止本次任务"
            state.finished = True
            state.updated_at = time.time()

    async def send_by_session(self, session: Any, chain: MessageChain) -> None:
        if (
            self.connection_mode == "long_connection"
            and self._long_conn
            and isinstance(session, dict)
        ):
            target = str(session.get("target_id") or session.get("session_id") or "")
            if not target:
                raise RuntimeError("缺少主动推送目标会话 ID")
            text, images, files, cards = self._split_chain(chain)
            errors: list[str] = []
            if text:
                await self._long_conn.send_markdown(target, text)
            if images:
                image_items = await self._prepare_image_items(images)
                sent, image_errors = await self._send_images_proactive(target, image_items)
                if image_errors and sent < len(image_items):
                    errors.extend(image_errors)
            if files:
                file_items = await self._prepare_file_items(files)
                sent, file_errors = await self._send_files_proactive(target, file_items)
                if file_errors and sent < len(file_items):
                    errors.extend(file_errors)
            if cards:
                card_items = self._prepare_card_items(cards)
                sent, card_errors = await self._send_cards_proactive(target, card_items)
                if card_errors and sent < len(card_items):
                    errors.extend(card_errors)
            if errors:
                raise RuntimeError("; ".join(errors[:2]))
            return
        raise RuntimeError("WeCom proactive message is not configured for this session")


def _make_stream_json(
    stream_id: str,
    content: str,
    finish: bool,
    msg_items: list[dict[str, Any]] | None = None,
) -> str:
    stream: dict[str, Any] = {"id": stream_id, "finish": finish, "content": content}
    if finish and msg_items:
        stream["msg_item"] = msg_items
    return json.dumps({"msgtype": "stream", "stream": stream}, ensure_ascii=False)
