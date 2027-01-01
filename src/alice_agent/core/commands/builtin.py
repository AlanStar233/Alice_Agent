"""Built-in IM commands."""

from __future__ import annotations

from typing import Any

from alice_agent.core.agent.compaction import (
    estimate_messages_tokens,
    extract_tracked_files,
    pick_kept_messages,
    summarize_messages,
)
from alice_agent.core.agent.memory import (
    CATEGORY_LABELS,
    MEMORY_SCOPES,
    MEMORY_TYPES,
    SCOPE_LABELS,
    TYPE_LABELS,
    decide_memory_approval,
    memory_expires_at,
    resolve_scope_id,
)
from alice_agent.core.agent.tools.base import ToolContext
from alice_agent.core.commands.base import CommandContext, CommandResult, CommandSpec
from alice_agent.core.commands.registry import command_registry
from alice_agent.core.prompts.templates import list_prompt_templates
from alice_agent.core.skills.loader import discover_skills
from alice_agent.core.utils.trust import filter_trusted_skills


def _sender_umo(ctx: CommandContext) -> str:
    return resolve_scope_id("user", ctx.event, ctx.config_manager, ctx.session.get("umo", ""))


def _agent_config(ctx: CommandContext) -> dict[str, Any]:
    config_manager = ctx.config_manager
    if config_manager is None:
        return {}
    bot_id = ""
    if ctx.event is not None:
        try:
            bot_id = str(ctx.event.get_platform_id() or "")
        except Exception:
            bot_id = ""
    profile_id = ""
    if ctx.event is not None:
        try:
            profile_id = str(ctx.event.get_extra("config_profile_id") or "")
        except Exception:
            profile_id = ""
    if bot_id and hasattr(config_manager, "get_agent_config"):
        try:
            return config_manager.get_agent_config(bot_id, profile_id or None)
        except TypeError:
            return config_manager.get_agent_config(bot_id)
    return config_manager.get("agent", {}) or {}


def _memory_config(ctx: CommandContext) -> dict[str, Any]:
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
        return config_manager.get_memory_config(bot_id or None)
    return config_manager.get("memory", {}) or {}


def _session_umo(ctx: CommandContext) -> str:
    return str(ctx.session.get("umo") or getattr(ctx.event, "unified_msg_origin", "") or "")


