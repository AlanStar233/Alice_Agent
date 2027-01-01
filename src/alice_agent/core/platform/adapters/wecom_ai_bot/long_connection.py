"""Official WeCom SDK long-connection wrapper."""

from __future__ import annotations

import base64
import hashlib
import logging
import uuid
from typing import Any

from alice_agent.core.platform.base import AdapterStatus
from alice_agent.core.utils.logging import SDKLoggerBridge

logger = logging.getLogger(__name__)


class WecomLongConnection:
    """Thin wrapper around ``wecom-aibot-python-sdk`` WSClient."""

    def __init__(
        self,
        *,
        bot_id: str,
        secret: str,
        ws_url: str = "wss://openws.work.weixin.qq.com",
        heartbeat_interval: int = 30000,
        on_message: Any = None,
        on_event: Any = None,
        status_cb: Any = None,
    ) -> None:
        self.bot_id = bot_id
        self.secret = secret
        self.ws_url = ws_url
        self.heartbeat_interval = heartbeat_interval
        self.on_message = on_message
        self.on_event = on_event
        self.status_cb = status_cb
        self.client: Any = None
        self.status = AdapterStatus(state="stopped")

    def _set_status(self, state: str, detail: str = "", error: str = "") -> None:
        self.status.state = state
        self.status.detail = detail
        self.status.last_error = error
        if self.status_cb:
            try:
                self.status_cb(self.status)
            except Exception:
                pass

    async def start(self) -> None:
        try:
            import aibot
        except ImportError as exc:  # pragma: no cover - dependency missing
            self._set_status("error", error=f"wecom-aibot-python-sdk not installed: {exc}")
            raise
        if not self.bot_id or not self.secret:
            self._set_status("error", error="missing bot_id or secret")
            raise ValueError("WeCom long_connection requires bot_id and secret")
        options = aibot.WSClientOptions(
            bot_id=self.bot_id,
            secret=self.secret,
            ws_url=self.ws_url,
            heartbeat_interval=self.heartbeat_interval,
            logger=SDKLoggerBridge(),
        )
        self.client = aibot.WSClient(options)
        self.client.on("connected", lambda: self._set_status("connecting", "websocket connected"))
        self.client.on("authenticated", self._on_authenticated)
        self.client.on("disconnected", self._on_disconnected)
        self.client.on("error", self._on_error)
        for message_event in (
            "message.text",
            "message.image",
            "message.mixed",
            "message.voice",
            "message.file",
        ):
            self.client.on(message_event, self._on_message_frame)
        self.client.on("event.enter_chat", self._on_event_frame)
        self.client.on("event.template_card_event", self._on_event_frame)
        self._set_status("connecting", "connecting")
        await self.client.connect()
        if self.status.state != "connected":
            self._set_status("connecting", "authenticating")

    def _on_authenticated(self) -> None:
        self._set_status("connected", "authenticated")

    def _on_disconnected(self, reason: str) -> None:
        self._set_status("error", detail=reason, error=reason)

    def _on_error(self, error: Exception) -> None:
        self._set_status("error", error=str(error))

    async def _on_message_frame(self, frame: Any) -> None:
        # Async so pyee's AsyncIOEventEmitter schedules and awaits it.
        if self.on_message:
            await self.on_message(frame)

    async def _on_event_frame(self, frame: Any) -> None:
        if self.on_event:
            await self.on_event(frame)

    async def stop(self) -> None:
        if self.client is not None:
            try:
                self.client.disconnect()
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to disconnect WeCom SDK client: %s", exc)
        self._set_status("stopped")

    async def reply_stream(
        self,
        frame: dict[str, Any],
        stream_id: str,
        content: str,
        finish: bool,
        msg_item: list[dict[str, Any]] | None = None,
    ) -> Any:
        if self.client is None:
            raise RuntimeError("WeCom long connection is not started")
        return await self.client.reply_stream(
            frame,
            stream_id,
            content,
            finish=finish,
            msg_item=msg_item if finish and msg_item else None,
        )

    async def reply_welcome(self, frame: dict[str, Any], content: str) -> Any:
        if self.client is None:
            raise RuntimeError("WeCom long connection is not started")
        return await self.client.reply_welcome(
            frame, {"msgtype": "text", "text": {"content": content}}
        )

    async def send_markdown(self, chatid: str, content: str) -> Any:
        if self.client is None:
            raise RuntimeError("WeCom long connection is not started")
        return await self.client.send_message(
            chatid, {"msgtype": "markdown", "markdown": {"content": content}}
        )

    async def download_file(self, url: str, aes_key: str | None = None) -> tuple[bytes, str | None]:
        if self.client is None:
            raise RuntimeError("WeCom long connection is not started")
        return await self.client.download_file(url, aes_key or None)

    async def _ws_command(self, cmd: str, body: dict[str, Any]) -> dict[str, Any]:
        if self.client is None:
            raise RuntimeError("WeCom long connection is not started")
        req_id = f"{cmd}_{uuid.uuid4().hex}"
        frame = await self.client._ws_manager.send_reply(req_id, body, cmd)
        if isinstance(frame, dict) and frame.get("errcode") not in (0, None):
            raise RuntimeError(
                f"WeCom command {cmd} failed: errcode={frame.get('errcode')} "
                f"errmsg={frame.get('errmsg')}"
            )
        return frame if isinstance(frame, dict) else {}

    @staticmethod
    def _frame_body(frame: dict[str, Any]) -> dict[str, Any]:
        body = frame.get("body")
        if isinstance(body, dict):
            return body
        return frame

    _MAX_UPLOAD_BYTES = 29_000_000

    async def upload_media(
        self,
        raw: bytes,
        *,
        media_type: str = "image",
        filename: str = "image.jpg",
    ) -> str:
        """Upload media through WeCom WS commands (ported from official Node SDK)."""
        if len(raw) > self._MAX_UPLOAD_BYTES:
            raise RuntimeError(
                "文件过大：企业微信媒体上传限制为 29,000,000 字节（约 27.6 MB），"
                f"当前 {len(raw)} 字节"
            )
        chunk_size = 512 * 1024
        total_chunks = max(1, (len(raw) + chunk_size - 1) // chunk_size)
        if total_chunks > 100:
            raise RuntimeError("文件过大，无法上传到企业微信（最多约 50MB）")
        md5 = hashlib.md5(raw).hexdigest()
        init = await self._ws_command(
            "aibot_upload_media_init",
            {
                "type": media_type,
                "filename": filename,
                "total_size": len(raw),
                "total_chunks": total_chunks,
                "md5": md5,
            },
        )
        upload_id = str(self._frame_body(init).get("upload_id") or "")
        if not upload_id:
            raise RuntimeError(f"上传初始化失败，未返回 upload_id: {init}")
        for idx in range(total_chunks):
            chunk = raw[idx * chunk_size : (idx + 1) * chunk_size]
            await self._ws_command(
                "aibot_upload_media_chunk",
                {
                    "upload_id": upload_id,
                    "chunk_index": idx,
                    "base64_data": base64.b64encode(chunk).decode(),
                },
            )
        finish = await self._ws_command("aibot_upload_media_finish", {"upload_id": upload_id})
        media_id = str(self._frame_body(finish).get("media_id") or "")
        if not media_id:
            raise RuntimeError(f"上传完成但未返回 media_id: {finish}")
        return media_id

    async def send_image_proactive(
        self, chatid: str, raw: bytes, filename: str = "image.jpg"
    ) -> Any:
        media_id = await self.upload_media(raw, media_type="image", filename=filename)
        return await self.client.send_message(
            chatid, {"msgtype": "image", "image": {"media_id": media_id}}
        )

    async def send_file_proactive(self, chatid: str, raw: bytes, filename: str = "file.bin") -> Any:
        media_id = await self.upload_media(raw, media_type="file", filename=filename)
        return await self.client.send_message(
            chatid, {"msgtype": "file", "file": {"media_id": media_id}}
        )

    async def send_video_proactive(
        self,
        chatid: str,
        raw: bytes,
        filename: str = "video.mp4",
        title: str = "",
        description: str = "",
    ) -> Any:
        media_id = await self.upload_media(raw, media_type="video", filename=filename)
        video: dict[str, Any] = {"media_id": media_id}
        if title:
            video["title"] = title[:128]
        if description:
            video["description"] = description[:512]
        return await self.client.send_message(chatid, {"msgtype": "video", "video": video})

    async def send_template_card(self, chatid: str, card: dict[str, Any]) -> Any:
        if self.client is None:
            raise RuntimeError("WeCom long connection is not started")
        return await self.client.send_message(
            chatid, {"msgtype": "template_card", "template_card": card}
        )

    async def update_template_card(
        self,
        frame: dict[str, Any],
        card: dict[str, Any],
        userids: list[str] | None = None,
    ) -> Any:
        if self.client is None:
            raise RuntimeError("WeCom long connection is not started")
        return await self.client.update_template_card(frame, card, userids)
