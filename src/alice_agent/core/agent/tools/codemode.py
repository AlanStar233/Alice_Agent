"""Codemode sandbox (restricted async Python subset) and tool discovery."""

from __future__ import annotations

import ast
import asyncio
import base64
import json
import textwrap
import time
from typing import Any

from alice_agent.core.agent.tools.base import FunctionTool, ToolContext, ToolResult
from alice_agent.core.events.models import Image

_BANNED_NAMES = {
    "open",
    "eval",
    "exec",
    "compile",
    "__import__",
    "globals",
    "locals",
    "vars",
    "getattr",
    "setattr",
    "delattr",
    "input",
    "breakpoint",
    "help",
    "exit",
    "quit",
}


class _SandboxValidator(ast.NodeVisitor):
    def visit_Import(self, node: ast.Import) -> None:
        raise ValueError("codemode 中不允许 import")

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        raise ValueError("codemode 中不允许 import")

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        raise ValueError("codemode 中不允许定义 class")

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr.startswith("_"):
            raise ValueError(f"不允许访问私有属性: {node.attr}")
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if node.id.startswith("__") or node.id in _BANNED_NAMES:
            raise ValueError(f"不允许使用名称: {node.id}")

    def visit_Global(self, node: ast.Global) -> None:
        raise ValueError("codemode 中不允许 global")

    def visit_Nonlocal(self, node: ast.Nonlocal) -> None:
        raise ValueError("codemode 中不允许 nonlocal")


def _safe_builtins() -> dict[str, Any]:
    allowed = {
        "len",
        "str",
        "int",
        "float",
        "bool",
        "list",
        "dict",
        "tuple",
        "set",
        "range",
        "min",
        "max",
        "sum",
        "any",
        "all",
        "enumerate",
        "zip",
        "sorted",
        "reversed",
        "abs",
        "round",
        "isinstance",
        "type",
        "Exception",
        "RuntimeError",
        "ValueError",
        "KeyError",
        "IndexError",
    }
    import builtins

    return {name: getattr(builtins, name) for name in allowed}


class ToolsProxy:
    def __init__(self, manager: Any, ctx: ToolContext) -> None:
        self._manager = manager
        self._ctx = ctx
        self._by_name: dict[str, str] = {}
        for tool in manager.all_tools(ctx):
            self._by_name[tool.name] = tool.name
            normalized = tool.name.replace("-", "_").replace(".", "_")
            self._by_name.setdefault(normalized, tool.name)

    def _resolve(self, name: str) -> str:
        if name in self._by_name:
            return self._by_name[name]
        normalized = name.replace("-", "_").replace(".", "_")
        if normalized in self._by_name:
            return self._by_name[normalized]
        raise KeyError(f"未知工具: {name}")

    async def call(self, name: str, args: dict[str, Any] | None = None) -> Any:
        tool_name = self._resolve(name)
        if tool_name == "codemode":
            raise RuntimeError("codemode 不能递归调用自身")
        result = await self._manager.execute(tool_name, args or {}, self._ctx)
        if result.is_error:
            raise RuntimeError(result.content)
        text = result.content or ""
        try:
            return json.loads(text)
        except Exception:
            return text

    def __getitem__(self, name: str) -> Any:
        async def _call(args: dict[str, Any] | None = None) -> Any:
            return await self.call(name, args)

        self._resolve(name)
        return _call

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        return self[name]


def _extract_data_url(data_url: str) -> tuple[str, str]:
    raw = str(data_url or "").strip()
    if not raw.startswith("data:") or ";base64," not in raw:
        raise ValueError("image() 需要 data:image/...;base64,... 数据")
    header, payload = raw.split(",", 1)
    mime = header[5:].split(";", 1)[0] or "image/png"
    if not mime.startswith("image/"):
        raise ValueError("image() 只支持图片")
    base64.b64decode(payload, validate=True)
    return payload, mime


