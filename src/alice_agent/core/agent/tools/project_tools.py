"""Agent tools for Chat Projects with reserved workspace path and owner/admin permissions."""

from __future__ import annotations

import re
import shutil
import uuid
from pathlib import Path
from typing import Any

from alice_agent.core.agent.tools.base import FunctionTool, ToolContext, ToolResult
from alice_agent.core.utils.permissions import actor_key, is_admin_event, owns_resource


def _reserved_root(config_manager: Any) -> tuple[Path, Path]:
    root = Path(config_manager.root).expanduser().resolve()
    raw = str(
        config_manager.get("projects.agent_workspace_root", "workspace/projects")
        or "workspace/projects"
    ).strip()
    candidate = Path(raw).expanduser()
    if not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    if not resolved.is_relative_to(root):
        raise ValueError("Agent 项目预留根目录必须位于当前工作区根目录内")
    resolved.mkdir(parents=True, exist_ok=True)
    return root, resolved


def _project_visible(ctx: ToolContext, project: dict[str, Any]) -> bool:
    if is_admin_event(ctx.event, ctx.config_manager):
        return True
    owner = str(project.get("created_by") or "")
    if not owner:
        return True
    return owns_resource(owner, ctx.event, ctx.config_manager)


def _can_manage_project(ctx: ToolContext, project: dict[str, Any]) -> bool:
    if is_admin_event(ctx.event, ctx.config_manager):
        return True
    owner = str(project.get("created_by") or "")
    return bool(owner) and owns_resource(owner, ctx.event, ctx.config_manager)


def _project_workspace_path(ctx: ToolContext, project: dict[str, Any]) -> str:
    raw = str(project.get("workspace_dir") or "").strip()
    if not raw:
        return str(Path(ctx.config_manager.root).resolve())
    candidate = Path(raw).expanduser()
    if not candidate.is_absolute():
        candidate = Path(ctx.config_manager.root) / candidate
    return str(candidate.resolve())


def _model_ids(config_manager: Any) -> set[str]:
    providers = config_manager.get("providers", {}) or {}
    ids = {
        str(model.get("id"))
        for model in (providers.get("models") or [])
        if isinstance(model, dict) and model.get("id")
    }
    virtual = providers.get("virtual_models") or []
    if isinstance(virtual, dict):
        virtual = [{"id": key} for key in virtual]
    for item in virtual:
        if isinstance(item, dict) and item.get("id"):
            ids.add(str(item["id"]))
    return ids


def _validate_project_fields(
    args: dict[str, Any], ctx: ToolContext
) -> tuple[dict[str, Any], str | None]:
    clean: dict[str, Any] = {}
    if "name" in args and args.get("name") is not None:
        name = str(args.get("name") or "").strip()
        if not name:
            return {}, "项目名称不能为空"
        if len(name) > 100:
            return {}, "项目名称过长（最多 100 字符）"
        clean["name"] = name
    if "description" in args and args.get("description") is not None:
        clean["description"] = str(args.get("description") or "").strip()[:1000]
    if "system_prompt" in args and args.get("system_prompt") is not None:
        clean["system_prompt"] = str(args.get("system_prompt") or "").strip()[:10000]
    if "model_id" in args and args.get("model_id") is not None:
        model_id = str(args.get("model_id") or "").strip()
        if model_id and ctx.config_manager is not None:
            ids = _model_ids(ctx.config_manager)
            if ids and model_id not in ids:
                return {}, f"模型不存在: {model_id}"
        clean["model_id"] = model_id
    return clean, None


def _project_line(ctx: ToolContext, project: dict[str, Any], current_project_id: str = "") -> str:
    pid = str(project.get("id") or "")
    marker = "（当前项目）" if current_project_id and pid == current_project_id else ""
    return (
        f"- `{pid}` {project.get('name')}{marker} | path={_project_workspace_path(ctx, project)} | "
        f"model={project.get('model_id') or '默认'} | owner={project.get('created_by') or '共享'}\n"
        f"  {str(project.get('description') or '暂无描述')[:200]}"
    )


