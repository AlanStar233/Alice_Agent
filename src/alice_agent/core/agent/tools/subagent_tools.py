"""Tools for discovering and delegating to configured subagents."""

from __future__ import annotations

import re
from typing import Any

from alice_agent.core.agent.subagents import run_subagent
from alice_agent.core.agent.tools.base import FunctionTool, ToolContext, ToolResult
from alice_agent.core.utils.permissions import actor_key, is_admin_event


def _enabled_subagents(ctx: ToolContext) -> list[dict[str, Any]]:
    config_manager = ctx.config_manager
    if config_manager is None:
        return []
    if hasattr(config_manager, "list_subagents"):
        return config_manager.list_subagents(enabled_only=True)
    raw = (config_manager.get("subagents", {}) or {}).get("subagents") or []
    return [
        item
        for item in raw
        if isinstance(item, dict)
        and str(item.get("id") or "").strip()
        and item.get("enabled", True)
    ]


async def list_subagents(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    items = _enabled_subagents(ctx)
    if not items:
        return ToolResult(content="尚未配置可用的子代理")
    lines = ["可用子代理："]
    for item in items:
        sid = str(item.get("id") or "")
        name = str(item.get("name") or sid)
        desc = str(item.get("description") or "")
        model = str(item.get("model_id") or "继承当前模型")
        lines.append(f"- `{sid}` · {name} · 模型 {model}" + (f" · {desc}" if desc else ""))
    return ToolResult(content="\n".join(lines))


async def delegate_to_subagent(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    config_manager = ctx.config_manager
    if config_manager is None:
        return ToolResult(content="配置管理器不可用", is_error=True)
    sub_cfg = (
        config_manager.get_subagents_config()
        if hasattr(config_manager, "get_subagents_config")
        else (config_manager.get("subagents", {}) or {})
    )
    if not bool(sub_cfg.get("enabled", True)):
        return ToolResult(content="多 Agent / 子代理功能已关闭", is_error=True)
    subagent_id = str(args.get("subagent_id") or "").strip()
    if not subagent_id:
        return ToolResult(content="subagent_id 必填", is_error=True)
    subagent = (
        config_manager.get_subagent(subagent_id)
        if hasattr(config_manager, "get_subagent")
        else None
    )
    if subagent is None:
        return ToolResult(content=f"子代理不存在: {subagent_id}", is_error=True)
    if not bool(subagent.get("enabled", True)):
        return ToolResult(content=f"子代理已禁用: {subagent_id}", is_error=True)
    task = str(args.get("task") or "").strip()
    if not task:
        return ToolResult(content="task 必填（要委派给子代理的任务）", is_error=True)
    result = await run_subagent(subagent, task, ctx)
    name = str(result.get("subagent_name") or subagent_id)
    if not result.get("ok"):
        return ToolResult(
            content=f"子代理「{name}」执行失败：{result.get('error') or '未知错误'}",
            is_error=True,
            metadata={
                "subagent_id": subagent_id,
                "child_trace_id": result.get("child_trace_id") or "",
                "child_session_id": result.get("child_session_id") or "",
                "usage": result.get("usage") or {},
            },
        )
    text = str(result.get("text") or "").strip() or "（子代理未返回文本结果）"
    return ToolResult(
        content=f"子代理「{name}」结果：\n{text}",
        metadata={
            "subagent_id": subagent_id,
            "child_trace_id": result.get("child_trace_id") or "",
            "usage": result.get("usage") or {},
        },
    )


def _clean_string_list(value: Any) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    result: list[str] = []
    for item in value:
        clean = str(item or "").strip()
        if clean and clean not in result:
            result.append(clean)
    return result


async def create_subagent(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    if not is_admin_event(ctx.event, ctx.config_manager):
        return ToolResult(
            content="权限不足：创建子代理需要管理员权限",
            is_error=True,
            metadata={"error": "admin_required"},
        )
    config_manager = ctx.config_manager
    if config_manager is None:
        return ToolResult(content="配置管理器不可用", is_error=True)
    if not hasattr(config_manager, "update_section"):
        return ToolResult(content="配置管理器不支持保存子代理", is_error=True)
    subagent_id = str(args.get("id") or args.get("subagent_id") or "").strip()
    if not subagent_id:
        return ToolResult(content="id 必填（子代理 ID）", is_error=True)
    if not re.match(r"^[A-Za-z0-9_.-]{1,64}$", subagent_id):
        return ToolResult(
            content="子代理 ID 只能包含字母、数字、下划线、点和短横线（最多 64 字符）",
            is_error=True,
        )
    existing = (
        config_manager.get_subagent(subagent_id)
        if hasattr(config_manager, "get_subagent")
        else None
    )
    if existing is not None:
        return ToolResult(content=f"子代理已存在: {subagent_id}", is_error=True)

    name = str(args.get("name") or subagent_id).strip()[:120]
    description = str(args.get("description") or "").strip()[:1000]
    system_prompt = str(args.get("system_prompt") or "")
    if len(system_prompt) > 20000:
        return ToolResult(content="system_prompt 过长（最多 20000 字符）", is_error=True)
    model_id = str(args.get("model_id") or "").strip()
    if model_id:
        providers = config_manager.get("providers", {}) or {}
        models = providers.get("models") or []
        found = any(
            isinstance(item, dict)
            and str(item.get("id") or "") == model_id
            and item.get("enable", True)
            and str(item.get("model_type") or "chat") == "chat"
            for item in models
        )
        if not found:
            return ToolResult(content=f"未找到已启用的对话模型: {model_id}", is_error=True)
    allowed_tools = _clean_string_list(args.get("allowed_tools"))
    denied_tools = _clean_string_list(args.get("denied_tools"))
    try:
        max_steps = max(1, min(int(args.get("max_steps") or 4), 16))
    except (TypeError, ValueError):
        max_steps = 4
    try:
        max_result_chars = int(args.get("tool_result_max_chars", -1))
    except (TypeError, ValueError):
        max_result_chars = -1
    max_result_chars = max(-1, min(max_result_chars, 500000))
    thinking = str(args.get("thinking_level") or "inherit").strip().lower()
    if thinking not in {"inherit", "auto", "low", "medium", "high"}:
        thinking = "inherit"
    enabled = bool(args.get("enabled", True))
    item = {
        "id": subagent_id,
        "name": name,
        "description": description,
        "enabled": enabled,
        "model_id": model_id,
        "system_prompt": system_prompt,
        "allowed_tools": allowed_tools,
        "denied_tools": denied_tools,
        "max_steps": max_steps,
        "tool_result_max_chars": max_result_chars,
        "thinking_level": thinking,
    }
    sub_cfg = (
        config_manager.get_subagents_config()
        if hasattr(config_manager, "get_subagents_config")
        else (config_manager.get("subagents", {}) or {})
    )
    items = [dict(row) for row in (sub_cfg.get("subagents") or []) if isinstance(row, dict)]
    items.append(item)
    try:
        config_manager.update_section(
            "subagents",
            {
                "enabled": bool(sub_cfg.get("enabled", True)),
                "max_depth": int(sub_cfg.get("max_depth") or 1),
                "subagents": items,
            },
        )
    except Exception as exc:  # noqa: BLE001
        return ToolResult(content=f"创建子代理失败: {exc}", is_error=True)

    trace_id = str(getattr(ctx.event, "trace_id", "") or "")
    if ctx.session_store is not None:
        try:
            if trace_id:
                await ctx.session_store.record_trace(
                    trace_id,
                    "subagent_created",
                    {
                        "subagent_id": subagent_id,
                        "name": name,
                        "description": description,
                        "model_id": model_id,
                        "allowed_tools": allowed_tools,
                        "denied_tools": denied_tools,
                        "max_steps": max_steps,
                        "enabled": enabled,
                    },
                )
            if hasattr(ctx.session_store, "record_audit"):
                await ctx.session_store.record_audit(
                    "agent_create_subagent",
                    target=subagent_id,
                    detail={
                        "subagent": item,
                        "trace_id": trace_id,
                    },
                    actor=actor_key(ctx.event) or "agent",
                )
        except Exception:
            pass
    return ToolResult(
        content=(
            f"已创建子代理 `{subagent_id}`（{name}，"
            f"{'已启用' if enabled else '已禁用'}）。"
            "主 Agent 下一轮起即可看到并通过 delegate_to_subagent 调用；"
            "管理员也可以在「子代理」页面继续编辑。"
        ),
        metadata={"subagent_id": subagent_id},
    )


def build_subagent_tools() -> list[FunctionTool]:
    return [
        FunctionTool(
            name="list_subagents",
            description="List enabled subagents that can be delegated tasks, with id, name and description.",
            parameters={"type": "object", "properties": {}},
            fn=list_subagents,
        ),
        FunctionTool(
            name="create_subagent",
            description=(
                "ADMIN ONLY: create a new subagent configuration from the current conversation. "
                "Use when an administrator asks you to create/configure a subagent in natural "
                "language. Provide a unique id, name, description (used by the main Agent to decide "
                "when to delegate), optional model_id/system_prompt/thinking_level, and optional "
                "allowed_tools/denied_tools. The subagent becomes available to the main Agent on "
                "the next turn and can also be edited on the Web 子代理 page."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "id": {
                        "type": "string",
                        "description": "Unique subagent id (letters, digits, _ . -)",
                    },
                    "name": {"type": "string", "description": "Display name"},
                    "description": {
                        "type": "string",
                        "description": "Responsibility description used for delegation decisions",
                    },
                    "model_id": {
                        "type": "string",
                        "description": "Optional enabled chat model id; empty inherits current model",
                    },
                    "system_prompt": {
                        "type": "string",
                        "description": "Optional dedicated system prompt",
                    },
                    "allowed_tools": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional allowed tool names/globs; empty means all except denied",
                    },
                    "denied_tools": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional denied tool names/globs",
                    },
                    "max_steps": {
                        "type": "integer",
                        "default": 4,
                        "minimum": 1,
                        "maximum": 16,
                    },
                    "tool_result_max_chars": {
                        "type": "integer",
                        "default": -1,
                        "minimum": -1,
                        "maximum": 500000,
                    },
                    "thinking_level": {
                        "type": "string",
                        "enum": ["inherit", "auto", "low", "medium", "high"],
                        "default": "inherit",
                    },
                    "enabled": {"type": "boolean", "default": True},
                },
                "required": ["id", "name", "description"],
            },
            fn=create_subagent,
        ),
        FunctionTool(
            name="delegate_to_subagent",
            description=(
                "Delegate a self-contained subtask to a configured subagent with its own isolated "
                "context, optional model and restricted tool policy. The subagent cannot see the "
                "current conversation history, so include all necessary context, goals, constraints "
                "and expected output format in task. Use list_subagents or the system prompt catalog "
                "to choose subagent_id. Do not delegate trivial tasks; summarize the returned result "
                "for the user."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "subagent_id": {
                        "type": "string",
                        "description": "Configured subagent id",
                    },
                    "task": {
                        "type": "string",
                        "description": (
                            "Complete, self-contained task prompt including relevant context, "
                            "constraints and expected output"
                        ),
                    },
                },
                "required": ["subagent_id", "task"],
            },
            fn=delegate_to_subagent,
        ),
    ]
