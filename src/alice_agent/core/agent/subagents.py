"""Subagent delegation engine: isolated runtime, model and tool policy."""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any

from alice_agent.core.events.models import (
    AstrMessageEvent,
    IncomingMessage,
    Plain,
    PlatformMetadata,
)

logger = logging.getLogger(__name__)

DEFAULT_DENY_TOOLS = [
    "delegate_to_subagent",
    "remember_memory",
    "forget_memory",
    "set_chat_alias",
]


def build_subagent_prompt(subagent: dict[str, Any]) -> str:
    explicit = str(subagent.get("system_prompt") or "").strip()
    if explicit:
        return explicit
    name = str(subagent.get("name") or subagent.get("id") or "子代理")
    description = str(subagent.get("description") or "").strip()
    base = f"你是子代理「{name}」。"
    if description:
        base += f"你的职责：{description}。"
    return (
        base + " 你拥有独立上下文，看不到主 Agent 之前的历史，只能看到本轮委派任务。"
        "请直接完成委派任务并给出清晰、可用的结果，不要与用户寒暄。"
    )


async def _record_parent_trace(store: Any, trace_id: str, event: str, data: dict[str, Any]) -> None:
    if store is None or not trace_id:
        return
    try:
        await store.record_trace(trace_id, event, data)
    except Exception:
        logger.debug("Failed to record subagent trace", exc_info=True)