async def cmd_help(ctx: CommandContext) -> CommandResult:
    disabled = list(ctx.config_manager.get("commands.disabled", []) or [])
    specs = [
        spec
        for spec in command_registry.unique_commands()
        if not spec.hidden
        and not command_registry.resolve_disabled(spec.name, disabled)
        and (ctx.is_admin or spec.permission != "admin")
    ]
    if ctx.argv and ctx.argv[0]:
        spec = command_registry.get(ctx.argv[0])
        if spec is None:
            custom = next(
                (
                    item
                    for item in (ctx.config_manager.get("commands.custom_commands", []) or [])
                    if isinstance(item, dict)
                    and str(item.get("name") or "").strip().lower() == ctx.argv[0].strip().lower()
                ),
                None,
            )
            if custom is None:
                return CommandResult(content=f"未找到指令：{ctx.argv[0]}")
            lines = [
                f"**/{custom.get('name')}** — {custom.get('description') or '自定义指令'}",
                f"用法：`{custom.get('usage') or '/' + str(custom.get('name'))}`",
                f"权限：{'管理员' if custom.get('permission') == 'admin' else '所有用户'}",
            ]
            if custom.get("aliases"):
                lines.append(
                    "别名：" + ", ".join("/" + str(a) for a in custom.get("aliases") or [])
                )
            return CommandResult(content="\n".join(lines))
        lines = [
            f"**/{spec.name}** — {spec.description}",
            f"用法：`{spec.usage}`",
            f"权限：{'管理员' if spec.permission == 'admin' else '所有用户'}",
        ]
        if spec.aliases:
            lines.append(f"别名：{', '.join('/' + a for a in spec.aliases)}")
        return CommandResult(content="\n".join(lines))
    by_category: dict[str, list[CommandSpec]] = {}
    for spec in specs:
        by_category.setdefault(spec.category, []).append(spec)
    labels = {
        "general": "通用",
        "session": "会话",
        "memory": "记忆",
        "tools": "工具与系统",
        "admin": "管理员",
    }
    lines = ["可用指令（输入 `/指令` 或 `/指令 参数`）："]
    for category in ["general", "session", "memory", "tools", "admin"]:
        items = by_category.get(category) or []
        if not items:
            continue
        lines.append(f"\n**{labels.get(category, category)}**")
        for spec in items:
            lines.append(f"- `/{spec.name}` — {spec.description}")
    custom_commands = [
        item
        for item in (ctx.config_manager.get("commands.custom_commands", []) or [])
        if isinstance(item, dict)
        and item.get("enabled", True)
        and str(item.get("name") or "").strip()
        and (ctx.is_admin or item.get("permission") != "admin")
        and not command_registry.resolve_disabled(str(item.get("name") or ""), disabled)
    ]
    if custom_commands:
        lines.append("\n**自定义指令**")
        for item in custom_commands:
            lines.append(f"- `/{item.get('name')}` — {item.get('description') or '自定义指令'}")
    templates = list_prompt_templates(ctx.config_manager.data_dir)
    plugin_manager = getattr(ctx.runtime, "plugin_manager", None)
    if plugin_manager is not None:
        templates = [*templates, *plugin_manager.list_templates()]
    if templates:
        lines.append("\n**Prompt 模板**")
        for template in templates:
            hint = f" {template['argument_hint']}" if template.get("argument_hint") else ""
            lines.append(
                f"- `/{template['name']}{hint}` — {template.get('description') or '展开为提示词'}"
            )
    skills_cfg = ctx.config_manager.get("skills", {}) or {}
    if skills_cfg.get("enabled", True):
        skills = discover_skills(ctx.config_manager.root, skills_cfg.get("directories") or [])
        if skills:
            names = ", ".join(f"`/skill:{item.name}`" for item in skills[:12])
            lines.append(f"\n**显式调用 Skill**\n{names}")
    lines.append("\n提示：普通对话直接发消息即可；指令不会消耗模型 token。")
    return CommandResult(content="\n".join(lines))


async def cmd_status(ctx: CommandContext) -> CommandResult:
    runtime = ctx.runtime
    model_id = ""
    try:
        model = runtime.provider_manager.get_model_config()
        model_id = str(model.get("id") or model.get("model") or "")
    except Exception:
        pass
    mcp_manager = getattr(runtime.tool_manager, "mcp_manager", None)
    mcp_statuses = mcp_manager.status() if mcp_manager is not None else []
    ready_mcp = sum(1 for row in mcp_statuses if row.get("state") == "ready")
    tool_count = len(runtime.tool_manager.list_tools())
    mem_total = 0
    try:
        rows = await ctx.session_store.list_memories(limit=500)
        mem_total = len(rows)
    except Exception:
        pass
    lines = [
        "**Alice Agent 状态**",
        f"- 会话：`{ctx.session.get('id', '')}`",
        f"- UMO：`{_session_umo(ctx)}`",
        f"- 模型：`{model_id or '未配置'}`",
        f"- 可用工具：{tool_count}",
        f"- MCP：{ready_mcp}/{len(mcp_statuses)} 就绪",
        f"- 记忆条目：{mem_total}",
    ]
    return CommandResult(content="\n".join(lines))


async def cmd_whoami(ctx: CommandContext) -> CommandResult:
    event = ctx.event
    sender_id = ctx.sender_id
    sender_umo = _sender_umo(ctx)
    aliases = ctx.config_manager.get_umo_aliases()
    alias = aliases.get(sender_umo, "")
    message_obj = getattr(event, "message_obj", None)
    chat_type = getattr(message_obj, "message_type", "friend")
    lines = [
        "**身份信息**",
        f"- 发送者 ID：`{sender_id}`",
        f"- 发送者 UMO：`{sender_umo}`",
        f"- 别名：{alias or '未设置'}",
        f"- 会话类型：{'群聊' if chat_type == 'group' else '单聊'}",
        f"- 会话 UMO：`{_session_umo(ctx)}`",
        f"- 权限：{'管理员' if ctx.is_admin else '普通用户'}",
    ]
    return CommandResult(content="\n".join(lines))


