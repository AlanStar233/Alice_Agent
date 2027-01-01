"""Admin-only workspace write/edit tools with path safety and audit logging."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from alice_agent.core.agent.tools.base import FunctionTool, ToolContext, ToolResult
from alice_agent.core.utils.permissions import actor_key, is_admin_event


def _require_admin(ctx: ToolContext, action: str) -> ToolResult | None:
    if is_admin_event(ctx.event, ctx.config_manager):
        return None
    return ToolResult(
        content=f"权限不足：{action} 需要管理员权限",
        is_error=True,
        metadata={"error": "admin_required"},
    )


def _safe_path(ctx: ToolContext, raw_path: str) -> Path:
    if not raw_path or not raw_path.strip():
        raise PermissionError("path 不能为空")
    workspace = Path(ctx.workspace).resolve()
    candidate = Path(raw_path).expanduser()
    if not candidate.is_absolute():
        candidate = workspace / candidate
    resolved = candidate.resolve()
    if not resolved.is_relative_to(workspace):
        raise PermissionError(f"路径超出工作目录范围: {raw_path}")
    return resolved


async def _audit(ctx: ToolContext, action: str, target: str, detail: dict[str, Any]) -> None:
    store = ctx.session_store
    if store is None or not hasattr(store, "record_audit"):
        return
    try:
        await store.record_audit(
            action,
            target=target,
            detail=detail,
            actor=actor_key(ctx.event) or "agent",
        )
    except Exception:
        pass


async def write_file(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    denied = _require_admin(ctx, "写入文件")
    if denied is not None:
        return denied
    raw_path = str(args.get("path") or "").strip()
    content = str(args.get("content") if args.get("content") is not None else "")
    append = bool(args.get("append", False))
    if len(content.encode("utf-8")) > 2_000_000:
        return ToolResult(content="写入内容过大（最多 2MB）", is_error=True)
    try:
        target = _safe_path(ctx, raw_path)
    except PermissionError as exc:
        return ToolResult(content=str(exc), is_error=True)
    try:
        parent = target.parent.resolve()
        workspace = Path(ctx.workspace).resolve()
        if not parent.is_relative_to(workspace):
            return ToolResult(content="路径超出工作目录范围", is_error=True)
        parent.mkdir(parents=True, exist_ok=True)
        mode = "a" if append else "w"
        with target.open(mode, encoding="utf-8") as fh:
            fh.write(content)
    except OSError as exc:
        return ToolResult(content=f"写入文件失败: {exc}", is_error=True)
    rel = target.relative_to(Path(ctx.workspace).resolve()).as_posix()
    await _audit(
        ctx,
        "agent_write_file",
        rel,
        {"path": rel, "chars": len(content), "append": append},
    )
    return ToolResult(
        content=f"已{'追加' if append else '写入'}文件 `{rel}`（{len(content)} 字符）"
    )


async def edit_file(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    denied = _require_admin(ctx, "编辑文件")
    if denied is not None:
        return denied
    raw_path = str(args.get("path") or "").strip()
    old_text = str(args.get("old_text") if args.get("old_text") is not None else "")
    new_text = str(args.get("new_text") if args.get("new_text") is not None else "")
    replace_all = bool(args.get("replace_all", False))
    if not old_text:
        return ToolResult(content="old_text 不能为空", is_error=True)
    try:
        target = _safe_path(ctx, raw_path)
    except PermissionError as exc:
        return ToolResult(content=str(exc), is_error=True)
    if not target.is_file():
        return ToolResult(content=f"文件不存在: {raw_path}", is_error=True)
    try:
        text = target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return ToolResult(content=f"读取文件失败: {exc}", is_error=True)
    occurrences = text.count(old_text)
    if occurrences == 0:
        return ToolResult(content="未找到要替换的 old_text 内容", is_error=True)
    if occurrences > 1 and not replace_all:
        return ToolResult(
            content=f"old_text 匹配到 {occurrences} 处，请提供更精确的上下文或设置 replace_all=true",
            is_error=True,
        )
    updated = (
        text.replace(old_text, new_text) if replace_all else text.replace(old_text, new_text, 1)
    )
    if len(updated.encode("utf-8")) > 2_000_000:
        return ToolResult(content="编辑后的文件过大（最多 2MB）", is_error=True)
    try:
        target.write_text(updated, encoding="utf-8")
    except OSError as exc:
        return ToolResult(content=f"写入文件失败: {exc}", is_error=True)
    rel = target.relative_to(Path(ctx.workspace).resolve()).as_posix()
    replaced = occurrences if replace_all else 1
    await _audit(
        ctx,
        "agent_edit_file",
        rel,
        {"path": rel, "replaced": replaced, "chars": len(updated)},
    )
    return ToolResult(content=f"已编辑文件 `{rel}`（替换 {replaced} 处，{len(updated)} 字符）")


def build_admin_file_tools() -> list[FunctionTool]:
    return [
        FunctionTool(
            name="write_file",
            description=(
                "ADMIN ONLY: create or overwrite a UTF-8 text file inside the current workspace "
                "(optionally append). Paths outside the workspace and protected paths are blocked. "
                "Use for admin-authorized file generation/editing only."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Workspace-relative file path"},
                    "content": {"type": "string", "description": "Text content to write"},
                    "append": {"type": "boolean", "default": False},
                },
                "required": ["path", "content"],
            },
            fn=write_file,
        ),
        FunctionTool(
            name="edit_file",
            description=(
                "ADMIN ONLY: replace an exact text snippet in a UTF-8 file inside the workspace. "
                "By default old_text must match uniquely; set replace_all=true to replace all "
                "occurrences. Protected paths and paths outside the workspace are blocked."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Workspace-relative file path"},
                    "old_text": {"type": "string"},
                    "new_text": {"type": "string"},
                    "replace_all": {"type": "boolean", "default": False},
                },
                "required": ["path", "old_text", "new_text"],
            },
            fn=edit_file,
        ),
    ]