async def run_subagent(
    subagent: dict[str, Any],
    task: str,
    ctx: Any,
) -> dict[str, Any]:
    """Run a single subagent turn with an isolated context and session."""
    runtime = getattr(ctx, "agent_runtime", None)
    if runtime is None:
        return {"ok": False, "text": "", "error": "Agent Runtime 不可用"}
    store = ctx.session_store
    config_manager = ctx.config_manager
    subagent_id = str(subagent.get("id") or "").strip()
    name = str(subagent.get("name") or subagent_id or "子代理")
    clean_task = str(task or "").strip()
    if not subagent_id:
        return {"ok": False, "text": "", "error": "子代理 ID 不能为空"}
    if not clean_task:
        return {"ok": False, "text": "", "error": "task 必填（要委派给子代理的任务）"}
    if len(clean_task) > 20000:
        return {"ok": False, "text": "", "error": "task 过长（最多 20000 字符）"}

    parent_event = ctx.event
    parent_umo = str(getattr(parent_event, "unified_msg_origin", "") or "")
    parent_trace = str(getattr(parent_event, "trace_id", "") or "") if parent_event else ""
    parent_session_id = str(ctx.session_id or "")
    depth = 0
    if parent_event is not None:
        try:
            depth = int(parent_event.get_extra("subagent_depth") or 0)
        except (TypeError, ValueError):
            depth = 0
    sub_cfg = (
        config_manager.get_subagents_config()
        if hasattr(config_manager, "get_subagents_config")
        else (config_manager.get("subagents", {}) or {})
    )
    max_depth = max(1, min(int(sub_cfg.get("max_depth") or 1), 5))
    if depth >= max_depth:
        return {
            "ok": False,
            "text": "",
            "error": f"已达到最大委派深度 {max_depth}，子代理不能再继续委派",
        }

    platform_meta = getattr(parent_event, "platform_meta", None)
    if not isinstance(platform_meta, PlatformMetadata):
        platform_meta = PlatformMetadata(
            name="subagent",
            description="subagent",
            id="subagent",
            support_streaming_message=True,
            support_proactive_message=False,
            supported_components=["plain"],
        )
    child_session_key = f"sub-{subagent_id}-{uuid.uuid4().hex[:10]}"
    incoming = IncomingMessage(
        message_id=uuid.uuid4().hex,
        message_str=clean_task,
        sender_id="subagent",
        sender_name=f"子代理 · {name}",
        session_id=child_session_key,
        platform_name=platform_meta.name,
        adapter_id=platform_meta.id,
        raw_message={"subagent": True, "subagent_id": subagent_id},
        message_type="friend",
        message=[Plain(text=clean_task)],
        timestamp=int(time.time()),
    )
    child_event = AstrMessageEvent(
        clean_task,
        incoming,
        platform_meta,
        child_session_key,
        adapter=getattr(parent_event, "adapter", None),
        is_wake=True,
    )
    child_event.set_extra("subagent_run", True)
    child_event.set_extra("subagent_id", subagent_id)
    child_event.set_extra("subagent_name", name)
    child_event.set_extra("subagent_depth", depth + 1)
    child_event.set_extra("subagent_parent_trace", parent_trace)
    child_event.set_extra("subagent_parent_session_id", parent_session_id)
    child_event.set_extra("agent_system_prompt", build_subagent_prompt(subagent))
    if parent_event is not None:
        profile_id = str(parent_event.get_extra("config_profile_id") or "")
        if profile_id:
            child_event.set_extra("config_profile_id", profile_id)
        profile_name = str(parent_event.get_extra("config_profile_name") or "")
        if profile_name:
            child_event.set_extra("config_profile_name", profile_name)
    workspace = getattr(ctx, "workspace", None)
    if workspace:
        child_event.set_extra("workspace", str(workspace))
    model_id = str(subagent.get("model_id") or "").strip()
    if not model_id and parent_event is not None:
        model_id = str(
            parent_event.get_extra("resolved_model_id") or parent_event.get_extra("model_id") or ""
        ).strip()
    if model_id:
        child_event.set_extra("model_id", model_id)

    overrides: dict[str, Any] = {}
    try:
        max_steps = int(subagent.get("max_steps") or 0)
    except (TypeError, ValueError):
        max_steps = 0
    if max_steps > 0:
        overrides["max_steps"] = max(1, min(max_steps, 32))
    try:
        max_chars = int(subagent.get("tool_result_max_chars", -1))
    except (TypeError, ValueError):
        max_chars = -1
    if max_chars >= 0:
        overrides["tool_result_max_chars"] = max_chars
    thinking = str(subagent.get("thinking_level") or "inherit").strip().lower()
    if thinking in {"auto", "low", "medium", "high"}:
        overrides["thinking_level"] = thinking
    if overrides:
        child_event.set_extra("subagent_config", overrides)

    allowed = [
        str(item).strip() for item in (subagent.get("allowed_tools") or []) if str(item).strip()
    ]
    denied = list(DEFAULT_DENY_TOOLS)
    for item in subagent.get("denied_tools") or []:
        clean = str(item or "").strip()
        if clean and clean not in denied:
            denied.append(clean)
    child_event.set_extra("subagent_tool_allow", allowed)
    child_event.set_extra("subagent_tool_deny", denied)

    child_session_id = ""
    if store is not None:
        child_session = await store.get_or_create_session(
            child_event.unified_msg_origin,
            platform="subagent",
            adapter_id=subagent_id,
            title=f"子代理 · {name}",
        )
        child_session_id = str(child_session.get("id") or "")

    def emit(kind: str, text: str = "") -> None:
        hub = getattr(runtime, "hub", None)
        if hub is None:
            return
        try:
            hub.publish(
                "session_stream",
                {
                    "session_id": child_session_id,
                    "trace_id": child_event.trace_id,
                    "type": kind,
                    "text": text,
                    "ts": time.time(),
                    "subagent_id": subagent_id,
                    "subagent_name": name,
                    "parent_session_id": parent_session_id,
                },
            )
        except Exception:
            pass

    started = time.monotonic()
    await _record_parent_trace(
        store,
        parent_trace,
        "subagent_start",
        {
            "subagent_id": subagent_id,
            "subagent_name": name,
            "child_trace_id": child_event.trace_id,
            "child_session_id": child_session_id,
            "depth": depth + 1,
            "model_id": model_id,
            "allowed_tools": allowed,
            "denied_tools": denied,
            "task": clean_task[:1000],
            "parent_umo": parent_umo,
        },
    )

    text_parts: list[str] = []
    final_text = ""
    usage: dict[str, Any] = {}
    error = ""
    finished_emitted = False
    emit("start")
    try:
        async for item in runtime.run_turn(child_event):
            if item.type == "text_delta" and item.text:
                text_parts.append(item.text)
                emit("text_delta", item.text)
            elif item.type in {"reasoning_status", "progress"} and item.text:
                emit("progress", str(item.text))
            elif item.type == "tool_started":
                tool_name = str((item.data or {}).get("name") or "")
                if tool_name:
                    emit("progress", f"正在调用工具：{tool_name}")
            elif item.type == "error" and item.text:
                error = str(item.text)
                emit("error", error)
            elif item.type == "turn_finished":
                final_text = str(item.data.get("text") or "".join(text_parts))
                usage = dict(item.data.get("usage") or {})
                if item.data.get("error"):
                    error = str(item.data.get("error"))
                emit("finished")
                finished_emitted = True
    except Exception as exc:  # noqa: BLE001
        logger.exception("Subagent %s failed", subagent_id)
        error = str(exc)
        emit("error", error)
    finally:
        if not finished_emitted:
            emit("finished")
        if not final_text:
            final_text = "".join(text_parts)
        duration_ms = round((time.monotonic() - started) * 1000, 2)
        await _record_parent_trace(
            store,
            parent_trace,
            "subagent_end",
            {
                "subagent_id": subagent_id,
                "subagent_name": name,
                "child_trace_id": child_event.trace_id,
                "child_session_id": child_session_id,
                "ok": not bool(error),
                "error": error,
                "reply_chars": len(final_text),
                "usage": usage,
                "duration_ms": duration_ms,
            },
        )
    return {
        "ok": not bool(error),
        "text": final_text,
        "error": error,
        "usage": usage,
        "child_trace_id": child_event.trace_id,
        "child_session_id": child_session_id,
        "subagent_id": subagent_id,
        "subagent_name": name,
    }