async def cmd_new(ctx: CommandContext) -> CommandResult:
    umo = _session_umo(ctx)
    source_id = str(ctx.session.get("id") or "")
    session = await ctx.session_store.create_session_branch(
        umo, source_id, label="新会话", copy_messages=False
    )
    ctx.session["id"] = session["id"]
    return CommandResult(content=f"已开启新会话分支：`{session['id']}`")


async def cmd_clone(ctx: CommandContext) -> CommandResult:
    umo = _session_umo(ctx)
    source_id = str(ctx.session.get("id") or "")
    session = await ctx.session_store.create_session_branch(
        umo, source_id, label="克隆", copy_messages=True
    )
    ctx.session["id"] = session["id"]
    return CommandResult(
        content=f"已克隆当前会话为 `{session['id']}`（复制 {session.get('copied_messages', 0)} 条消息）并切换到该分支。"
    )


async def cmd_fork(ctx: CommandContext) -> CommandResult:
    umo = _session_umo(ctx)
    source_id = str(ctx.session.get("id") or "")
    messages = await ctx.session_store.list_messages(source_id)
    cutoff: int | None = None
    raw = ctx.args.strip()
    if raw:
        try:
            cutoff = int(raw.lstrip("#"))
        except ValueError:
            return CommandResult(content="用法：`/fork [消息 id]`")
    else:
        user_ids = [int(m["id"]) for m in messages if m.get("role") == "user"]
        if len(user_ids) >= 2:
            cutoff = user_ids[-1] - 1
    session = await ctx.session_store.create_session_branch(
        umo,
        source_id,
        cutoff_id=cutoff,
        label="分支",
        copy_messages=True,
    )
    ctx.session["id"] = session["id"]
    return CommandResult(
        content=f"已创建分支 `{session['id']}`（复制 {session.get('copied_messages', 0)} 条消息）并切换到该分支。"
    )


async def cmd_tree(ctx: CommandContext) -> CommandResult:
    umo = _session_umo(ctx)
    current_id = str(ctx.session.get("id") or "")
    rows = await ctx.session_store.list_sessions_for_umo(umo)
    if not rows:
        return CommandResult(content="当前会话还没有分支。")
    lines = [f"当前 UMO 会话分支（{len(rows)}）："]
    for row in rows:
        mark = " ← 当前" if row["id"] == current_id else ""
        lines.append(
            f"- `{row['id']}` · {row.get('message_count', 0)} 条消息 · {row.get('title', '')}{mark}"
        )
    lines.append("使用 `/switch <会话 ID 前缀>` 切换分支。")
    return CommandResult(content="\n".join(lines))


async def cmd_switch(ctx: CommandContext) -> CommandResult:
    umo = _session_umo(ctx)
    prefix = ctx.args.strip()
    if not prefix:
        return CommandResult(content="用法：`/switch <会话 ID 前缀>`，可用 `/tree` 查看分支。")
    rows = await ctx.session_store.list_sessions_for_umo(umo)
    matches = [row for row in rows if str(row["id"]).startswith(prefix)]
    if not matches:
        return CommandResult(content=f"未找到分支：{prefix}")
    if len(matches) > 1:
        return CommandResult(
            content=f"匹配到多个分支，请输入更长 ID 前缀：{', '.join(r['id'] for r in matches[:5])}"
        )
    row = matches[0]
    await ctx.session_store.set_active_session(umo, str(row["id"]))
    # Persist reply into the target branch.
    ctx.session["id"] = row["id"]
    return CommandResult(content=f"已切换到会话分支 `{row['id']}`。")


async def cmd_reset(ctx: CommandContext) -> CommandResult:
    session_id = str(ctx.session.get("id") or "")
    removed = await ctx.session_store.reset_session_context(session_id)
    return CommandResult(content=f"已清空当前会话上下文（删除 {removed} 条消息）。")


async def cmd_stop(ctx: CommandContext) -> CommandResult:
    if ctx.cancel_session is None:
        return CommandResult(content="当前环境不支持停止任务。")
    umo = _session_umo(ctx)
    cancelled = await ctx.cancel_session(umo)
    if cancelled:
        return CommandResult(content=f"已停止当前会话的 {cancelled} 个进行中任务。")
    return CommandResult(content="当前会话没有正在执行的任务。")


