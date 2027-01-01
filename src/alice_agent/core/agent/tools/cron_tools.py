"""Agent tools for self-managing scheduled cron jobs with creator/admin ownership."""

from __future__ import annotations

import time
from typing import Any

from alice_agent.core.agent.tools.base import FunctionTool, ToolContext, ToolResult
from alice_agent.core.cron.manager import normalize_cron_job_payload
from alice_agent.core.utils.permissions import actor_key, is_admin_event, owns_resource


def _event_umo(ctx: ToolContext) -> str:
    if ctx.event is None:
        return ""
    return str(getattr(ctx.event, "unified_msg_origin", "") or "")


def _schedule_label(job: dict[str, Any]) -> str:
    schedule_type = str(job.get("schedule_type") or "cron")
    if schedule_type == "cron":
        return f"cron:{job.get('cron_expr') or ''}"
    if schedule_type == "interval":
        return f"every {job.get('interval_seconds') or 0}s"
    run_at = job.get("run_at")
    return f"once@{run_at}" if run_at else "once"


def _job_line(job: dict[str, Any], *, current_umo: str = "") -> str:
    target = str(job.get("target_umo") or "")
    target_note = "（当前会话）" if current_umo and target == current_umo else ""
    enabled = "启用" if bool(job.get("enabled")) else "禁用"
    next_run = job.get("next_run_at")
    next_text = (
        time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(next_run))) if next_run else "-"
    )
    status = job.get("last_status") or "未运行"
    error = f" error={job.get('last_error')}" if job.get("last_error") else ""
    return (
        f"- `{job.get('id')}` {job.get('name')} | {_schedule_label(job)} | {enabled} | "
        f"target={target}{target_note} | next={next_text} | last={status}{error} | "
        f"owner={job.get('created_by') or '-'}\n  prompt: {str(job.get('prompt') or '')[:300]}"
    )


def _can_manage(ctx: ToolContext, job: dict[str, Any]) -> tuple[bool, bool]:
    admin = is_admin_event(ctx.event, ctx.config_manager)
    if admin:
        return True, True
    owner = str(job.get("created_by") or "")
    return owns_resource(owner, ctx.event, ctx.config_manager), False


