"""Memory management tools exposed to the Agent."""

from __future__ import annotations

from typing import Any

from alice_agent.core.agent.memory import (
    CATEGORY_LABELS,
    MEMORY_CATEGORIES,
    MEMORY_SCOPES,
    MEMORY_TYPES,
    SCOPE_LABELS,
    TYPE_LABELS,
    decide_memory_approval,
    memory_expires_at,
    resolve_scope_id,
)
from alice_agent.core.agent.tools.base import FunctionTool, ToolContext, ToolResult


def _scope_id(ctx: ToolContext, scope: str) -> str:
    return resolve_scope_id(
        scope,
        ctx.event,
        ctx.config_manager,
        fallback_session_id=str(ctx.session_id or ""),
    )


def _memory_config(ctx: ToolContext) -> dict[str, Any]:
    config_manager = ctx.config_manager
    if config_manager is None:
        return {}
    bot_id = ""
    if ctx.event is not None:
        try:
            bot_id = str(ctx.event.get_platform_id() or "")
        except Exception:
            bot_id = ""
    if hasattr(config_manager, "get_memory_config"):
        try:
            return config_manager.get_memory_config(bot_id or None)
        except Exception:
            pass
    return config_manager.get("memory", {}) or {}


def _normalize_scope(raw: Any) -> str:
    scope = str(raw or "session").strip().lower()
    if scope in {"user", "agent"}:
        return "global"
    return scope


def _normalize_type(raw: Any) -> str:
    memory_type = str(raw or "long_term").strip().lower()
    if memory_type == "short":
        return "short_term"
    if memory_type == "long":
        return "long_term"
    return memory_type