async def cmd_allow(ctx: CommandContext) -> CommandResult:
    umo = _session_umo(ctx)
    key = f"tool_approvals:{umo}"
    current = await ctx.session_store.get_kv(key, [])
    approved = [str(item) for item in current] if isinstance(current, list) else []
    raw = ctx.args.strip()
    if not raw:
        if not approved:
            return CommandResult(content="当前会话还没有授权的工具。用法：`/allow <工具名> [off]`")
        lines = "\n".join(f"- `{n}`" for n in approved)
        return CommandResult(content=f"当前会话已授权的工具：\n{lines}")
    parts = raw.split()
    tool_name = parts[0]
    disable = len(parts) > 1 and parts[1].lower() in {"off", "remove", "取消", "撤销"}
    if disable:
        approved = [name for name in approved if name != tool_name]
        action = f"已撤销工具 `{tool_name}` 的授权"
    else:
        if tool_name not in approved:
            approved.append(tool_name)
        action = f"已授权工具 `{tool_name}` 在当前会话使用"
    await ctx.session_store.set_kv(key, approved)
    return CommandResult(content=action + "。")


async def cmd_delete_branch(ctx: CommandContext) -> CommandResult:
    umo = _session_umo(ctx)
    current_id = str(ctx.session.get("id") or "")
    prefix = ctx.args.strip().lstrip("#")
    rows = await ctx.session_store.list_sessions_for_umo(umo)
    if not prefix:
        lines = ["用法：`/delete_branch <分支 ID 前缀>`"]
        if rows:
            lines.append("当前分支：")
            for row in rows:
                mark = " ← 当前" if str(row["id"]) == current_id else ""
                lines.append(f"- `{row['id']}` · {row.get('message_count', 0)} 条消息{mark}")
        return CommandResult(content="\n".join(lines))
    matches = [row for row in rows if str(row["id"]).startswith(prefix)]
    if not matches:
        return CommandResult(content=f"未找到分支：{prefix}")
    if len(matches) > 1:
        return CommandResult(
            content="匹配到多个分支，请输入更长 ID 前缀：\n"
            + "\n".join(f"- `{row['id']}`" for row in matches[:8])
        )
    target = matches[0]
    target_id = str(target["id"])
    if target_id == current_id:
        others = [row for row in rows if str(row["id"]) != current_id]
        if not others:
            return CommandResult(
                content="这是当前 UMO 的唯一分支，不能通过指令删除；请在 Web 会话列表中删除整个会话。"
            )
        next_row = others[0]
        await ctx.session_store.set_active_session(umo, str(next_row["id"]))
        ctx.session["id"] = str(next_row["id"])
        await ctx.session_store.delete_session(target_id)
        return CommandResult(
            content=f"已删除当前分支 `{target_id}`，并切换到分支 `{next_row['id']}`。"
        )
    await ctx.session_store.delete_session(target_id)
    return CommandResult(content=f"已删除分支 `{target_id}`。")


async def cmd_compact(ctx: CommandContext) -> CommandResult:
    session_id = str(ctx.session.get("id") or "")
    messages = await ctx.session_store.list_messages(session_id)
    if len(messages) < 4:
        return CommandResult(content="当前会话消息较少，暂时不需要压缩。")
    compaction_cfg = _agent_config(ctx).get("compaction", {}) or {}
    keep_tokens = int(compaction_cfg.get("keep_recent_tokens") or 20000)
    older, kept = pick_kept_messages(messages, keep_tokens)
    if not older:
        return CommandResult(content="当前消息都在保留窗口内，无需压缩。")
    previous = await ctx.session_store.get_latest_compaction(session_id)
    previous_summary = str(previous.get("summary") or "") if previous else ""
    model_id = str(ctx.config_manager.get("providers.default_model", "") or "")
    estimated = estimate_messages_tokens(messages)
    try:
        summary = await summarize_messages(
            ctx.runtime.provider_manager,
            older,
            model_id=model_id or None,
            previous_summary=previous_summary,
            custom_instructions=ctx.args.strip(),
            tracked_files=extract_tracked_files(messages),
        )
    except Exception as exc:  # noqa: BLE001
        return CommandResult(content=f"上下文压缩失败：{exc}")
    first_kept_id = int(kept[0].get("id") or 0) if kept else 0
    await ctx.session_store.add_compaction(session_id, summary, first_kept_id, estimated)
    return CommandResult(
        content=(
            f"已压缩 {len(older)} 条历史消息，保留最近 {len(kept)} 条，摘要 {len(summary)} 字符。"
        )
    )