async def list_projects(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    store = ctx.session_store
    if store is None:
        return ToolResult(content="会话存储未启用", is_error=True)
    projects = await store.list_projects()
    visible = [project for project in projects if _project_visible(ctx, project)]
    query = str(args.get("query") or "").strip().lower()
    if query:
        visible = [
            project
            for project in visible
            if query
            in f"{project.get('name') or ''} {project.get('description') or ''} {project.get('id') or ''}".lower()
        ]
    limit = max(1, min(int(args.get("limit") or 30), 100))
    visible = visible[:limit]
    if not visible:
        return ToolResult(content="当前没有可访问的项目")
    session = (
        await store.get_session(str(ctx.session_id))
        if ctx.session_id and hasattr(store, "get_session")
        else None
    )
    current_project_id = str((session or {}).get("project_id") or "")
    lines = [
        f"项目列表（{len(visible)}，{'管理员视角：全部项目' if is_admin_event(ctx.event, ctx.config_manager) else '仅显示你创建的项目/共享项目'}）："
    ]
    lines.extend(_project_line(ctx, project, current_project_id) for project in visible)
    return ToolResult(content="\n".join(lines))


async def create_project(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    store = ctx.session_store
    if store is None:
        return ToolResult(content="会话存储未启用", is_error=True)
    clean, error = _validate_project_fields(args, ctx)
    if error:
        return ToolResult(content=error, is_error=True)
    name = str(clean.get("name") or "").strip()
    if not name:
        return ToolResult(content="项目名称 name 必填", is_error=True)
    try:
        workspace_root, reserved_root = _reserved_root(ctx.config_manager)
    except (OSError, ValueError) as exc:
        return ToolResult(content=f"项目预留目录不可用: {exc}", is_error=True)
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", name).strip("-").lower() or "project"
    slug = slug[:40]
    folder = f"{slug}-{uuid.uuid4().hex[:8]}"
    target = (reserved_root / folder).resolve()
    if not target.is_relative_to(reserved_root) or target == reserved_root:
        return ToolResult(content="项目目录超出预留目录范围，已拒绝", is_error=True)
    created_dir = False
    try:
        target.mkdir(parents=True, exist_ok=False)
        created_dir = True
        try:
            workspace_dir = target.relative_to(workspace_root).as_posix()
        except ValueError:
            workspace_dir = str(target)
        project = await store.create_project(
            name,
            description=str(clean.get("description") or ""),
            workspace_dir=workspace_dir,
            system_prompt=str(clean.get("system_prompt") or ""),
            model_id=str(clean.get("model_id") or ""),
            created_by=actor_key(ctx.event),
        )
    except Exception as exc:  # noqa: BLE001
        if created_dir:
            shutil.rmtree(target, ignore_errors=True)
        return ToolResult(content=f"创建项目失败: {exc}", is_error=True)
    project["workspace_path"] = str(target)
    return ToolResult(
        content=(
            f"已创建项目：\n{_project_line(ctx, project)}\n"
            f"工作目录已限制在预留目录 `{reserved_root.relative_to(workspace_root).as_posix()}` 内。"
            "如需使用其他目录，请管理员在 Web 后台创建或编辑项目。"
        )
    )


async def update_project(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    store = ctx.session_store
    if store is None:
        return ToolResult(content="会话存储未启用", is_error=True)
    project_id = str(args.get("project_id") or "").strip()
    if not project_id:
        return ToolResult(content="project_id 必填", is_error=True)
    existing = await store.get_project(project_id)
    if existing is None:
        return ToolResult(content=f"项目不存在: {project_id}", is_error=True)
    if not _can_manage_project(ctx, existing):
        return ToolResult(content="无权修改该项目：仅创建者或管理员可以操作", is_error=True)
    clean, error = _validate_project_fields(args, ctx)
    if error:
        return ToolResult(content=error, is_error=True)
    if not clean:
        return ToolResult(
            content="没有提供要修改的字段（name/description/system_prompt/model_id）", is_error=True
        )
    updated = await store.update_project(project_id, **clean)
    if updated is None:
        return ToolResult(content=f"项目不存在: {project_id}", is_error=True)
    return ToolResult(content=f"已更新项目：\n{_project_line(ctx, updated)}")


async def delete_project(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    store = ctx.session_store
    if store is None:
        return ToolResult(content="会话存储未启用", is_error=True)
    project_id = str(args.get("project_id") or "").strip()
    if not project_id:
        return ToolResult(content="project_id 必填", is_error=True)
    existing = await store.get_project(project_id)
    if existing is None:
        return ToolResult(content=f"项目不存在: {project_id}", is_error=True)
    if not _can_manage_project(ctx, existing):
        return ToolResult(content="无权删除该项目：仅创建者或管理员可以操作", is_error=True)
    await store.delete_project(project_id)
    return ToolResult(
        content=f"已删除项目 `{project_id}`（{existing.get('name')}）；项目会话保留并解除归属，工作区文件不会自动删除。"
    )


async def switch_project(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    store = ctx.session_store
    if store is None:
        return ToolResult(content="会话存储未启用", is_error=True)
    project_id = str(args.get("project_id") or "").strip()
    if project_id.lower() in {"", "none", "off", "clear", "无"}:
        if not ctx.session_id:
            return ToolResult(content="当前会话不可用", is_error=True)
        await store.set_session_project(str(ctx.session_id), "")
        return ToolResult(content="已解除当前会话的项目绑定；下一轮对话起使用默认工作区。")
    project = await store.get_project(project_id)
    if project is None:
        return ToolResult(content=f"项目不存在: {project_id}", is_error=True)
    if not _project_visible(ctx, project):
        return ToolResult(content="无权切换到该项目", is_error=True)
    if not ctx.session_id:
        return ToolResult(content="当前会话不可用", is_error=True)
    await store.set_session_project(str(ctx.session_id), project_id)
    return ToolResult(
        content=(
            f"已将当前会话切换到项目：\n{_project_line(ctx, project)}\n"
            "下一轮对话起将使用该项目的工作目录、项目指令和默认模型。"
        )
    )


async def list_project_sessions(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    store = ctx.session_store
    if store is None:
        return ToolResult(content="会话存储未启用", is_error=True)
    project_id = str(args.get("project_id") or "").strip()
    if not project_id:
        session = await store.get_session(str(ctx.session_id)) if ctx.session_id else None
        project_id = str((session or {}).get("project_id") or "")
    if not project_id:
        return ToolResult(content="当前会话未绑定项目；请提供 project_id", is_error=True)
    project = await store.get_project(project_id)
    if project is None:
        return ToolResult(content=f"项目不存在: {project_id}", is_error=True)
    if not _project_visible(ctx, project):
        return ToolResult(content="无权查看该项目会话", is_error=True)
    sessions = await store.list_sessions_for_project(project_id)
    if not sessions:
        return ToolResult(content=f"项目 `{project.get('name')}` 还没有会话")
    lines = [f"项目 `{project.get('name')}` 的会话（{len(sessions)}）："]
    for session in sessions[:50]:
        lines.append(
            f"- `{session.get('id')}` {session.get('title') or session.get('umo') or ''} · "
            f"{session.get('message_count') or 0} 条消息"
        )
    return ToolResult(content="\n".join(lines))


def build_project_tools() -> list[FunctionTool]:
    return [
        FunctionTool(
            name="list_projects",
            description=(
                "List Chat Projects visible to the current actor. Administrators see all projects; "
                "regular users see their own projects and shared projects."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Optional search keyword"},
                    "limit": {"type": "integer", "default": 30, "minimum": 1, "maximum": 100},
                },
            },
            fn=list_projects,
        ),
        FunctionTool(
            name="create_project",
            description=(
                "Create a Chat Project. Agent-created projects are always placed inside the "
                "reserved workspace directory configured by projects.agent_workspace_root; callers "
                "cannot specify an arbitrary path. To use a directory outside the reserved root, "
                "an administrator must create/edit the project in the Web UI."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Project name"},
                    "description": {"type": "string"},
                    "system_prompt": {
                        "type": "string",
                        "description": "Project instructions appended to system prompt",
                    },
                    "model_id": {"type": "string", "description": "Optional default model ID"},
                },
                "required": ["name"],
            },
            fn=create_project,
        ),
        FunctionTool(
            name="update_project",
            description=(
                "Update project metadata/instructions/model. Only creator or administrator can "
                "update. Workspace path cannot be changed by Agent tools."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "project_id": {"type": "string"},
                    "name": {"type": "string"},
                    "description": {"type": "string"},
                    "system_prompt": {"type": "string"},
                    "model_id": {"type": "string"},
                },
                "required": ["project_id"],
            },
            fn=update_project,
        ),
        FunctionTool(
            name="delete_project",
            description=(
                "Delete a project (sessions are kept and detached; files remain on disk). Only "
                "creator or administrator can delete."
            ),
            parameters={
                "type": "object",
                "properties": {"project_id": {"type": "string"}},
                "required": ["project_id"],
            },
            fn=delete_project,
        ),
        FunctionTool(
            name="switch_project",
            description=(
                "Bind or unbind a project for the current conversation. From the next turn the "
                "Agent uses the project's workspace, instructions and default model. Pass "
                "project_id='' or 'none' to clear the binding."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "project_id": {
                        "type": "string",
                        "description": "Project ID to switch to, or empty/none to unbind",
                    }
                },
                "required": ["project_id"],
            },
            fn=switch_project,
        ),
        FunctionTool(
            name="list_project_sessions",
            description="List sessions belonging to a project (defaults to current session's project).",
            parameters={
                "type": "object",
                "properties": {"project_id": {"type": "string"}},
            },
            fn=list_project_sessions,
        ),
    ]
