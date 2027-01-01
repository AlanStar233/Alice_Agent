"""Agent Turn Runtime: streaming chat, tool loop, prompt/context/skills, compaction."""

from __future__ import annotations

import base64
import logging
import mimetypes
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from alice_agent.core.agent.compaction import (
    estimate_messages_tokens,
    extract_tracked_files,
    pick_kept_messages,
    should_compact,
    summarize_messages,
)
from alice_agent.core.agent.context_files import discover_context_files
from alice_agent.core.agent.context_store import load_managed_context_files
from alice_agent.core.agent.memory import (
    format_memory_prompt,
    get_agent_scope_id,
    get_sender_scope_id,
)
from alice_agent.core.agent.prompt import build_messages, build_system_prompt
from alice_agent.core.agent.tools.base import ToolContext, ToolResult
from alice_agent.core.agent.tools.manager import ToolManager
from alice_agent.core.config.manager import deep_merge
from alice_agent.core.knowledge.manager import format_knowledge_prompt
from alice_agent.core.provider.manager import set_current_trace_id
from alice_agent.core.skills.loader import discover_skills, format_skills_prompt
from alice_agent.core.utils.message_parser import format_quote_forward_text
from alice_agent.core.utils.trust import filter_trusted_skills, workspace_trust_status

from ..events.models import AstrMessageEvent

logger = logging.getLogger(__name__)


@dataclass
class TurnEvent:
    type: str
    # text_delta | reasoning_delta | reasoning_status | progress |
    # tool_started | tool_finished | error | turn_finished
    text: str = ""
    data: dict[str, Any] = field(default_factory=dict)