async def cmd_trace(ctx: CommandContext) -> CommandResult:
    session_id = str(ctx.session.get("id") or "")
    trace_id = await ctx.session_store.latest_trace_id(session_id)
    if not trace_id:
        return CommandResult(content="当前会话还没有可查看的 Trace。")
    return CommandResult(
        content=f"最近一次执行的 Trace ID：`{trace_id}`\n可在 Web 管理台「Trace」页面搜索查看。"
    )


async def cmd_remember(ctx: CommandContext) -> CommandResult:
    args = ctx.args.strip()
    if not args:
        return CommandResult(content="用法：`/remember [session|global] [short|long] <内容>`")
    scope = "session"
    memory_type = "long_term"
    content = args
    # Parse optional leading scope / type tokens in any order.
    for _ in range(2):
        first, sep, rest = content.partition(" ")
        token = first.strip().lower()
        if not sep or not rest.strip():
            break
        if token in {"session", "global", "user", "agent"}:
            scope = "global" if token in {"user", "agent"} else token
            content = rest.strip()
            continue
        if token in {"short", "short_term", "短期", "long", "long_term", "长期"}:
            memory_type = "short_term" if token in {"short", "short_term", "短期"} else "long_term"
            content = rest.strip()
            continue
        break
    if scope not in MEMORY_SCOPES:
        return CommandResult(content="记忆级别只能是 session / global。")
    if memory_type not in MEMORY_TYPES:
        return CommandResult(content="记忆类型只能是 short / long。")
    if len(content) > 2000:
        return CommandResult(content="记忆内容过长（最多 2000 字符）。")
    category = "preference"
    if content.lower().startswith(("[rule]", "[规则]")):
        category = "rule"
        content = content.split("]", 1)[1].strip()
    scope_id = resolve_scope_id(
        scope,
        ctx.event,
        ctx.config_manager,
        fallback_session_id=str(ctx.session.get("id") or ""),
    )
    if not scope_id:
        return CommandResult(content="无法确定该作用域 ID。")
    memory_cfg = _memory_config(ctx)
    if not bool(memory_cfg.get("enabled", True)):
        return CommandResult(content="记忆功能已关闭。")
    status, approval_reason = decide_memory_approval(
        memory_cfg,
        memory_type=memory_type,
        scope=scope,
        category=category,
        content=content,
        approval="",
    )
    memory = await ctx.session_store.add_memory(
        scope,
        scope_id,
        content,
        category=category,
        source="command",
        status=status,
        source_trace_id=str(getattr(ctx.event, "trace_id", "") or ""),
        expires_at=memory_expires_at(memory_cfg, memory_type),
        memory_type=memory_type,
        approval_reason=approval_reason,
    )
    type_label = TYPE_LABELS.get(memory_type, memory_type)
    scope_label = SCOPE_LABELS.get(scope, scope)
    if status == "pending":
        note = f"（{approval_reason}，待管理员审批后生效）"
    else:
        note = f"（{approval_reason}，已立即生效）"
    return CommandResult(
        content=(
            f"已记住 #{memory.get('id')}（{type_label}记忆/{scope_label}/{status}）："
            f"{content}{note}"
        )
    )


async def cmd_memories(ctx: CommandContext) -> CommandResult:
    query = ctx.args.strip()
    status = None
    if query.lower() in {"pending", "active", "archived", "rejected"}:
        status = query.lower()
        query = ""
    scopes_to_check = ["global", "session"]
    lines: list[str] = []
    for scope in scopes_to_check:
        scope_id = resolve_scope_id(
            scope,
            ctx.event,
            ctx.config_manager,
            fallback_session_id=str(ctx.session.get("id") or ""),
        )
        if not scope_id:
            continue
        rows = await ctx.session_store.list_memories(
            scope=scope,
            scope_id=scope_id,
            status=status,
            query=query or None,
            limit=30,
        )
        for row in rows:
            row_type = str(row.get("memory_type") or "long_term")
            lines.append(
                f"#{row['id']} [{SCOPE_LABELS.get(scope, scope)}/"
                f"{TYPE_LABELS.get(row_type, row_type)}/{row['status']}/"
                f"{CATEGORY_LABELS.get(row['category'], row['category'])}] {row['content']}"
            )
    if not lines:
        return CommandResult(content="当前上下文范围内没有匹配的记忆。")
    return CommandResult(content="**当前相关记忆**\n" + "\n".join(lines[:30]))


