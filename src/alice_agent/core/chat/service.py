"""Shared streaming chat service for Web Live Chat, Open API and scheduled tasks."""

from __future__ import annotations

import asyncio
import inspect
import logging
import re
import time
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from alice_agent.core.events.models import (
    AstrMessageEvent,
    File,
    Image,
    IncomingMessage,
    Plain,
    PlatformMetadata,
)

logger = logging.getLogger(__name__)


class ChatServiceError(ValueError):
    pass


class ChatService:
    def __init__(self, alice_app: Any) -> None:
        self.app = alice_app
        self._title_tasks: set[asyncio.Task[Any]] = set()

    async def stop(self) -> None:
        tasks = list(self._title_tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._title_tasks.clear()

    async def _generate_title(
        self, message: str, reply: str, *, model_id: str | None = None
    ) -> str:
        fallback = re.sub(r"\s+", " ", message).strip()[:40] or "新对话"
        prompt = (
            "请根据下面这轮对话生成一个简洁的会话标题，使用用户的语言，不超过 20 个字。"
            "只输出标题本身，不要引号、不要解释、不要 markdown。\n\n"
            f"用户：{message[:1200]}\n"
            f"助手：{reply[:1200] if reply.strip() else '（暂无回复）'}"
        )
        candidates = [model_id] if model_id else []
        candidates.append(None)
        seen: set[str] = set()
        manager = self.app.provider_manager
        for candidate in candidates:
            key = str(candidate or "")
            if key in seen:
                continue
            seen.add(key)
            try:
                provider, _model_config = manager.resolve_provider(candidate)
                parts: list[str] = []
                async with asyncio.timeout(15):
                    stream = provider.chat_stream([{"role": "user", "content": prompt}])
                    try:
                        async for chunk in stream:
                            if chunk.type == "text" and chunk.text:
                                parts.append(chunk.text)
                            elif chunk.type == "done":
                                break
                    finally:
                        aclose = getattr(stream, "aclose", None)
                        if aclose is not None:
                            await aclose()
                raw = "".join(parts).strip()
                if not raw:
                    continue
                line = next((item.strip() for item in raw.splitlines() if item.strip()), "")
                line = re.sub(r"^(标题|title)\s*[:：]\s*", "", line, flags=re.IGNORECASE)
                line = line.strip(" \t\r\n#*`\"'“”‘’《》[]()（）")
                line = re.sub(r"\s+", " ", line).strip()
                if line:
                    return line[:40]
            except Exception as exc:  # noqa: BLE001
                logger.debug("Auto title generation failed for %s: %s", candidate, exc)
        return fallback

    async def _generate_title_and_notify(
        self,
        session_id: str,
        message: str,
        reply: str,
        *,
        model_id: str | None = None,
        on_title: Any = None,
    ) -> None:
        try:
            title = await self._generate_title(message, reply, model_id=model_id)
            if not title:
                return
            await self.app.store.update_session_title(session_id, title)
            if self.app.hub is not None:
                try:
                    self.app.hub.publish(
                        "session_title", {"session_id": session_id, "title": title}
                    )
                except Exception:
                    pass
            if on_title is not None:
                outcome = on_title(session_id, title)
                if inspect.isawaitable(outcome):
                    await outcome
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.debug("Auto title update skipped for %s: %s", session_id, exc)

    def _schedule_title_generation(
        self,
        session_id: str,
        message: str,
        reply: str,
        *,
        model_id: str | None = None,
        on_title: Any = None,
    ) -> None:
        task = asyncio.create_task(
            self._generate_title_and_notify(
                session_id,
                message,
                reply,
                model_id=model_id,
                on_title=on_title,
            ),
            name=f"chat_title_{session_id}",
        )
        self._title_tasks.add(task)
        task.add_done_callback(self._title_tasks.discard)

    async def _resolve_session(
        self,
        message: str,
        *,
        session_id: str | None,
        project_id: str | None,
        umo: str | None,
    ) -> tuple[dict[str, Any], dict[str, Any] | None, bool]:
        store = self.app.store
        project = None
        created = False
        if session_id:
            session = await store.get_session(session_id)
            if session is None:
                raise ChatServiceError(f"会话不存在: {session_id}")
            project_id = project_id or str(session.get("project_id") or "")
        elif umo:
            parts = umo.split(":", 3)
            platform = parts[0] if len(parts) >= 4 else "webchat"
            adapter_id = parts[1] if len(parts) >= 4 else "webchat"
            session = await store.get_or_create_session(
                umo,
                platform=platform,
                adapter_id=adapter_id,
                title=self.app.config_manager.get_umo_alias(umo) or umo,
            )
        else:
            token = uuid.uuid4().hex
            umo = f"webchat:webchat:friend:{token}"
            title = message.strip().replace("\n", " ")[:40] or "新对话"
            session = await store.get_or_create_session(
                umo,
                platform="webchat",
                adapter_id="webchat",
                title=title,
            )
            created = True
        project_id = project_id or str(session.get("project_id") or "")
        if project_id:
            project = await store.get_project(project_id)
            if project is not None and str(session.get("project_id") or "") != project_id:
                await store.set_session_project(str(session["id"]), project_id)
                session = await store.get_session(str(session["id"])) or session
        return session, project, created

    @staticmethod
    def _project_workspace(project: dict[str, Any] | None, root: Path) -> str:
        if not project:
            return ""
        raw = str(project.get("workspace_dir") or "").strip()
        if not raw:
            return ""
        path = Path(raw).expanduser()
        if not path.is_absolute():
            path = root / path
        resolved = path.resolve()
        if not resolved.is_dir():
            raise ChatServiceError(f"项目工作目录不存在: {resolved}")
        return str(resolved)

    async def stream_turn(
        self,
        message: str,
        *,
        session_id: str | None = None,
        project_id: str | None = None,
        umo: str | None = None,
        sender_id: str = "web",
        sender_name: str = "Web 用户",
        platform: str = "webchat",
        adapter_id: str = "webchat",
        workspace: str | None = None,
        model_id: str | None = None,
        project_prompt: str | None = None,
        agent_id: str | None = None,
        is_admin: bool | None = None,
        on_title: Any = None,
        attachments: list[dict[str, Any]] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        message = str(message or "").strip()
        attachments = [item for item in (attachments or []) if isinstance(item, dict)]
        if not message and not attachments:
            raise ChatServiceError("消息不能为空")
        title_source = message or "附件对话"
        session, project, _created = await self._resolve_session(
            title_source, session_id=session_id, project_id=project_id, umo=umo
        )
        session_id = str(session["id"])
        actual_umo = str(session.get("umo") or "")
        existing_title = str(session.get("title") or "").strip()
        needs_title = (
            _created or not existing_title or existing_title in {actual_umo, session_id, "新对话"}
        )
        if umo and actual_umo and actual_umo != umo:
            logger.debug("Using resolved session UMO %s for requested %s", actual_umo, umo)
        parts = actual_umo.split(":", 3)
        platform_name = parts[0] if len(parts) >= 4 else platform
        adapter_id_value = parts[1] if len(parts) >= 4 else adapter_id
        session_key = parts[3] if len(parts) >= 4 and parts[3] else session_id
        agent_profile: dict[str, Any] | None = None
        clean_agent_id = str(agent_id or "").strip()
        if clean_agent_id == "default":
            clean_agent_id = ""
        if clean_agent_id:
            profiles = self.app.config_manager.get("agents.profiles", []) or []
            agent_profile = next(
                (p for p in profiles if str(p.get("id") or "") == clean_agent_id), None
            )
            if agent_profile is None:
                raise ChatServiceError(f"Agent 不存在: {clean_agent_id}")
            if not bool(agent_profile.get("enabled", True)):
                raise ChatServiceError(f"Agent 已禁用: {clean_agent_id}")
        extra_workspace = workspace or self._project_workspace(
            project, Path(self.app.config_manager.root)
        )
        extra_model = (
            model_id
            or (str(project.get("model_id") or "") if project else "")
            or (str(agent_profile.get("model_id") or "") if agent_profile else "")
        )
        extra_prompt = (
            project_prompt
            if project_prompt is not None
            else (str(project.get("system_prompt") or "") if project else "")
        )
        components: list[Any] = []
        if message:
            components.append(Plain(text=message))
        image_count = 0
        for item in attachments:
            file_path = str(item.get("file") or "").strip()
            if not file_path:
                continue
            kind = str(item.get("kind") or "file").lower()
            if kind == "image":
                components.append(
                    Image(file=file_path, mime_type=str(item.get("mime_type") or "image/png"))
                )
                image_count += 1
            else:
                components.append(
                    File(file=file_path, name=str(item.get("name") or Path(file_path).name))
                )
        if not components:
            components = [Plain(text=message)]
        placeholder = message or ("[图片]" if image_count else "[文件]")
        incoming = IncomingMessage(
            message_id=uuid.uuid4().hex,
            message_str=placeholder,
            sender_id=sender_id,
            sender_name=sender_name,
            session_id=session_key,
            platform_name=platform_name,
            adapter_id=adapter_id_value,
            raw_message={"webchat": True, "project_id": project_id or ""},
            message_type="friend",
            message=components,
            timestamp=int(time.time()),
        )
        meta = PlatformMetadata(
            name=platform_name,
            description=platform_name,
            id=adapter_id_value,
            support_streaming_message=True,
            support_proactive_message=True,
        )
        event = AstrMessageEvent(
            placeholder,
            incoming,
            meta,
            session_key,
            adapter=None,
            is_wake=True,
        )
        if extra_workspace:
            event.set_extra("workspace", extra_workspace)
        if extra_model:
            event.set_extra("model_id", extra_model)
        if extra_prompt:
            event.set_extra("project_prompt", extra_prompt)
        if project:
            event.set_extra("project_id", str(project.get("id") or ""))
        if is_admin is not None:
            event.set_extra("is_admin", bool(is_admin))
        if agent_profile:
            event.set_extra("agent_id", clean_agent_id)
            event.set_extra("agent_name", str(agent_profile.get("name") or clean_agent_id))
            event.set_extra("agent_system_prompt", str(agent_profile.get("system_prompt") or ""))
        yield {
            "type": "start",
            "session_id": session_id,
            "trace_id": event.trace_id,
            "umo": actual_umo,
            "created": _created,
        }
        attachments = {"images": [], "files": [], "cards": []}
        final_payload: dict[str, Any] = {}
        try:
            async for item in self.app.agent_runtime.run_turn(event):
                if item.type == "text_delta" and item.text:
                    yield {"type": "delta", "text": item.text}
                elif item.type == "reasoning_delta" and item.text:
                    yield {"type": "reasoning", "text": item.text}
                elif item.type in ("reasoning_status", "progress") and item.text:
                    yield {"type": "progress", "text": item.text}
                elif item.type in ("tool_started", "tool_finished"):
                    yield {
                        "type": "tool",
                        "status": "started" if item.type == "tool_started" else "finished",
                        "data": item.data,
                    }
                elif item.type == "attachment":
                    for key in ("images", "files", "cards"):
                        for comp in item.data.get(key) or []:
                            attachments[key].append(
                                comp.model_dump() if hasattr(comp, "model_dump") else comp
                            )
                    yield {"type": "attachment", "data": attachments}
                elif item.type == "error" and item.text:
                    yield {"type": "error", "message": item.text}
                elif item.type == "turn_finished":
                    final_payload = dict(item.data)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Chat turn failed")
            yield {"type": "error", "message": str(exc)}
        finally:
            final_payload.setdefault("text", "")
        final_text = str(final_payload.get("text") or "")
        if needs_title:
            self._schedule_title_generation(
                session_id,
                title_source,
                final_text,
                model_id=extra_model or None,
                on_title=on_title,
            )
        yield {
            "type": "done",
            "session_id": session_id,
            "trace_id": event.trace_id,
            "umo": actual_umo,
            "text": final_text,
            "usage": final_payload.get("usage") or {},
            "ttft_ms": final_payload.get("ttft_ms") or 0,
            "duration_ms": final_payload.get("duration_ms") or 0,
            "attachments": attachments,
            "error": str(final_payload.get("error") or ""),
        }