class AgentRuntime:
    def __init__(
        self,
        config_manager: Any,
        provider_manager: Any,
        session_store: Any,
        *,
        tool_manager: ToolManager | None = None,
        hub: Any = None,
        workspace: Path | str | None = None,
    ) -> None:
        self.config_manager = config_manager
        self.provider_manager = provider_manager
        self.session_store = session_store
        self.tool_manager = tool_manager
        self.hub = hub
        self.workspace = Path(workspace or config_manager.root).expanduser().resolve()

    async def _trace(self, trace_id: str, event: str, data: dict[str, Any] | None = None) -> None:
        try:
            await self.session_store.record_trace(trace_id, event, data or {})
            if self.hub is not None:
                self.hub.publish(
                    "trace", {"trace_id": trace_id, "event": event, "data": data or {}}
                )
        except Exception:
            logger.exception("Failed to record trace event %s", event)

    def _resolve_workspace_file(self, raw_path: str, workspace: Path | None = None) -> Path | None:
        if not raw_path:
            return None
        path = Path(raw_path).expanduser()
        if path.is_absolute():
            return path
        candidates = [
            (workspace or self.workspace) / path,
            Path(self.config_manager.root) / path,
            Path(self.config_manager.data_dir) / path,
        ]
        for candidate in candidates:
            if candidate.is_file():
                return candidate
        return candidates[0]

    def _image_data_url(self, image: dict[str, Any], workspace: Path) -> str:
        if not isinstance(image, dict):
            return ""
        raw_base64 = str(image.get("base64") or "").strip()
        if raw_base64:
            if raw_base64.startswith("data:"):
                return raw_base64
            mime = str(image.get("mime_type") or "image/png")
            return f"data:{mime};base64,{raw_base64}"
        url = str(image.get("url") or "").strip()
        if url:
            if url.startswith(("data:", "http://", "https://")):
                return url
            if url.startswith("/api/v1/media/incoming/"):
                filename = url.rsplit("/", 1)[-1].split("?", 1)[0]
                path = Path(self.config_manager.data_dir) / "incoming" / filename
                if path.is_file():
                    url = str(path)
            elif url.startswith("/api/v1/media/public/"):
                rest = url[len("/api/v1/media/public/") :].split("?", 1)[0]
                parts = rest.split("/", 1)
                if len(parts) == 2:
                    path = Path(self.config_manager.data_dir) / "public" / parts[0] / parts[1]
                    if path.is_file():
                        url = str(path)
            else:
                path = self._resolve_workspace_file(url, workspace)
                if path is not None and path.is_file():
                    url = str(path)
            if url.startswith(("data:", "http://", "https://")):
                return url
        file_ref = str(image.get("file") or "").strip()
        if not file_ref:
            return ""
        path = self._resolve_workspace_file(file_ref, workspace)
        if path is None or not path.is_file():
            return ""
        try:
            if path.stat().st_size > 20_000_000:
                return ""
            raw = path.read_bytes()
        except OSError:
            return ""
        mime = str(image.get("mime_type") or "").strip()
        if not mime or "/" not in mime:
            mime = mimetypes.guess_type(path.name)[0] or "image/png"
        return f"data:{mime};base64,{base64.b64encode(raw).decode()}"

    async def _enrich_history_images(
        self, history: list[dict[str, Any]], workspace: Path, limit: int | None = None
    ) -> tuple[list[dict[str, Any]], int]:
        """Re-attach recent user images as multimodal parts for later turns."""
        if limit is None:
            try:
                limit = int(self.config_manager.get("agent.history_image_limit", 4) or 0)
            except (TypeError, ValueError):
                limit = 4
        if limit <= 0:
            return history, 0
        selected: dict[int, list[str]] = {}
        seen: set[str] = set()
        remaining = limit
        for idx in range(len(history) - 1, -1, -1):
            if remaining <= 0:
                break
            item = history[idx]
            if item.get("role") != "user":
                continue
            meta = item.get("meta") if isinstance(item.get("meta"), dict) else {}
            if meta.get("exclude_from_context"):
                continue
            images = meta.get("images") or []
            if not isinstance(images, list):
                continue
            urls: list[str] = []
            for image in images:
                if remaining <= 0 or not isinstance(image, dict):
                    break
                data_url = self._image_data_url(image, workspace)
                if not data_url or data_url in seen:
                    continue
                seen.add(data_url)
                urls.append(data_url)
                remaining -= 1
            if urls:
                selected[idx] = list(reversed(urls))
        if not selected:
            return history, 0
        enriched: list[dict[str, Any]] = []
        total_images = 0
        for idx, item in enumerate(history):
            urls = selected.get(idx)
            if not urls:
                enriched.append(item)
                continue
            content = item.get("content") or ""
            parts: list[dict[str, Any]] = [
                {"type": "text", "text": content or "用户发送了图片，请查看并处理。"}
            ]
            for data_url in urls:
                parts.append({"type": "image_url", "image_url": {"url": data_url}})
                total_images += 1
            copied = dict(item)
            copied["content"] = parts
            enriched.append(copied)
        return enriched, total_images

    async def _build_user_content(
        self, event: AstrMessageEvent, workspace: Path | None = None
    ) -> Any:
        from ..events.models import File, Image

        text_parts: list[str] = []
        reference_text = format_quote_forward_text(getattr(event.message_obj, "message", None))
        base_text = str(event.message_str or "")
        if reference_text:
            base_text = f"{base_text}\n\n{reference_text}".strip()
        if base_text and base_text not in ("[图片]", "[文件]"):
            text_parts.append(base_text)
        file_parts: list[str] = []
        image_parts: list[dict[str, Any]] = []
        text_exts = {
            ".txt",
            ".md",
            ".markdown",
            ".json",
            ".csv",
            ".tsv",
            ".yaml",
            ".yml",
            ".log",
            ".xml",
            ".html",
            ".css",
            ".js",
            ".ts",
            ".py",
            ".sql",
        }
        for comp in event.message_obj.message:
            if isinstance(comp, Image):
                data_url = ""
                if comp.base64:
                    raw_b64 = comp.base64
                    if raw_b64.startswith("data:"):
                        data_url = raw_b64
                    else:
                        data_url = f"data:{comp.mime_type or 'image/png'};base64,{raw_b64}"
                elif comp.url and comp.url.startswith(("http://", "https://", "data:")):
                    data_url = comp.url
                elif comp.file:
                    path = self._resolve_workspace_file(comp.file, workspace)
                    if path and path.is_file():
                        try:
                            raw = path.read_bytes()
                            if len(raw) <= 20_000_000:
                                mime = (
                                    comp.mime_type
                                    or mimetypes.guess_type(path.name)[0]
                                    or "image/jpeg"
                                )
                                data_url = f"data:{mime};base64,{base64.b64encode(raw).decode()}"
                        except OSError:
                            pass
                if data_url:
                    image_parts.append({"type": "image_url", "image_url": {"url": data_url}})
            elif isinstance(comp, File):
                name = comp.name or (Path(comp.file).name if comp.file else "附件")
                path = self._resolve_workspace_file(comp.file, workspace)
                if path and path.is_file():
                    suffix = path.suffix.lower()
                    if suffix in text_exts and path.stat().st_size <= 200_000:
                        try:
                            body = path.read_text(encoding="utf-8", errors="replace")
                            file_parts.append(f"[用户上传文件: {name}]\n{body}")
                            continue
                        except OSError:
                            pass
                    file_parts.append(
                        f"[用户上传文件: {name}] 已保存到 {comp.file}（{path.stat().st_size} 字节）"
                    )
                else:
                    file_parts.append(f"[用户上传文件: {name}] 文件不可读取")
        if not image_parts and not file_parts:
            return event.message_str
        full_text = "\n\n".join([*text_parts, *file_parts]).strip()
        if not image_parts:
            return full_text
        parts: list[dict[str, Any]] = [
            {"type": "text", "text": full_text or "用户发送了图片，请查看并处理。"}
        ]
        parts.extend(image_parts)
        return parts

    def _user_attachment_meta(self, event: AstrMessageEvent) -> dict[str, Any]:
        from ..events.models import File, Image

        meta: dict[str, Any] = {}
        images: list[dict[str, Any]] = []
        files: list[dict[str, Any]] = []
        for comp in event.message_obj.message:
            if isinstance(comp, Image):
                item = comp.model_dump() if hasattr(comp, "model_dump") else dict(comp)
                if comp.file and not item.get("url"):
                    item["url"] = f"/api/v1/media/incoming/{Path(comp.file).name}"
                images.append(item)
            elif isinstance(comp, File):
                item = comp.model_dump() if hasattr(comp, "model_dump") else dict(comp)
                if comp.file:
                    item["url"] = f"/api/v1/media/incoming/{Path(comp.file).name}?download=1"
                files.append(item)
        if images:
            meta["images"] = images
        if files:
            meta["files"] = files
        return meta

    async def run_turn(self, event: AstrMessageEvent) -> AsyncIterator[TurnEvent]:
        started = time.monotonic()
        set_current_trace_id(event.trace_id)
        try:
            bot_id = str(event.get_platform_id() or "")
        except Exception:
            bot_id = ""
        profile_id = str(event.get_extra("config_profile_id") or "").strip()
        if hasattr(self.config_manager, "get_agent_config"):
            try:
                agent_cfg = self.config_manager.get_agent_config(bot_id or None, profile_id or None)
            except TypeError:
                agent_cfg = self.config_manager.get_agent_config(bot_id or None)
        else:
            agent_cfg = self.config_manager.get("agent", {}) or {}
        subagent_overrides = event.get_extra("subagent_config")
        if isinstance(subagent_overrides, dict):
            agent_cfg = deep_merge(agent_cfg, subagent_overrides)
        try:
            history_image_limit = int(agent_cfg.get("history_image_limit", 4) or 0)
        except (TypeError, ValueError):
            history_image_limit = 4
        raw_workspace = event.get_extra("workspace")
        workspace = (
            Path(str(raw_workspace)).expanduser().resolve() if raw_workspace else self.workspace
        )
        session = await self.session_store.get_or_create_session(
            event.unified_msg_origin,
            platform=event.get_platform_name(),
            adapter_id=event.get_platform_id(),
        )
        session_id = session["id"]
        project: dict[str, Any] | None = None
        session_project_id = str(session.get("project_id") or "").strip()
        if session_project_id:
            try:
                project = await self.session_store.get_project(session_project_id)
            except Exception:
                project = None
        if project:
            project_workspace = str(project.get("workspace_dir") or "").strip()
            if not raw_workspace and project_workspace:
                candidate = Path(project_workspace).expanduser()
                if not candidate.is_absolute():
                    candidate = Path(self.config_manager.root) / candidate
                resolved = candidate.resolve()
                if resolved.is_dir():
                    workspace = resolved

        try:
            model_override = (
                str(event.get_extra("model_id") or "").strip()
                or str(event.get_extra("group_model_id") or "").strip()
                or (str(project.get("model_id") or "") if project else "")
                or str(agent_cfg.get("model_id") or "").strip()
                or None
            )
            model_config = self.provider_manager.get_model_config(model_override)
        except Exception as exc:
            async for item in self._fail(event, str(exc)):
                yield item
            return
        model_id = model_config.get("id")
        model_name = str(model_config.get("model") or model_id or "")
        event.set_extra("resolved_model_id", model_id)
        await self._trace(
            event.trace_id,
            "agent_start",
            {
                "session_id": session_id,
                "umo": event.unified_msg_origin,
                "model": model_id,
                "agent_id": str(event.get_extra("agent_id") or ""),
                "agent_name": str(event.get_extra("agent_name") or ""),
                "profile_id": str(event.get_extra("config_profile_id") or ""),
                "profile_name": str(event.get_extra("config_profile_name") or ""),
                "group_override_id": str(event.get_extra("group_override_id") or ""),
                "message": event.message_str[:500],
            },
        )

        # Load previous history before appending current user message.
        previous = await self.session_store.list_messages(session_id, limit=200)
        compaction = await self.session_store.get_latest_compaction(session_id)
        summary = ""
        if compaction:
            summary = str(compaction.get("summary") or "")
            first_kept = int(compaction.get("first_kept_message_id") or 0)
            previous = [m for m in previous if int(m.get("id") or 0) > first_kept]
        history = previous[-40:]
        sender_id = event.get_sender_id()
        sender_name = event.get_sender_name()
        sender_umo = event.unified_msg_origin
        if event.message_obj.message_type == "group" and sender_id:
            sender_umo = f"{event.get_platform_name()}:{event.get_platform_id()}:friend:{sender_id}"
        user_meta: dict[str, Any] = {
            "sender_id": sender_id,
            "sender_name": sender_name,
            "sender_umo": sender_umo,
        }
        user_meta.update(self._user_attachment_meta(event))
        reference_text = format_quote_forward_text(getattr(event.message_obj, "message", None))
        stored_user_text = str(event.message_str or "")
        if reference_text:
            stored_user_text = f"{stored_user_text}\n\n{reference_text}".strip()
        await self.session_store.add_message(
            session_id,
            "user",
            stored_user_text,
            trace_id=event.trace_id,
            meta=user_meta,
        )

        # Tool context & schemas.
        tool_ctx = ToolContext(
            event=event,
            session_id=session_id,
            config_manager=self.config_manager,
            session_store=self.session_store,
            provider_manager=self.provider_manager,
            agent_runtime=self,
            cron_manager=getattr(self, "cron_manager", None),
            knowledge_manager=getattr(self, "knowledge_manager", None),
            workspace=workspace,
        )
        tool_schemas: list[dict[str, Any]] = []
        tools_prompt = ""
        if self.tool_manager is not None:
            tool_schemas = self.tool_manager.openai_tools(tool_ctx)
            if tool_schemas:
                tools_prompt = self.tool_manager.describe_tools(tool_ctx)

        # Build system prompt: managed context files (SOUL.md/AGENTS.md/...) plus
        # workspace-discovered AGENTS.md files.
        trust = workspace_trust_status(self.config_manager, workspace)
        if not trust["trusted"]:
            await self._trace(event.trace_id, "workspace_untrusted", trust)
        context_files: list[dict[str, str]] = list(
            load_managed_context_files(
                self.config_manager.data_dir, bot_id=bot_id if bot_id != "webchat" else None
            )
        )
        if agent_cfg.get("agents_md_enabled", True) and trust["trusted"]:
            context_files.extend(
                discover_context_files(
                    self.config_manager.root,
                    filenames=agent_cfg.get("agents_md_files") or None,
                    workspace=workspace,
                )
            )
        skills_prompt = ""
        skills_cfg = self.config_manager.get("skills", {}) or {}
        if skills_cfg.get("enabled", True):
            skills = discover_skills(workspace, skills_cfg.get("directories") or [])
            skills = filter_trusted_skills(self.config_manager, skills, workspace)
            skills_prompt = format_skills_prompt(skills)
        if hasattr(self.config_manager, "get_memory_config"):
            memory_cfg = self.config_manager.get_memory_config(bot_id or None)
        else:
            memory_cfg = self.config_manager.get("memory", {}) or {}
        memory_prompt = ""
        memory_ids: list[int] = []
        if bool(memory_cfg.get("enabled", True)) and not bool(event.get_extra("subagent_run")):
            try:
                memories = await self.session_store.active_memories_for(
                    session_umo=event.unified_msg_origin,
                    user_umo=get_sender_scope_id(event),
                    agent_id=get_agent_scope_id(self.config_manager, event),
                )
                if (
                    len(memories) > 1
                    and bool(memory_cfg.get("semantic_retrieval", True))
                    and hasattr(self.provider_manager, "has_model_type")
                    and self.provider_manager.has_model_type("embedding")
                    and event.message_str
                ):
                    try:
                        vectors = await self.provider_manager.embed_texts(
                            [event.message_str, *[str(m.get("content") or "") for m in memories]]
                        )
                        query_vec = vectors[0]

                        def _cosine(a: list[float], b: list[float]) -> float:
                            dot = sum(x * y for x, y in zip(a, b))
                            na = sum(x * x for x in a) ** 0.5
                            nb = sum(y * y for y in b) ** 0.5
                            return dot / (na * nb) if na and nb else 0.0

                        scored = [
                            (_cosine(query_vec, vectors[i + 1]), memory)
                            for i, memory in enumerate(memories)
                        ]
                        scored.sort(key=lambda item: item[0], reverse=True)
                        memories = [item[1] for item in scored]
                        await self._trace(
                            event.trace_id,
                            "memory_semantic_rank",
                            {"count": len(memories)},
                        )
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("Semantic memory ranking failed: %s", exc)
                memory_prompt, memory_ids = format_memory_prompt(
                    memories, int(memory_cfg.get("inject_max_chars") or 4000)
                )
                if memory_ids:
                    await self.session_store.touch_memories(memory_ids)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to load memory prompt: %s", exc)
        knowledge_prompt = ""
        knowledge_hits = 0
        if hasattr(self.config_manager, "get_section_config"):
            knowledge_cfg = self.config_manager.get_section_config("knowledge", bot_id or None)
        else:
            knowledge_cfg = self.config_manager.get("knowledge", {}) or {}
        knowledge_manager = getattr(self, "knowledge_manager", None)
        if (
            knowledge_manager is not None
            and bool(knowledge_cfg.get("enabled", True))
            and bool(knowledge_cfg.get("auto_inject", True))
            and event.message_str
        ):
            try:
                access = knowledge_manager.bot_access(event.get_platform_id())
                hits: list[dict[str, Any]] = []
                if access.get("enabled"):
                    scope = access.get("scope")
                    hits = await knowledge_manager.search_all(
                        event.message_str,
                        kb_ids=scope,
                        provider_ids=scope,
                        top_k=int(knowledge_cfg.get("top_k") or 5),
                        threshold=float(knowledge_cfg.get("score_threshold") or 0.0),
                    )
                knowledge_hits = len(hits)
                knowledge_prompt = format_knowledge_prompt(
                    hits, int(knowledge_cfg.get("inject_max_chars") or 4000)
                )
                await self._trace(
                    event.trace_id,
                    "knowledge_retrieve",
                    {
                        "query": event.message_str[:300],
                        "hits": knowledge_hits,
                        "chars": len(knowledge_prompt),
                        "sources": [
                            {
                                "kb": hit.get("kb_name"),
                                "title": hit.get("document_title"),
                                "score": hit.get("score"),
                                "type": hit.get("source_type"),
                            }
                            for hit in hits[:10]
                        ],
                    },
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Knowledge auto retrieval failed: %s", exc)
                await self._trace(event.trace_id, "knowledge_error", {"error": str(exc)})
        memory_guidance = ""
        if bool(memory_cfg.get("enabled", True)) and not bool(event.get_extra("subagent_run")):
            approval_policy = str(memory_cfg.get("approval_policy") or "smart").strip().lower()
            if approval_policy == "auto":
                approval_guidance = "当前审批策略为全部自动通过，approval 可选 auto。"
            elif approval_policy == "manual":
                approval_guidance = "当前审批策略为全部需要管理员审批，approval 选 review。"
            else:
                smart_prompt = str(memory_cfg.get("smart_approval_prompt") or "").strip()
                if smart_prompt:
                    approval_guidance = (
                        "当前为智能审批模式，请遵循以下审批倾向提示来决定每条记忆的 approval："
                        f"{smart_prompt}"
                    )
                else:
                    approval_guidance = (
                        "当前为智能审批模式，系统没有预设审批倾向，请根据记忆内容的风险、"
                        "用户意图、作用域与影响范围自行判断 approval（auto 或 review）。"
                    )
            memory_guidance = (
                "当用户明确要求记住、纠正你或表达稳定偏好/规则/事实时，调用 remember_memory："
                "memory_type 选 short_term（临时事项，自动过期）或 long_term（长期稳定信息）；"
                "scope 选 session（仅当前会话）或 global（跨会话全局）。"
                "approval 表示你的审批判断：auto 表示免审批立即生效，review 表示提交管理员审批。"
                f"{approval_guidance}"
                "命中强制审批关键词会自动进入审批。一次性闲聊和工具输出不要保存。"
                "用户要求忘记时调用 forget_memory，保存前可用 list_memories 查重。"
            )
        identity_guidance = ""
        try:
            adapter = getattr(event, "adapter", None)
            adapter_cfg = getattr(adapter, "config", {}) or {}
            ask_identity_enabled = bool(adapter_cfg.get("ask_identity", False))
        except Exception:
            ask_identity_enabled = False
        if (
            ask_identity_enabled
            and not bool(event.get_extra("subagent_run"))
            and hasattr(self.config_manager, "get_umo_alias")
        ):
            try:
                has_real_history = any(
                    not (m.get("meta") or {}).get("exclude_from_context") for m in previous
                )
                is_group = (
                    getattr(getattr(event, "message_obj", None), "message_type", "friend")
                    == "group"
                )
                current_alias = bool(self.config_manager.get_umo_alias(event.unified_msg_origin))
                sender_alias = False
                if is_group and event.get_sender_id():
                    sender_umo = (
                        f"{event.get_platform_name()}:{event.get_platform_id()}:friend:"
                        f"{event.get_sender_id()}"
                    )
                    sender_alias = bool(self.config_manager.get_umo_alias(sender_umo))
                if not has_real_history and (not current_alias or (is_group and not sender_alias)):
                    if is_group and not current_alias and not sender_alias:
                        ask = "群聊名称和用户在群里的昵称"
                    elif is_group and not sender_alias:
                        ask = "用户在群里的昵称"
                    elif is_group and not current_alias:
                        ask = "群聊名称"
                    else:
                        ask = "用户的昵称"
                    identity_guidance = (
                        "当前是新会话，系统尚未记录可读的称呼信息，目前只能获得内部会话标识（UMO）。"
                        f"请在不影响回答任务的前提下，适时、自然地询问{ask}（例如在回答末尾顺带询问，"
                        "不要生硬打断，也不要反复追问）。用户告知后调用 set_chat_alias 保存别名："
                        "单聊/用户昵称可用 target=conversation 或 sender；群聊名称用 target=group；"
                        "群成员昵称用 target=sender；如果用户同时告知两者，可分别保存。"
                        "如果用户没有回答，不要阻塞任务。"
                    )
            except Exception:
                identity_guidance = ""
        subagents_prompt = ""
        if not bool(event.get_extra("subagent_run")) and hasattr(
            self.config_manager, "list_subagents"
        ):
            try:
                sub_cfg = self.config_manager.get_subagents_config()
                if bool(sub_cfg.get("enabled", True)):
                    items = self.config_manager.list_subagents(enabled_only=True)
                    if items:
                        lines = [
                            "可用子代理（复杂或可并行子任务可调用 delegate_to_subagent；"
                            "子代理拥有独立上下文，看不到当前历史，task 需提供完整背景、目标、约束和输出要求）："
                        ]
                        for item in items:
                            sid = str(item.get("id") or "")
                            name = str(item.get("name") or sid)
                            desc = str(item.get("description") or "")
                            model_hint = str(item.get("model_id") or "继承当前模型")
                            lines.append(
                                f"- `{sid}` · {name} · 模型 {model_hint}"
                                + (f" · {desc}" if desc else "")
                            )
                        subagents_prompt = "\n".join(lines)
            except Exception:
                subagents_prompt = ""
        override_prompt = event.get_extra("agent_system_prompt")
        base_prompt = (
            str(override_prompt)
            if override_prompt is not None and str(override_prompt).strip()
            else str(agent_cfg.get("system_prompt") or "")
        )
        project_prompt = str(
            event.get_extra("project_prompt")
            or (str(project.get("system_prompt") or "") if project else "")
            or ""
        ).strip()
        if project_prompt:
            base_prompt = (
                f"{base_prompt}\n\n[项目指令]\n{project_prompt}" if base_prompt else project_prompt
            )
        group_prompt = str(event.get_extra("group_system_prompt") or "").strip()
        if group_prompt:
            base_prompt = (
                f"{base_prompt}\n\n[群聊专属指令]\n{group_prompt}" if base_prompt else group_prompt
            )
        system_prompt = build_system_prompt(
            agent_name=str(event.get_extra("agent_name") or agent_cfg.get("name") or "Alice"),
            base_prompt=base_prompt,
            cwd=workspace,
            context_files=context_files,
            skills_prompt=skills_prompt,
            model_name=model_name,
            extra_sections={
                "group_context": str(event.get_extra("group_context") or ""),
                "memory_guidance": memory_guidance,
                "identity_guidance": identity_guidance,
                "subagents": subagents_prompt,
                "memory": memory_prompt,
                "knowledge": knowledge_prompt,
                "tools": tools_prompt,
                "runtime": (
                    f"Current local time: {datetime.now().astimezone().isoformat(timespec='seconds')} "
                    f"(Unix timestamp: {int(time.time())}, timezone: {time.tzname[0]}). "
                    "Use this when creating scheduled tasks or answering time-related questions."
                ),
            },
        )
        enriched_history, history_images = await self._enrich_history_images(
            history, workspace, limit=history_image_limit
        )
        user_content = await self._build_user_content(event, workspace)
        messages = build_messages(
            system_prompt,
            enriched_history,
            event.message_str,
            summary=summary,
            user_content=user_content,
        )
        await self._trace(
            event.trace_id,
            "prompt_built",
            {
                "system_prompt_chars": len(system_prompt),
                "workspace": str(workspace),
                "context_files": [c["path"] for c in context_files],
                "history_messages": len(history),
                "history_images": history_images,
                "tools": [t["function"]["name"] for t in tool_schemas],
                "memories": memory_ids,
                "memory_chars": len(memory_prompt),
                "identity_guidance": bool(identity_guidance),
                "knowledge_hits": knowledge_hits,
                "knowledge_chars": len(knowledge_prompt),
                "group_context_messages": int(event.get_extra("group_context_messages") or 0),
                "group_context_chars": len(str(event.get_extra("group_context") or "")),
                "estimated_tokens": estimate_messages_tokens(messages),
            },
        )

        # Optional compaction before sending to the model.
        compaction_cfg = agent_cfg.get("compaction") or {}
        context_window = int(model_config.get("max_context_tokens") or 128000)
        estimated = estimate_messages_tokens(messages)
        if (
            compaction_cfg.get("enabled", True)
            and len(history) >= 4
            and should_compact(
                estimated_tokens=estimated,
                context_window=context_window,
                reserve_tokens=int(compaction_cfg.get("reserve_tokens") or 16384),
                trigger_ratio=float(compaction_cfg.get("trigger_ratio") or 0.85),
            )
        ):
            older, kept = pick_kept_messages(
                history, int(compaction_cfg.get("keep_recent_tokens") or 20000)
            )
            if older:
                await self._trace(
                    event.trace_id,
                    "compaction_start",
                    {"messages": len(older), "tokens_before": estimated},
                )
                try:
                    tracked_files = extract_tracked_files([*previous, *older, *kept])
                    summary = await summarize_messages(
                        self.provider_manager,
                        older,
                        model_id=model_id,
                        previous_summary=summary,
                        tracked_files=tracked_files,
                    )
                    first_kept_id = int(kept[0]["id"]) if kept else 0
                    await self.session_store.add_compaction(
                        session_id, summary, first_kept_id, estimated
                    )
                    enriched_kept, _ = await self._enrich_history_images(
                        kept, workspace, limit=history_image_limit
                    )
                    messages = build_messages(
                        system_prompt,
                        enriched_kept,
                        event.message_str,
                        summary=summary,
                        user_content=user_content,
                    )
                    await self._trace(
                        event.trace_id,
                        "compaction_end",
                        {
                            "summary_chars": len(summary),
                            "first_kept_id": first_kept_id,
                            "tracked_files": len(tracked_files),
                        },
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Compaction failed, continuing with full history: %s", exc)
                    await self._trace(event.trace_id, "compaction_error", {"error": str(exc)})

        thinking_level = str(agent_cfg.get("thinking_level") or "auto")
        try:
            session_level = await self.session_store.get_kv(
                f"thinking_level:{event.unified_msg_origin}", ""
            )
            if session_level:
                thinking_level = str(session_level)
        except Exception:
            pass
        reasoning_visible = bool(agent_cfg.get("reasoning_visible", False))
        show_progress = bool(agent_cfg.get("show_tool_progress", True))
        max_steps = max(1, int(agent_cfg.get("max_steps") or 8))

        all_reply_parts: list[str] = []
        pending_images: list[Any] = []
        pending_files: list[Any] = []
        pending_cards: list[Any] = []
        overflow_retried = False
        usage_totals = {"prompt_tokens": 0, "completion_tokens": 0}
        first_token_ms: float | None = None
        reasoning_status_sent = False
        run_error: str | None = None

        def record_ttft() -> None:
            nonlocal first_token_ms
            if first_token_ms is None:
                first_token_ms = (time.monotonic() - started) * 1000

        async def consume_stream(
            step_messages: list[dict[str, Any]],
            *,
            tools_arg: list[dict[str, Any]] | None,
            allow_tools: bool,
        ) -> AsyncIterator[TurnEvent]:
            """Stream one model step; returns via StopAsyncIteration."""
            step_text_parts: list[str] = []
            step_reasoning_parts: list[str] = []
            step_tool_calls: list[dict[str, Any]] = []
            nonlocal reasoning_status_sent
            stream_kwargs: dict[str, Any] = {"model_id": model_id, "tools": tools_arg}
            if thinking_level and thinking_level != "auto":
                stream_kwargs["thinking_level"] = thinking_level
            async for chunk in self.provider_manager.chat_stream(step_messages, **stream_kwargs):
                if chunk.type == "reasoning":
                    step_reasoning_parts.append(chunk.text)
                    if reasoning_visible:
                        record_ttft()
                        yield TurnEvent("reasoning_delta", chunk.text)
                    elif show_progress and not reasoning_status_sent:
                        reasoning_status_sent = True
                        await self._trace(event.trace_id, "reasoning_start", {})
                        yield TurnEvent("reasoning_status", "正在思考…")
                elif chunk.type == "text":
                    if first_token_ms is None:
                        record_ttft()
                        await self._trace(
                            event.trace_id,
                            "first_token",
                            {"ttft_ms": round(first_token_ms, 2)},
                        )
                    step_text_parts.append(chunk.text)
                    all_reply_parts.append(chunk.text)
                    yield TurnEvent("text_delta", chunk.text)
                elif chunk.type == "tool_call" and chunk.tool_call:
                    if allow_tools:
                        step_tool_calls.append(chunk.tool_call)
                    else:
                        await self._trace(
                            event.trace_id,
                            "tool_call_unhandled",
                            {"tool_call": chunk.tool_call},
                        )
                elif chunk.type == "usage" and chunk.usage:
                    usage_totals["prompt_tokens"] += int(chunk.usage.get("prompt_tokens") or 0)
                    usage_totals["completion_tokens"] += int(
                        chunk.usage.get("completion_tokens") or 0
                    )
            reasoning_text = "".join(step_reasoning_parts)
            yield TurnEvent(
                "_step_done",
                data={
                    "text": "".join(step_text_parts),
                    "reasoning_chars": len(reasoning_text),
                    "reasoning_content": reasoning_text[:20000],
                    "tool_calls": step_tool_calls,
                },
            )

        for step in range(max_steps):
            step_result: dict[str, Any] = {}
            try:
                if self.tool_manager is not None:
                    tool_schemas = self.tool_manager.openai_tools(tool_ctx)
                async for item in consume_stream(
                    messages,
                    tools_arg=tool_schemas or None,
                    allow_tools=True,
                ):
                    if item.type == "_step_done":
                        step_result = item.data
                        continue
                    yield item
            except Exception as exc:  # noqa: BLE001
                message_text = str(exc)
                lowered = message_text.lower()
                is_overflow = any(
                    marker in lowered
                    for marker in (
                        "context length",
                        "context_length",
                        "maximum context",
                        "too many tokens",
                        "token limit",
                        "input is too long",
                        "prompt is too long",
                        "exceeds the maximum",
                    )
                )
                if is_overflow and not overflow_retried and len(history) >= 4:
                    overflow_retried = True
                    await self._trace(
                        event.trace_id,
                        "overflow_recovery_start",
                        {"error": message_text[:300], "history_messages": len(history)},
                    )
                    try:
                        keep_tokens = max(
                            1000, int(compaction_cfg.get("keep_recent_tokens") or 20000) // 3
                        )
                        older, kept = pick_kept_messages(history, keep_tokens)
                        if older:
                            summary = await summarize_messages(
                                self.provider_manager,
                                older,
                                model_id=model_id,
                                previous_summary=summary,
                                tracked_files=extract_tracked_files(history),
                            )
                            first_kept_id = int(kept[0].get("id") or 0) if kept else 0
                            await self.session_store.add_compaction(
                                session_id, summary, first_kept_id, estimated
                            )
                            history = kept
                            enriched_kept, _ = await self._enrich_history_images(
                                kept, workspace, limit=history_image_limit
                            )
                            messages = build_messages(
                                system_prompt,
                                enriched_kept,
                                event.message_str,
                                summary=summary,
                                user_content=user_content,
                            )
                            await self._trace(
                                event.trace_id,
                                "overflow_recovery_end",
                                {
                                    "summary_chars": len(summary),
                                    "kept_messages": len(kept),
                                },
                            )
                            step -= 1
                            continue
                    except Exception as compact_exc:  # noqa: BLE001
                        logger.warning("Overflow recovery compaction failed: %s", compact_exc)
                logger.exception("Agent model call failed")
                await self._trace(event.trace_id, "agent_error", {"error": message_text})
                yield TurnEvent("error", f"模型请求失败：{message_text}")
                yield TurnEvent("turn_finished", data={"error": message_text})
                return

            step_text = str(step_result.get("text") or "")
            step_tool_calls = list(step_result.get("tool_calls") or [])
            assistant_message: dict[str, Any] = {
                "role": "assistant",
                "content": step_text or None,
            }
            meta: dict[str, Any] = {}
            if step_tool_calls:
                assistant_message["tool_calls"] = step_tool_calls
                meta["tool_calls"] = step_tool_calls
            if step_result.get("reasoning_chars"):
                meta["reasoning_chars"] = step_result["reasoning_chars"]
            if step_result.get("reasoning_content"):
                meta["reasoning_content"] = step_result["reasoning_content"]
            if (pending_images or pending_files or pending_cards) and not step_tool_calls:
                if pending_images:
                    meta["images"] = [
                        img.model_dump() if hasattr(img, "model_dump") else img
                        for img in pending_images
                    ]
                if pending_files:
                    meta["files"] = [
                        f.model_dump() if hasattr(f, "model_dump") else f for f in pending_files
                    ]
                if pending_cards:
                    meta["cards"] = [
                        c.model_dump() if hasattr(c, "model_dump") else c for c in pending_cards
                    ]
                pending_images = []
                pending_files = []
                pending_cards = []
            if step_text or step_tool_calls:
                messages.append(assistant_message)
                await self.session_store.add_message(
                    session_id,
                    "assistant",
                    step_text,
                    trace_id=event.trace_id,
                    meta=meta,
                )
            if not step_tool_calls:
                break

            await self._trace(
                event.trace_id,
                "agent_step",
                {
                    "step": step + 1,
                    "tool_calls": [c.get("function", {}).get("name") for c in step_tool_calls],
                },
            )
            for call in step_tool_calls:
                call_id = str(call.get("id") or f"call_{uuid4().hex[:10]}")
                function = call.get("function") or {}
                tool_name = str(function.get("name") or "")
                raw_args = function.get("arguments") or "{}"
                yield TurnEvent("tool_started", data={"id": call_id, "name": tool_name})
                if show_progress:
                    yield TurnEvent("progress", f"正在调用工具：{tool_name}")
                await self._trace(
                    event.trace_id,
                    "agent_tool_call",
                    {"tool": tool_name, "id": call_id, "arguments": str(raw_args)[:500]},
                )
                try:
                    args = ToolManager.parse_arguments(raw_args)
                except Exception as exc:  # noqa: BLE001
                    result = ToolResult(content=str(exc), is_error=True)
                else:
                    if self.tool_manager is not None:
                        result = await self.tool_manager.execute(tool_name, args, tool_ctx)
                    else:
                        result = ToolResult(content="工具系统未启用", is_error=True)
                yield TurnEvent(
                    "tool_finished",
                    data={"id": call_id, "name": tool_name, "is_error": result.is_error},
                )
                result_images = list(getattr(result, "images", None) or [])
                result_files = list(getattr(result, "files", None) or [])
                result_cards = list(getattr(result, "cards", None) or [])
                if result_images or result_files or result_cards:
                    pending_images.extend(result_images)
                    pending_files.extend(result_files)
                    pending_cards.extend(result_cards)
                    await self._trace(
                        event.trace_id,
                        "attachment",
                        {
                            "count": len(result_images) + len(result_files) + len(result_cards),
                            "images": len(result_images),
                            "files": len(result_files),
                            "cards": len(result_cards),
                            "sources": [
                                (img.url if getattr(img, "url", "") else getattr(img, "file", ""))
                                or f"base64:{len(getattr(img, 'base64', '') or '')}"
                                for img in result_images
                            ]
                            + [
                                f"{getattr(f, 'name', '') or 'file'}:{getattr(f, 'file', '')}"
                                for f in result_files
                            ]
                            + [
                                f"card:{getattr(c, 'card', {}).get('card_type', '')}"
                                for c in result_cards
                            ],
                        },
                    )
                    yield TurnEvent(
                        "attachment",
                        data={
                            "images": result_images,
                            "files": result_files,
                            "cards": result_cards,
                        },
                    )
                await self._trace(
                    event.trace_id,
                    "agent_tool_result",
                    {
                        "tool": tool_name,
                        "id": call_id,
                        "is_error": result.is_error,
                        "chars": len(result.content or ""),
                    },
                )
                tool_content = result.content or ("工具执行失败" if result.is_error else "")
                messages.append({"role": "tool", "tool_call_id": call_id, "content": tool_content})
                await self.session_store.add_message(
                    session_id,
                    "tool",
                    tool_content,
                    trace_id=event.trace_id,
                    meta={
                        "tool_call_id": call_id,
                        "tool": tool_name,
                        "is_error": result.is_error,
                    },
                )
        else:
            # Max steps reached with pending tool calls; ask for a final answer without tools.
            messages.append(
                {
                    "role": "user",
                    "content": "已达到最大工具调用步数，请基于已获得的信息直接给出最终回复，不要继续调用工具。",
                }
            )
            try:
                async for item in consume_stream(messages, tools_arg=None, allow_tools=False):
                    if item.type == "_step_done":
                        step_text = str(item.data.get("text") or "")
                        if step_text:
                            final_meta: dict[str, Any] = {}
                            if pending_images:
                                final_meta["images"] = [
                                    img.model_dump() if hasattr(img, "model_dump") else img
                                    for img in pending_images
                                ]
                            if pending_files:
                                final_meta["files"] = [
                                    f.model_dump() if hasattr(f, "model_dump") else f
                                    for f in pending_files
                                ]
                            if pending_cards:
                                final_meta["cards"] = [
                                    c.model_dump() if hasattr(c, "model_dump") else c
                                    for c in pending_cards
                                ]
                            pending_images = []
                            pending_files = []
                            pending_cards = []
                            await self.session_store.add_message(
                                session_id,
                                "assistant",
                                step_text,
                                trace_id=event.trace_id,
                                meta=final_meta,
                            )
                        continue
                    yield item
            except Exception as exc:  # noqa: BLE001
                run_error = str(exc)
                await self._trace(event.trace_id, "agent_error", {"error": run_error})
                yield TurnEvent("error", f"模型请求失败：{run_error}")

        final_text = "".join(all_reply_parts)
        duration_ms = (time.monotonic() - started) * 1000
        if not final_text and run_error:
            final_text = f"模型请求失败：{run_error}"
        await self.session_store.record_usage(
            trace_id=event.trace_id,
            session_id=session_id,
            umo=event.unified_msg_origin,
            model=model_id or "",
            prompt_tokens=usage_totals["prompt_tokens"],
            completion_tokens=usage_totals["completion_tokens"],
            ttft_ms=float(first_token_ms or 0),
            duration_ms=duration_ms,
        )
        await self._trace(
            event.trace_id,
            "agent_end",
            {
                "duration_ms": round(duration_ms, 2),
                "ttft_ms": round(first_token_ms or 0, 2),
                "reply_chars": len(final_text),
                "usage": usage_totals,
            },
        )
        yield TurnEvent(
            "turn_finished",
            data={
                "text": final_text,
                "usage": usage_totals,
                "ttft_ms": first_token_ms or 0,
                "duration_ms": duration_ms,
            },
        )

    async def _fail(self, event: AstrMessageEvent, message: str) -> AsyncIterator[TurnEvent]:
        await self._trace(event.trace_id, "agent_error", {"error": message})
        yield TurnEvent("error", f"模型配置错误：{message}")
        yield TurnEvent("turn_finished", data={"error": message})