async def cmd_forget(ctx: CommandContext) -> CommandResult:
    raw = ctx.args.strip()
    try:
        memory_id = int(raw.lstrip("#"))
    except ValueError:
        return CommandResult(content="用法：`/forget <记忆 id>`")
    memory = await ctx.session_store.get_memory(memory_id)
    if memory is None:
        return CommandResult(content=f"记忆不存在：{memory_id}")
    allowed = {
        scope: resolve_scope_id(
            scope,
            ctx.event,
            ctx.config_manager,
            fallback_session_id=str(ctx.session.get("id") or ""),
        )
        for scope in MEMORY_SCOPES
    }
    if allowed.get(str(memory.get("scope"))) != str(memory.get("scope_id")):
        return CommandResult(content="无权删除其他作用域的记忆。")
    await ctx.session_store.delete_memory(memory_id)
    return CommandResult(content=f"已忘记记忆 #{memory_id}：{memory.get('content')}")


async def cmd_tools(ctx: CommandContext) -> CommandResult:
    runtime = ctx.runtime
    ctx_tool = ToolContext(
        event=ctx.event,
        session_id=str(ctx.session.get("id") or ""),
        config_manager=ctx.config_manager,
        session_store=ctx.session_store,
        workspace=ctx.config_manager.root,
    )
    entries = runtime.tool_manager.list_tool_entries(ctx_tool)
    available = [row for row in entries if row.get("available")]
    lines = [f"可用工具（{len(available)}/{len(entries)}）："]
    for row in available[:60]:
        source = "MCP" if row.get("source") == "mcp" else "内置"
        lines.append(f"- `{row['name']}` ({source})")
    if len(available) > 60:
        lines.append(f"... 另有 {len(available) - 60} 个工具")
    return CommandResult(content="\n".join(lines))


async def cmd_skills(ctx: CommandContext) -> CommandResult:
    skills_cfg = ctx.config_manager.get("skills", {}) or {}
    skills = discover_skills(ctx.config_manager.root, skills_cfg.get("directories") or [])
    skills = filter_trusted_skills(ctx.config_manager, skills)
    if not skills:
        return CommandResult(content="还没有发现任何 Skill。")
    lines = [f"可用 Skills（{len(skills)}）："]
    for skill in skills:
        desc = f" — {skill.description}" if skill.description else ""
        lines.append(f"- `{skill.name}`{desc}")
    return CommandResult(content="\n".join(lines))


async def cmd_mcp(ctx: CommandContext) -> CommandResult:
    mcp_manager = getattr(ctx.runtime.tool_manager, "mcp_manager", None)
    if mcp_manager is None:
        return CommandResult(content="MCP 管理器未启用。")
    statuses = mcp_manager.status()
    if not statuses:
        return CommandResult(content="尚未配置 MCP Server。")
    keyword = ctx.args.strip().lower()
    if keyword:
        statuses = [
            row
            for row in statuses
            if str(row.get("id") or "").lower() == keyword
            or str(row.get("name") or "").lower() == keyword
        ]
        if not statuses:
            return CommandResult(content=f"未找到 MCP Server：{ctx.args.strip()}")
    state_labels = {
        "ready": "已就绪",
        "error": "连接失败",
        "connecting": "连接中",
        "disabled": "已禁用",
        "stopped": "未启动",
    }
    lines = [f"MCP Server（{len(statuses)}）："]
    for row in statuses:
        tools = list(row.get("tools") or [])
        state = str(row.get("state") or "unknown")
        transport = str(row.get("transport") or "")
        lines.append("")
        lines.append(
            f"**{row.get('name') or row.get('id')}** (`{row.get('id')}`)"
            f" · {state_labels.get(state, state)}"
            + (f" · {transport}" if transport else "")
            + f" · {len(tools)} 个工具"
        )
        if row.get("error"):
            lines.append(f"- 错误：{row['error']}")
        if not tools:
            lines.append("- 暂无可用工具")
            continue
        limit = len(tools) if keyword else 60
        for tool in tools[:limit]:
            name = str(tool.get("full_name") or tool.get("name") or "")
            desc = " ".join(str(tool.get("description") or "").split())
            if len(desc) > 120:
                desc = desc[:117] + "…"
            lines.append(f"- `{name}`" + (f" — {desc}" if desc else ""))
        if len(tools) > limit:
            lines.append(f"- … 还有 {len(tools) - limit} 个工具，可用 `/mcp {row.get('id')}` 查看")
    if not keyword:
        lines.append("")
        lines.append("提示：`/mcp <server_id>` 查看单个服务的完整工具列表。")
    return CommandResult(content="\n".join(lines))