async def run_codemode(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from alice_agent.core.agent.tools.manager import ToolManager

    tool_manager = getattr(ctx, "_alice_tool_manager", None)
    if not isinstance(tool_manager, ToolManager):
        return ToolResult(content="codemode 运行环境缺少 ToolManager", is_error=True)
    code = str(args.get("code") or "").strip()
    if not code:
        return ToolResult(content="code 必填（Python async 脚本体）", is_error=True)
    max_output_chars = max(500, min(int(args.get("max_output_chars") or 10000), 50000))
    try:
        timeout_ms = max(100, min(int(args.get("timeout_ms") or 60000), 300000))
    except (TypeError, ValueError):
        timeout_ms = 60000
    wrapped = "async def __alice_codemode__():\n" + textwrap.indent(code, "    ") + "\n"
    try:
        tree = ast.parse(wrapped, filename="<codemode>", mode="exec")
        _SandboxValidator().visit(tree)
    except (SyntaxError, ValueError) as exc:
        return ToolResult(content=f"codemode 脚本校验失败: {exc}", is_error=True)

    output_parts: list[str] = []
    console_lines: list[str] = []
    images: list[Image] = []

    def text_output(value: Any) -> None:
        if isinstance(value, str):
            output_parts.append(value)
        else:
            output_parts.append(json.dumps(value, ensure_ascii=False, default=str))

    def image_output(value: Any) -> None:
        if isinstance(value, dict) and value.get("type") == "image":
            data = str(value.get("data") or "")
            mime = str(value.get("mimeType") or value.get("mime_type") or "image/png")
            raw = f"data:{mime};base64,{data}"
        else:
            raw = str(value or "")
        b64, mime = _extract_data_url(raw)
        images.append(Image(base64=b64, mime_type=mime))

    def console_print(*items: Any) -> None:
        console_lines.append(" ".join(str(item) for item in items))

    def search_tools_fn(query: str, options: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        options = options or {}
        return tool_manager.search_tools(
            ctx,
            str(query or ""),
            limit=int(options.get("limit") or 8),
            namespace=str(options.get("namespace") or "") or None,
        )

    def describe_tool_fn(name: str) -> dict[str, Any] | None:
        return tool_manager.describe_tool(ctx, name)

    all_tools_list = [
        {"name": tool.name, "description": tool.description} for tool in tool_manager.all_tools(ctx)
    ]

    namespace: dict[str, Any] = {
        "__builtins__": _safe_builtins(),
        "tools": ToolsProxy(tool_manager, ctx),
        "text": text_output,
        "image": image_output,
        "print": console_print,
        "gather": asyncio.gather,
        "json": json,
        "loads": json.loads,
        "dumps": json.dumps,
        "searchTools": search_tools_fn,
        "describeTool": describe_tool_fn,
        "ALL_TOOLS": all_tools_list,
    }
    started = time.monotonic()
    try:
        exec(compile(tree, "<codemode>", "exec"), namespace, namespace)
        result_value = await asyncio.wait_for(
            namespace["__alice_codemode__"](), timeout=timeout_ms / 1000.0
        )
        if result_value is not None:
            text_output(result_value)
        elapsed = round((time.monotonic() - started) * 1000, 1)
        body_parts = [f"Script completed in {elapsed} ms"]
        if output_parts:
            body_parts.append("\n".join(output_parts))
        if console_lines:
            body_parts.append(
                "<console_output>\n" + "\n".join(console_lines) + "\n</console_output>"
            )
        if not output_parts and not console_lines:
            body_parts.append("(no output)")
        content = "\n\n".join(body_parts)
        if len(content) > max_output_chars:
            head = content[: max_output_chars // 2]
            tail = content[-(max_output_chars // 2) :]
            content = f"{head}\n...[codemode output truncated]...\n{tail}"
        return ToolResult(content=content, images=images)
    except TimeoutError:
        return ToolResult(
            content=f"Script failed: codemode 执行超时（{timeout_ms}ms）",
            is_error=True,
            images=images,
        )
    except Exception as exc:  # noqa: BLE001
        partial = "\n\n".join(output_parts)
        content = f"Script failed: {exc}"
        if partial:
            content += f"\n\nPartial output:\n{partial}"
        return ToolResult(content=content, is_error=True, images=images)


async def search_tools_tool(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    tool_manager = getattr(ctx, "_alice_tool_manager", None)
    if tool_manager is None:
        return ToolResult(content="工具管理器不可用", is_error=True)
    query = str(args.get("query") or "").strip()
    if not query:
        return ToolResult(content="query 必填", is_error=True)
    limit = max(1, min(int(args.get("limit") or 8), 30))
    namespace_filter = str(args.get("namespace") or "").strip() or None
    results = tool_manager.search_tools(ctx, query, limit=limit, namespace=namespace_filter)
    if not results:
        return ToolResult(content=f"没有找到匹配的工具: {query}")
    activated = set(ctx.event.get_extra("activated_tools", set()) or set()) if ctx.event else set()
    lines = [f"找到 {len(results)} 个工具（已加入本轮可直接调用列表）："]
    for row in results:
        activated.add(str(row["name"]))
        desc = " ".join(str(row.get("description") or "").split())
        if len(desc) > 140:
            desc = desc[:137] + "…"
        lines.append(f"- `{row['name']}` — {desc}")
    if ctx.event is not None:
        ctx.event.set_extra("activated_tools", activated)
    return ToolResult(content="\n".join(lines))


def build_codemode_tools() -> list[FunctionTool]:
    return [
        FunctionTool(
            name="codemode",
            description=(
                "Run a restricted Python async script that can call any configured tool via "
                "`await tools.<tool_name>(args)`. Tool names normalize '-' to '_'. Use text(value) "
                "to return output, image(data_url) for images, print() for console output, "
                "gather(*awaitables) for parallel calls, and searchTools(query, {'limit': 8}) / "
                "describeTool(name) / ALL_TOOLS to inspect tools. Helpful for filtering large MCP "
                "results before seeing them or running multiple tools in parallel. Only script output "
                "is returned."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "code": {
                        "type": "string",
                        "description": "Python async script body (top-level await/return allowed)",
                    },
                    "timeout_ms": {"type": "integer", "default": 60000, "minimum": 100},
                    "max_output_chars": {"type": "integer", "default": 10000, "minimum": 500},
                },
                "required": ["code"],
            },
            fn=run_codemode,
        ),
        FunctionTool(
            name="search_tools",
            description=(
                "Search available tools by name/description and activate matched deferred MCP tools "
                "for this turn so they become directly callable. Use before calling an MCP tool when "
                "MCP exposure is deferred."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search keywords"},
                    "namespace": {"type": "string", "description": "Optional MCP server namespace"},
                    "limit": {"type": "integer", "default": 8, "minimum": 1, "maximum": 30},
                },
                "required": ["query"],
            },
            fn=search_tools_tool,
        ),
    ]
