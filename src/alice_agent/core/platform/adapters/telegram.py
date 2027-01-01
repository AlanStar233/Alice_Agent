"""Telegram Bot API adapter using long polling."""

from __future__ import annotations

import asyncio
import base64
import logging
import mimetypes
import time
import uuid
from pathlib import Path
from typing import Any

import aiohttp

from alice_agent.core.events.models import (
    AstrMessageEvent,
    File,
    Image,
    IncomingMessage,
    MessageChain,
    Plain,
)
from alice_agent.core.platform.base import AdapterContext, PlatformAdapter
from alice_agent.core.platform.registry import registry

logger = logging.getLogger(__name__)


@registry.register
class TelegramBotAdapter(PlatformAdapter):
    adapter_type = "telegram"
    supports_streaming = False

    def __init__(self, bot_config: dict[str, Any], context: AdapterContext) -> None:
        super().__init__(bot_config, context)
        self.bot_token = str(self.config.get("bot_token") or self.config.get("token") or "").strip()
        self.api_base = str(self.config.get("api_base") or "https://api.telegram.org").rstrip("/")
        self.poll_timeout = max(1, min(int(self.config.get("poll_timeout") or 25), 60))
        self.whitelist = {
            str(item).strip() for item in (self.config.get("whitelist") or []) if str(item).strip()
        }
        self._offset = 0
        self._poll_task: asyncio.Task[Any] | None = None
        self._session: aiohttp.ClientSession | None = None
        self._stopping = False

    def meta(self):
        meta = super().meta()
        meta.description = "Telegram Bot"
        meta.supported_components = ["plain", "image", "file"]
        return meta

    @property
    def _api_root(self) -> str:
        return f"{self.api_base}/bot{self.bot_token}"

    def _file_root(self) -> str:
        return f"{self.api_base}/file/bot{self.bot_token}"

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            timeout = aiohttp.ClientTimeout(total=self.poll_timeout + 15)
            self._session = aiohttp.ClientSession(timeout=timeout)
        return self._session

    async def _api(self, method: str, payload: dict[str, Any] | None = None) -> Any:
        if not self.bot_token:
            raise RuntimeError("Telegram Bot Token 未配置")
        session = await self._get_session()
        async with session.post(f"{self._api_root}/{method}", json=payload or {}) as resp:
            data = await resp.json(content_type=None)
            if resp.status >= 400 or not data.get("ok"):
                raise RuntimeError(
                    f"Telegram API {method} 失败：{data.get('description') or resp.status}"
                )
            return data.get("result")

    async def _send_media(
        self,
        chat_id: str,
        method: str,
        field: str,
        *,
        url: str = "",
        base64_data: str = "",
        file_rel: str = "",
        filename: str = "",
        caption: str = "",
    ) -> None:
        payload: dict[str, Any] = {"chat_id": chat_id}
        if caption:
            payload["caption"] = caption[:1024]
        if url:
            payload[field] = url
            await self._api(method, payload)
            return
        data: bytes | None = None
        if base64_data:
            raw = base64_data.split(",", 1)[-1]
            data = base64.b64decode(raw)
        elif file_rel:
            path = Path(self.context.config_manager.data_dir) / file_rel
            if not path.exists():
                path = Path(self.context.config_manager.data_dir) / "incoming" / Path(file_rel).name
            if path.exists():
                data = path.read_bytes()
        if data is None:
            return
        name = filename or Path(file_rel or "file").name or "file"
        mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
        session = await self._get_session()
        form = aiohttp.FormData()
        for key, value in payload.items():
            form.add_field(key, str(value))
        form.add_field(field, data, filename=name, content_type=mime)
        async with session.post(f"{self._api_root}/{method}", data=form) as resp:
            result = await resp.json(content_type=None)
            if resp.status >= 400 or not result.get("ok"):
                raise RuntimeError(
                    f"Telegram API {method} 失败：{result.get('description') or resp.status}"
                )

    async def start(self) -> None:
        if not self.bot_token:
            raise RuntimeError("Telegram Bot Token 未配置")
        self.set_status("connecting", detail="connecting to Telegram")
        me = await self._api("getMe")
        self.bot_name = str(
            self.bot_config.get("name")
            or (me or {}).get("username")
            or (me or {}).get("first_name")
            or self.bot_name
        )
        self.set_status("connected", detail=f"@{me.get('username', '')}" if me else "connected")
        self._stopping = False
        self._poll_task = asyncio.create_task(self._poll_loop())

    async def stop(self) -> None:
        self._stopping = True
        if self._poll_task is not None:
            self._poll_task.cancel()
            try:
                await self._poll_task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self._poll_task = None
        if self._session is not None and not self._session.closed:
            await self._session.close()
        self._session = None
        self.set_status("stopped")

    async def _poll_loop(self) -> None:
        while not self._stopping:
            try:
                updates = await self._api(
                    "getUpdates",
                    {
                        "offset": self._offset,
                        "timeout": self.poll_timeout,
                        "allowed_updates": ["message", "edited_message"],
                    },
                )
                for update in updates or []:
                    update_id = int(update.get("update_id") or 0)
                    if update_id:
                        self._offset = max(self._offset, update_id + 1)
                    message = update.get("message") or update.get("edited_message")
                    if message:
                        await self.emit_message(message)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                self.set_status("error", detail="polling failed", last_error=str(exc))
                logger.warning("Telegram polling failed: %s", exc)
                await asyncio.sleep(3)
                if not self._stopping:
                    self.set_status("connected", detail="reconnecting")
            else:
                continue

    async def _download_file(
        self, file_id: str, fallback_name: str = "file"
    ) -> tuple[str, str, str]:
        info = await self._api("getFile", {"file_id": file_id})
        file_path = str((info or {}).get("file_path") or "")
        if not file_path:
            raise RuntimeError("Telegram getFile 未返回文件路径")
        url = f"{self._file_root()}/{file_path}"
        session = await self._get_session()
        async with session.get(url) as resp:
            resp.raise_for_status()
            data = await resp.read()
        suffix = Path(file_path).suffix or Path(fallback_name).suffix or ".bin"
        target_dir = Path(self.context.config_manager.data_dir) / "incoming"
        target_dir.mkdir(parents=True, exist_ok=True)
        name = f"{uuid.uuid4().hex}{suffix}"
        (target_dir / name).write_bytes(data)
        mime = mimetypes.guess_type(f"file{suffix}")[0] or "application/octet-stream"
        return f"incoming/{name}", mime, Path(file_path).name or fallback_name

    async def convert_message(self, raw: Any) -> IncomingMessage:
        payload = raw if isinstance(raw, dict) else {}
        message = payload.get("message") if "message" in payload else payload
        message = message or {}
        chat = message.get("chat") or {}
        user = message.get("from") or {}
        chat_type = str(chat.get("type") or "private")
        is_group = chat_type in {"group", "supergroup", "channel"}
        sender_id = str(user.get("id") or chat.get("id") or "")
        sender_name = (
            user.get("username")
            or " ".join(
                str(part) for part in [user.get("first_name"), user.get("last_name")] if part
            )
            or sender_id
        )
        chat_id = str(chat.get("id") or sender_id)
        text = str(message.get("text") or message.get("caption") or "")
        components: list[Any] = []
        if text:
            components.append(Plain(text=text))
        try:
            photos = message.get("photo") or []
            if photos:
                best = sorted(photos, key=lambda item: int(item.get("file_size") or 0))[-1]
                rel, mime, _ = await self._download_file(
                    str(best.get("file_id") or ""), "photo.jpg"
                )
                components.append(
                    Image(file=rel, mime_type=mime) if False else Image(file=rel, mime_type=mime)
                )
            document = message.get("document")
            if isinstance(document, dict) and document.get("file_id"):
                rel, _, display = await self._download_file(
                    str(document.get("file_id")), str(document.get("file_name") or "file.bin")
                )
                components.append(
                    File(file=rel, name=display or str(document.get("file_name") or "file"))
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to download Telegram media: %s", exc)
        if not text:
            if any(isinstance(comp, Image) for comp in components):
                text = "[图片]"
            elif any(isinstance(comp, File) for comp in components):
                text = "[文件]"
        if not components:
            components.append(Plain(text=text))
        return IncomingMessage(
            message_id=str(message.get("message_id") or uuid.uuid4()),
            message_str=text,
            sender_id=sender_id,
            sender_name=sender_name,
            session_id=chat_id,
            platform_name=self.adapter_type,
            adapter_id=self.bot_id,
            raw_message=payload,
            group_id=chat_id if is_group else "",
            message_type="group" if is_group else "friend",
            message=components,
            timestamp=int(message.get("date") or time.time()),
            self_id=self.bot_name,
        )

    def _allowed(self, incoming: IncomingMessage) -> bool:
        if not self.whitelist:
            return True
        ids = {incoming.sender_id, incoming.session_id, incoming.group_id}
        return bool(ids & self.whitelist)

    async def emit_message(self, raw: Any) -> AstrMessageEvent:
        incoming = await self.convert_message(raw)
        if not self._allowed(incoming):
            return self.create_event(incoming)
        event = self.create_event(incoming)
        result = self.context.event_sink(event)
        if hasattr(result, "__await__"):
            await result
        return event

    @staticmethod
    def _split_chain(chain: MessageChain) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
        images = [comp.model_dump() for comp in chain.chain if isinstance(comp, Image)]
        files = [comp.model_dump() for comp in chain.chain if getattr(comp, "type", "") == "file"]
        return chain.get_plain_text(), images, files

    async def _send_chain(self, chat_id: str, chain: MessageChain) -> None:
        text, images, files = self._split_chain(chain)
        if text:
            for chunk in self._chunk_text(text):
                await self._api("sendMessage", {"chat_id": chat_id, "text": chunk})
        for image in images:
            await self._send_media(
                chat_id,
                "sendPhoto",
                "photo",
                url=str(image.get("url") or ""),
                base64_data=str(image.get("base64") or ""),
                file_rel=str(image.get("file") or ""),
                filename=Path(str(image.get("file") or "image.png")).name or "image.png",
            )
        for file in files:
            await self._send_media(
                chat_id,
                "sendDocument",
                "document",
                url=str(file.get("url") or ""),
                base64_data=str(file.get("base64") or ""),
                file_rel=str(file.get("file") or ""),
                filename=str(
                    file.get("name") or Path(str(file.get("file") or "file")).name or "file"
                ),
            )

    @staticmethod
    def _chunk_text(text: str, limit: int = 4000) -> list[str]:
        if len(text) <= limit:
            return [text]
        chunks: list[str] = []
        remaining = text
        while remaining:
            if len(remaining) <= limit:
                chunks.append(remaining)
                break
            split_at = remaining.rfind("\n", 0, limit)
            if split_at < limit // 2:
                split_at = limit
            chunks.append(remaining[:split_at])
            remaining = remaining[split_at:].lstrip("\n")
        return chunks

    async def send(self, event: AstrMessageEvent, chain: MessageChain) -> None:
        await self._send_chain(event.message_obj.session_id, chain)

    async def send_by_session(self, session: Any, chain: MessageChain) -> None:
        target = ""
        if isinstance(session, dict):
            target = str(session.get("target_id") or session.get("session_id") or "")
        else:
            target = str(session or "")
        if not target:
            raise RuntimeError("缺少 Telegram 目标会话 ID")
        await self._send_chain(target, chain)