async def cmd_thinking(ctx: CommandContext) -> CommandResult:
    umo = _session_umo(ctx)
    key = f"thinking_level:{umo}"
    levels = {"auto", "low", "medium", "high"}
    target = ctx.args.strip().lower()
    if not target:
        current = await ctx.session_store.get_kv(key, "") or str(
            _agent_config(ctx).get("thinking_level", "auto") or "auto"
        )
        return CommandResult(
            content=f"当前思考等级：`{current}`\n用法：`/thinking auto|low|medium|high`"
        )
    if target not in levels:
        return CommandResult(content="思考等级只能是 auto / low / medium / high")
    await ctx.session_store.set_kv(key, target)
    return CommandResult(content=f"已将当前会话思考等级设为 `{target}`。")


async def cmd_model(ctx: CommandContext) -> CommandResult:
    providers = ctx.config_manager.get("providers", {}) or {}
    models = providers.get("models") or []
    default = str(providers.get("default_model") or "")
    if ctx.argv and ctx.argv[0].lower() in {"set", "use", "切换"} and len(ctx.argv) >= 2:
        target = ctx.argv[1]
        ids = {str(m.get("id") or "") for m in models if isinstance(m, dict)}
        if target not in ids:
            return CommandResult(content=f"模型不存在：{target}")
        ctx.config_manager.update_section("providers", {"default_model": target})
        return CommandResult(content=f"已将默认模型切换为 `{target}`。")
    lines = [f"当前默认模型：`{default or '未配置'}`"]
    if models:
        lines.append("已配置模型：")
        for model in models:
            mid = str(model.get("id") or "")
            mark = " ← 默认" if mid == default else ""
            enabled = "" if model.get("enable", True) else "（已禁用）"
            lines.append(f"- `{mid}`{enabled}{mark}")
    lines.append("切换：`/model set <模型 id>`")
    return CommandResult(content="\n".join(lines))


async def cmd_reload(ctx: CommandContext) -> CommandResult:
    ctx.config_manager.reload()
    mcp_manager = getattr(ctx.runtime.tool_manager, "mcp_manager", None)
    if mcp_manager is not None:
        await mcp_manager.reload(wait=False)
    return CommandResult(content="配置已从磁盘重新加载；MCP 服务正在后台重连。")