async def list_cron_jobs(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    store = ctx.session_store
    if store is None:
        return ToolResult(content="会话存储未启用", is_error=True)
    jobs = await store.list_cron_jobs()
    admin = is_admin_event(ctx.event, ctx.config_manager)
    visible = [
        job
        for job in jobs
        if admin or owns_resource(str(job.get("created_by") or ""), ctx.event, ctx.config_manager)
    ]
    only_enabled = args.get("enabled")
    if isinstance(only_enabled, bool):
        visible = [job for job in visible if bool(job.get("enabled")) == only_enabled]
    limit = max(1, min(int(args.get("limit") or 50), 100))
    visible = visible[:limit]
    if not visible:
        return ToolResult(content="当前没有可管理的定时任务")
    current_umo = _event_umo(ctx)
    lines = [
        f"定时任务（{len(visible)}，{'管理员视角：全部任务' if admin else '仅显示你创建的任务'}）："
    ]
    lines.extend(_job_line(job, current_umo=current_umo) for job in visible)
    return ToolResult(content="\n".join(lines))


async def create_cron_job(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    store = ctx.session_store
    if store is None:
        return ToolResult(content="会话存储未启用", is_error=True)
    admin = is_admin_event(ctx.event, ctx.config_manager)
    current_umo = _event_umo(ctx)
    schedule_type = str(args.get("schedule_type") or "cron").strip().lower()
    run_at = args.get("run_at")
    delay = args.get("delay_seconds")
    if schedule_type == "once" and run_at is None and delay is not None:
        try:
            delay_seconds = float(delay)
        except (TypeError, ValueError):
            return ToolResult(content="delay_seconds 必须是数字（秒）", is_error=True)
        if delay_seconds <= 0 or delay_seconds > 10 * 365 * 24 * 3600:
            return ToolResult(content="delay_seconds 必须大于 0 且不超过 10 年", is_error=True)
        run_at = time.time() + delay_seconds
    payload: dict[str, Any] = {
        "name": args.get("name"),
        "schedule_type": schedule_type,
        "cron_expr": args.get("cron_expr"),
        "interval_seconds": args.get("interval_seconds"),
        "run_at": run_at,
        "prompt": args.get("prompt"),
        "enabled": args.get("enabled", True),
    }
    target_umo = str(args.get("target_umo") or current_umo).strip()
    if not admin:
        if not current_umo:
            return ToolResult(content="无法确定当前会话 UMO，不能创建定时任务", is_error=True)
        if target_umo != current_umo:
            return ToolResult(
                content="普通用户只能为自己当前会话创建定时任务；指定其他目标会话需要管理员权限",
                is_error=True,
            )
    payload["target_umo"] = target_umo
    try:
        clean = normalize_cron_job_payload(payload)
    except ValueError as exc:
        return ToolResult(content=f"定时任务参数无效: {exc}", is_error=True)
    clean["created_by"] = actor_key(ctx.event)
    job = await store.create_cron_job(clean)
    return ToolResult(
        content=f"已创建定时任务：\n{_job_line(job, current_umo=current_umo)}\n"
        f"创建者：{job.get('created_by') or '-'}（创建者和管理员可管理）"
    )


async def update_cron_job(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    store = ctx.session_store
    if store is None:
        return ToolResult(content="会话存储未启用", is_error=True)
    job_id = str(args.get("job_id") or "").strip()
    if not job_id:
        return ToolResult(content="job_id 必填（可用 list_cron_jobs 查看）", is_error=True)
    existing = await store.get_cron_job(job_id)
    if existing is None:
        return ToolResult(content=f"定时任务不存在: {job_id}", is_error=True)
    allowed, admin = _can_manage(ctx, existing)
    if not allowed:
        return ToolResult(content="无权修改该定时任务：仅创建者或管理员可以操作", is_error=True)
    patch = {
        key: args.get(key)
        for key in (
            "name",
            "schedule_type",
            "cron_expr",
            "interval_seconds",
            "run_at",
            "target_umo",
            "prompt",
            "enabled",
        )
        if key in args and args.get(key) is not None
    }
    if args.get("delay_seconds") is not None:
        try:
            delay_seconds = float(args.get("delay_seconds"))
        except (TypeError, ValueError):
            return ToolResult(content="delay_seconds 必须是数字（秒）", is_error=True)
        if delay_seconds <= 0 or delay_seconds > 10 * 365 * 24 * 3600:
            return ToolResult(content="delay_seconds 必须大于 0 且不超过 10 年", is_error=True)
        patch["run_at"] = time.time() + delay_seconds
        patch.setdefault("schedule_type", "once")
    if not patch:
        return ToolResult(content="没有提供要修改的字段", is_error=True)
    if not admin and "target_umo" in patch:
        new_target = str(patch.get("target_umo") or "").strip()
        current_umo = _event_umo(ctx)
        if new_target and new_target != current_umo and new_target != existing.get("target_umo"):
            return ToolResult(
                content="普通用户不能把任务改派到其他会话；需要管理员权限", is_error=True
            )
    try:
        clean = normalize_cron_job_payload(patch, existing)
    except ValueError as exc:
        return ToolResult(content=f"定时任务参数无效: {exc}", is_error=True)
    updated = await store.update_cron_job(job_id, **clean)
    if updated is None:
        return ToolResult(content=f"定时任务不存在: {job_id}", is_error=True)
    return ToolResult(
        content=f"已更新定时任务：\n{_job_line(updated, current_umo=_event_umo(ctx))}"
    )


async def delete_cron_job(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    store = ctx.session_store
    if store is None:
        return ToolResult(content="会话存储未启用", is_error=True)
    job_id = str(args.get("job_id") or "").strip()
    if not job_id:
        return ToolResult(content="job_id 必填", is_error=True)
    existing = await store.get_cron_job(job_id)
    if existing is None:
        return ToolResult(content=f"定时任务不存在: {job_id}", is_error=True)
    allowed, _admin = _can_manage(ctx, existing)
    if not allowed:
        return ToolResult(content="无权删除该定时任务：仅创建者或管理员可以操作", is_error=True)
    await store.delete_cron_job(job_id)
    return ToolResult(content=f"已删除定时任务 `{job_id}`（{existing.get('name')}）")


async def run_cron_job(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    store = ctx.session_store
    if store is None:
        return ToolResult(content="会话存储未启用", is_error=True)
    job_id = str(args.get("job_id") or "").strip()
    if not job_id:
        return ToolResult(content="job_id 必填", is_error=True)
    existing = await store.get_cron_job(job_id)
    if existing is None:
        return ToolResult(content=f"定时任务不存在: {job_id}", is_error=True)
    allowed, _admin = _can_manage(ctx, existing)
    if not allowed:
        return ToolResult(content="无权运行该定时任务：仅创建者或管理员可以操作", is_error=True)
    cron_manager = getattr(ctx, "cron_manager", None)
    if cron_manager is None:
        return ToolResult(content="定时任务调度器不可用", is_error=True)
    result = await cron_manager.run_job_now(job_id)
    if not result.get("ok"):
        return ToolResult(
            content=f"定时任务执行失败：{result.get('error') or '未知错误'}",
            is_error=True,
        )
    reply = str(result.get("reply") or "")
    return ToolResult(
        content=(
            f"定时任务已执行（trace={result.get('trace_id')}，{result.get('chars')} 字符）：\n"
            f"{reply[:2000]}"
        )
    )


def build_cron_tools() -> list[FunctionTool]:
    return [
        FunctionTool(
            name="list_cron_jobs",
            description=(
                "List scheduled tasks visible to the current actor: administrators see all tasks; "
                "other users see only tasks they created. Returns schedule, target, next run, last "
                "status and prompt."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "enabled": {"type": "boolean", "description": "Filter by enabled status"},
                    "limit": {"type": "integer", "default": 50, "minimum": 1, "maximum": 100},
                },
            },
            fn=list_cron_jobs,
        ),
        FunctionTool(
            name="create_cron_job",
            description=(
                "Create a scheduled task that wakes the Agent and sends the result to a target "
                "session. Creator owns the task; administrators own all tasks. Regular users may "
                "only target their current session UMO; administrators can choose any target UMO. "
                "schedule_type=cron requires 5-field cron_expr (local timezone), interval requires "
                "interval_seconds>=5, once requires run_at (Unix timestamp or ISO 8601) or "
                "delay_seconds (relative delay in seconds, recommended for requests like "
                "'in 1 minute'). Current local time is provided in <runtime> of the system prompt."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Task name"},
                    "schedule_type": {
                        "type": "string",
                        "enum": ["cron", "interval", "once"],
                        "default": "cron",
                    },
                    "cron_expr": {
                        "type": "string",
                        "description": "5-field cron expression, e.g. '0 9 * * 1-5'",
                    },
                    "interval_seconds": {"type": "integer", "minimum": 5},
                    "run_at": {
                        "type": "string",
                        "description": "Unix timestamp or ISO 8601 datetime for once tasks",
                    },
                    "delay_seconds": {
                        "type": "integer",
                        "minimum": 1,
                        "description": "For once tasks: delay in seconds from now (e.g. 60 for 1 minute later)",
                    },
                    "prompt": {"type": "string", "description": "Prompt sent to the Agent"},
                    "target_umo": {
                        "type": "string",
                        "description": "Target UMO; defaults to current session. Non-admin cannot target others.",
                    },
                    "enabled": {"type": "boolean", "default": True},
                },
                "required": ["name", "prompt"],
            },
            fn=create_cron_job,
        ),
        FunctionTool(
            name="update_cron_job",
            description=(
                "Update a scheduled task. Only the creator or an administrator can update a task."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "job_id": {"type": "string"},
                    "name": {"type": "string"},
                    "schedule_type": {"type": "string", "enum": ["cron", "interval", "once"]},
                    "cron_expr": {"type": "string"},
                    "interval_seconds": {"type": "integer", "minimum": 5},
                    "run_at": {"type": "string"},
                    "delay_seconds": {
                        "type": "integer",
                        "minimum": 1,
                        "description": "For once tasks: update run time to now + delay seconds",
                    },
                    "prompt": {"type": "string"},
                    "target_umo": {"type": "string"},
                    "enabled": {"type": "boolean"},
                },
                "required": ["job_id"],
            },
            fn=update_cron_job,
        ),
        FunctionTool(
            name="delete_cron_job",
            description="Delete a scheduled task. Only the creator or an administrator can delete it.",
            parameters={
                "type": "object",
                "properties": {"job_id": {"type": "string"}},
                "required": ["job_id"],
            },
            fn=delete_cron_job,
        ),
        FunctionTool(
            name="run_cron_job",
            description=(
                "Run a scheduled task immediately and return its reply. Only the creator or an "
                "administrator can run it."
            ),
            parameters={
                "type": "object",
                "properties": {"job_id": {"type": "string"}},
                "required": ["job_id"],
            },
            fn=run_cron_job,
        ),
    ]