async def remember_memory(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    store = ctx.session_store
    if store is None:
        return ToolResult(content="记忆存储未启用", is_error=True)
    memory_cfg = _memory_config(ctx)
    if not bool(memory_cfg.get("enabled", True)):
        return ToolResult(content="记忆功能已关闭", is_error=True)
    content = str(args.get("content") or "").strip()
    if not content:
        return ToolResult(content="content 必填（要记住的内容）", is_error=True)
    if len(content) > 2000:
        return ToolResult(content="content 过长（最多 2000 字符）", is_error=True)
    scope = _normalize_scope(args.get("scope"))
    if scope not in MEMORY_SCOPES:
        return ToolResult(content="scope 只能是 session / global", is_error=True)
    memory_type = _normalize_type(args.get("memory_type"))
    if memory_type not in MEMORY_TYPES:
        return ToolResult(content="memory_type 只能是 short_term / long_term", is_error=True)
    category = str(args.get("category") or "preference").strip().lower()
    if category not in MEMORY_CATEGORIES:
        return ToolResult(
            content="category 只能是 preference / rule / fact / workflow / correction",
            is_error=True,
        )
    approval = str(args.get("approval") or "").strip().lower()
    if approval not in {"", "auto", "review"}:
        return ToolResult(content="approval 只能是 auto / review", is_error=True)
    scope_id = _scope_id(ctx, scope)
    if not scope_id:
        return ToolResult(content="无法确定记忆作用域 ID", is_error=True)
    status, approval_reason = decide_memory_approval(
        memory_cfg,
        memory_type=memory_type,
        scope=scope,
        category=category,
        content=content,
        approval=approval,
    )
    event = ctx.event
    trace_id = str(getattr(event, "trace_id", "") or "")
    try:
        memory = await store.add_memory(
            scope,
            scope_id,
            content,
            category=category,
            source="agent_tool",
            status=status,
            source_trace_id=trace_id,
            expires_at=memory_expires_at(memory_cfg, memory_type),
            memory_type=memory_type,
            approval_reason=approval_reason,
        )
    except Exception as exc:  # noqa: BLE001
        return ToolResult(content=f"保存记忆失败: {exc}", is_error=True)
    type_label = TYPE_LABELS.get(memory_type, memory_type)
    scope_label = SCOPE_LABELS.get(scope, scope)
    if status == "pending":
        note = f"{approval_reason}；已进入待审批，管理员在 Web「记忆」页通过后才会生效。"
    else:
        note = f"{approval_reason}，已立即生效。"
    return ToolResult(
        content=(
            f"已记住（id={memory.get('id')}，{type_label}记忆/{scope_label}，"
            f"{status}）：{content}。{note}"
        )
    )


async def list_memories(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    store = ctx.session_store
    if store is None:
        return ToolResult(content="记忆存储未启用", is_error=True)
    scope = _normalize_scope(args.get("scope")) if args.get("scope") else ""
    status = str(args.get("status") or "").strip().lower() or None
    memory_type = str(args.get("memory_type") or "").strip().lower() or None
    if memory_type in {"short", "long"}:
        memory_type = "short_term" if memory_type == "short" else "long_term"
    query = str(args.get("query") or "").strip() or None
    limit = max(1, min(int(args.get("limit") or 30), 100))
    scopes = [scope] if scope else ["global", "session"]
    lines: list[str] = []
    for item_scope in scopes:
        if item_scope not in MEMORY_SCOPES:
            return ToolResult(content="scope 只能是 session / global", is_error=True)
        if memory_type and memory_type not in MEMORY_TYPES:
            return ToolResult(content="memory_type 只能是 short_term / long_term", is_error=True)
        scope_id = _scope_id(ctx, item_scope)
        if not scope_id:
            continue
        rows = await store.list_memories(
            scope=item_scope,
            scope_id=scope_id,
            status=status,
            memory_type=memory_type,
            query=query,
            limit=limit,
        )
        for row in rows:
            row_type = str(row.get("memory_type") or "long_term")
            lines.append(
                f"#{row['id']} [{SCOPE_LABELS.get(row['scope'], row['scope'])}/"
                f"{TYPE_LABELS.get(row_type, row_type)}/{row['status']}/"
                f"{CATEGORY_LABELS.get(row['category'], row['category'])}] {row['content']}"
            )
    if not lines:
        return ToolResult(content="当前上下文范围内没有匹配的记忆")
    return ToolResult(content="\n".join(lines[:limit]))


async def forget_memory(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    store = ctx.session_store
    if store is None:
        return ToolResult(content="记忆存储未启用", is_error=True)
    try:
        memory_id = int(args.get("id") or args.get("memory_id") or 0)
    except (TypeError, ValueError):
        memory_id = 0
    if memory_id <= 0:
        return ToolResult(content="id 必填（要忘记的记忆 id）", is_error=True)
    memory = await store.get_memory(memory_id)
    if memory is None:
        return ToolResult(content=f"记忆不存在: {memory_id}", is_error=True)
    allowed_scope_ids = {scope: _scope_id(ctx, scope) for scope in MEMORY_SCOPES}
    if allowed_scope_ids.get(str(memory.get("scope"))) != str(memory.get("scope_id")):
        return ToolResult(content="无权删除其他作用域的记忆", is_error=True)
    deleted = await store.delete_memory(memory_id)
    if not deleted:
        return ToolResult(content=f"记忆不存在: {memory_id}", is_error=True)
    return ToolResult(content=f"已忘记记忆 #{memory_id}：{memory.get('content')}")


def build_memory_tools() -> list[FunctionTool]:
    return [
        FunctionTool(
            name="remember_memory",
            description=(
                "Save a user-requested or clearly stable memory for future turns. Never save "
                "secrets, raw tool dumps or transient chatter. Two dimensions: memory_type "
                "(short_term=temporary, auto-expires; long_term=durable) and scope "
                "(session=current conversation only; global=all conversations). In smart approval "
                "mode you must decide approval yourself: approval='auto' activates immediately "
                "without admin approval; approval='review' requires administrator approval. "
                "Follow any approval tendency guidance in the system prompt; if none is provided, "
                "judge based on risk, user intent, scope and impact. Guardrail keywords can force "
                "review."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "content": {
                        "type": "string",
                        "description": "Concise memory content to remember",
                    },
                    "memory_type": {
                        "type": "string",
                        "enum": ["short_term", "long_term"],
                        "default": "long_term",
                        "description": "short_term = temporary memory with TTL; long_term = durable memory",
                    },
                    "scope": {
                        "type": "string",
                        "enum": ["session", "global"],
                        "default": "session",
                        "description": "session = current conversation only; global = all conversations",
                    },
                    "category": {
                        "type": "string",
                        "enum": ["preference", "rule", "fact", "workflow", "correction"],
                        "default": "preference",
                    },
                    "approval": {
                        "type": "string",
                        "enum": ["auto", "review"],
                        "description": (
                            "Your approval judgment: auto = activate immediately without admin "
                            "approval; review = needs administrator approval before activation"
                        ),
                    },
                },
                "required": ["content"],
            },
            fn=remember_memory,
        ),
        FunctionTool(
            name="list_memories",
            description=(
                "List accessible memories for the current global/session context, optionally "
                "filtered by scope, memory_type, status or keyword."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "scope": {"type": "string", "enum": ["session", "global"]},
                    "memory_type": {"type": "string", "enum": ["short_term", "long_term"]},
                    "status": {
                        "type": "string",
                        "enum": ["pending", "active", "rejected", "archived"],
                    },
                    "query": {"type": "string"},
                    "limit": {"type": "integer", "default": 30, "minimum": 1, "maximum": 100},
                },
            },
            fn=list_memories,
        ),
        FunctionTool(
            name="forget_memory",
            description="Delete a memory by id when the user asks you to forget it or it is wrong.",
            parameters={
                "type": "object",
                "properties": {
                    "id": {"type": "integer", "description": "Memory id from list_memories"}
                },
                "required": ["id"],
            },
            fn=forget_memory,
        ),
    ]