def register_builtin_commands() -> None:
    specs = [
        CommandSpec(
            name="help",
            aliases=["帮助", "h"],
            description="查看可用指令或单个指令用法",
            usage="/help 或 /help <指令>",
            category="general",
            handler=cmd_help,
        ),
        CommandSpec(
            name="status",
            aliases=["状态"],
            description="查看当前会话、模型、MCP 与记忆状态",
            usage="/status",
            category="general",
            handler=cmd_status,
        ),
        CommandSpec(
            name="whoami",
            aliases=["我是谁"],
            description="查看自己的 UMO、别名、会话和权限",
            usage="/whoami",
            category="general",
            handler=cmd_whoami,
        ),
        CommandSpec(
            name="reset",
            aliases=["clear", "重置", "清空"],
            description="清空当前会话历史上下文",
            usage="/reset",
            category="session",
            handler=cmd_reset,
        ),
        CommandSpec(
            name="allow",
            aliases=["批准", "授权"],
            description="在当前会话授权需要审批的工具，或查看/撤销已授权工具",
            usage="/allow <工具名> [off]",
            category="admin",
            permission="admin",
            handler=cmd_allow,
        ),
        CommandSpec(
            name="new",
            aliases=["新会话"],
            description="开启一个新的空会话分支并切换过去",
            usage="/new",
            category="session",
            handler=cmd_new,
        ),
        CommandSpec(
            name="clone",
            aliases=["克隆"],
            description="复制当前会话为新的分支并切换",
            usage="/clone",
            category="session",
            handler=cmd_clone,
        ),
        CommandSpec(
            name="fork",
            aliases=["分支"],
            description="从当前会话的某个消息点创建分支并切换",
            usage="/fork [消息 id]",
            category="session",
            handler=cmd_fork,
        ),
        CommandSpec(
            name="tree",
            aliases=["分支列表"],
            description="查看当前 UMO 下的所有会话分支",
            usage="/tree",
            category="session",
            handler=cmd_tree,
        ),
        CommandSpec(
            name="delete_branch",
            aliases=["删除分支", "rmbranch", "delbranch"],
            description="删除当前 UMO 下的指定会话分支",
            usage="/delete_branch <分支 ID 前缀>",
            category="session",
            handler=cmd_delete_branch,
        ),
        CommandSpec(
            name="switch",
            aliases=["切换分支"],
            description="切换当前会话到指定的会话分支",
            usage="/switch <会话 ID 前缀>",
            category="session",
            handler=cmd_switch,
        ),
        CommandSpec(
            name="compact",
            aliases=["压缩"],
            description="立即压缩当前会话上下文，可附带自定义压缩要求",
            usage="/compact [额外要求]",
            category="session",
            handler=cmd_compact,
        ),
        CommandSpec(
            name="stop",
            aliases=["停止"],
            description="停止当前会话正在进行的思考与输出任务",
            usage="/stop",
            category="session",
            handler=cmd_stop,
        ),
        CommandSpec(
            name="trace",
            aliases=["追踪"],
            description="查看当前会话最近一次 Trace ID",
            usage="/trace",
            category="session",
            handler=cmd_trace,
        ),
        CommandSpec(
            name="remember",
            aliases=["记住"],
            description="写入记忆（可指定 session / global 级别与 short / long 类型）",
            usage="/remember [session|global] [short|long] <内容>",
            category="memory",
            handler=cmd_remember,
        ),
        CommandSpec(
            name="memories",
            aliases=["记忆"],
            description="列出当前相关记忆；可加 pending/active 等状态筛选",
            usage="/memories [状态] [关键词]",
            category="memory",
            handler=cmd_memories,
        ),
        CommandSpec(
            name="forget",
            aliases=["忘记"],
            description="按 id 删除当前作用域内的记忆",
            usage="/forget <id>",
            category="memory",
            handler=cmd_forget,
        ),
        CommandSpec(
            name="tools",
            aliases=["工具"],
            description="查看当前可用工具",
            usage="/tools",
            category="tools",
            handler=cmd_tools,
        ),
        CommandSpec(
            name="skills",
            aliases=["技能"],
            description="查看已发现的 Skills",
            usage="/skills",
            category="tools",
            handler=cmd_skills,
        ),
        CommandSpec(
            name="mcp",
            description="查看 MCP Server 状态",
            usage="/mcp",
            category="tools",
            handler=cmd_mcp,
        ),
        CommandSpec(
            name="thinking",
            aliases=["思考等级"],
            description="查看或设置当前会话的模型思考等级",
            usage="/thinking [auto|low|medium|high]",
            category="general",
            handler=cmd_thinking,
        ),
        CommandSpec(
            name="model",
            aliases=["模型"],
            description="查看或切换默认模型",
            usage="/model [set <模型 id>]",
            category="admin",
            permission="admin",
            handler=cmd_model,
        ),
        CommandSpec(
            name="reload",
            aliases=["重载"],
            description="从磁盘重新加载配置并后台重连 MCP",
            usage="/reload",
            category="admin",
            permission="admin",
            handler=cmd_reload,
        ),
    ]
    for spec in specs:
        if command_registry.get(spec.name) is None:
            command_registry.register(spec)
