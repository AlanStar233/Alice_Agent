"""Tool manager: registry, permissions, timeout, output truncation, MCP bridging."""

from __future__ import annotations

import asyncio
import fnmatch
import json
import logging
import re
import uuid
from pathlib import Path
from typing import Any

from alice_agent.core.agent.tools.admin_file_tools import build_admin_file_tools
from alice_agent.core.agent.tools.base import Tool, ToolContext, ToolResult
from alice_agent.core.agent.tools.builtin import build_builtin_tools
from alice_agent.core.agent.tools.codemode import build_codemode_tools
from alice_agent.core.agent.tools.cron_tools import build_cron_tools
from alice_agent.core.agent.tools.knowledge_tools import build_knowledge_tools
from alice_agent.core.agent.tools.memory_tools import build_memory_tools
from alice_agent.core.agent.tools.project_tools import build_project_tools
from alice_agent.core.agent.tools.subagent_tools import build_subagent_tools

logger = logging.getLogger(__name__)
_MAX_RESULT_CHARS = 8_000


class ToolManager:
    def __init__(
        self,
        config_manager: Any,
        *,
        mcp_manager: Any = None,
    ) -> None:
        self.config_manager = config_manager
        self.mcp_manager = mcp_manager
        self._builtins: dict[str, Tool] = {
            tool.name: tool
            for tool in [
                *build_builtin_tools(),
                *build_memory_tools(),
                *build_codemode_tools(),
                *build_cron_tools(),
                *build_knowledge_tools(),
                *build_project_tools(),
                *build_subagent_tools(),
                *build_admin_file_tools(),
            ]
        }
        self.temp_dir = Path(config_manager.data_dir) / "temp" / "tool_results"
        self._before_hooks: list[Any] = []
        self._after_hooks: list[Any] = []
        self._plugin_before_hooks: list[Any] = []
        self._plugin_after_hooks: list[Any] = []
        self.plugin_manager: Any = None
        self.register_before_hook(self._policy_before_hook)

    # ---- permissions ---------------------------------------------------
    def _tools_config(self, ctx: ToolContext | None = None) -> dict[str, Any]:
        config_manager = (ctx.config_manager if ctx is not None else None) or self.config_manager
        if config_manager is None:
            return {}
        bot_id = ""
        if ctx is not None and ctx.event is not None:
            try:
                bot_id = str(ctx.event.get_platform_id() or "")
            except Exception:
                bot_id = ""
        if bot_id and hasattr(config_manager, "get_section_config"):
            try:
                return config_manager.get_section_config("tools", bot_id)
            except Exception:
                pass
        return config_manager.get("tools", {}) or {}

    def _permission(self, name: str, ctx: ToolContext | None = None) -> bool:
        config = self._tools_config(ctx)
        allow = [str(p) for p in (config.get("allow") or [])]
        deny = [str(p) for p in (config.get("deny") or [])]
        if any(fnmatch.fnmatch(name, pattern) for pattern in deny):
            return False
        if allow and not any(fnmatch.fnmatch(name, pattern) for pattern in allow):
            return False
        event = ctx.event if ctx is not None else None
        if event is not None:
            get_extra = getattr(event, "get_extra", None)

            def extra(key: str, default: Any = None) -> Any:
                if callable(get_extra):
                    try:
                        return get_extra(key, default)
                    except Exception:
                        return default
                return default

            if extra("subagent_run") and name in {
                "delegate_to_subagent",
                "remember_memory",
                "forget_memory",
                "set_chat_alias",
            }:
                return False
            extra_allow = [str(p) for p in (extra("subagent_tool_allow") or []) if str(p).strip()]
            extra_deny = [str(p) for p in (extra("subagent_tool_deny") or []) if str(p).strip()]
            if any(fnmatch.fnmatch(name, pattern) for pattern in extra_deny):
                return False
            if extra_allow and not any(fnmatch.fnmatch(name, pattern) for pattern in extra_allow):
                return False
        return True

    # ---- discovery -----------------------------------------------------
    def _mcp_exposure(self, ctx: ToolContext | None = None) -> str:
        cfg = self._tools_config(ctx)
        return str(cfg.get("mcp_exposure") or "deferred").lower()

    def all_tools(self, ctx: ToolContext | None = None) -> list[Tool]:
        """All permitted tools, including deferred MCP tools."""
        tools: list[Tool] = [
            tool for tool in self._builtins.values() if self._permission(tool.name, ctx)
        ]
        if self.plugin_manager is not None:
            for tool in self.plugin_manager.build_tools():
                if self._permission(tool.name, ctx):
                    tools.append(tool)
        if self.mcp_manager is not None:
            for mcp_tool in self.mcp_manager.build_tools():
                if self._permission(mcp_tool.name, ctx):
                    tools.append(mcp_tool)
        return tools

    def list_tools(self, ctx: ToolContext | None = None) -> list[Tool]:
        tools: list[Tool] = [
            tool for tool in self._builtins.values() if self._permission(tool.name, ctx)
        ]
        if self.mcp_manager is not None:
            activated: set[str] = set()
            if ctx is not None and ctx.event is not None:
                activated = set(ctx.event.get_extra("activated_tools", set()) or set())
            direct = self._mcp_exposure(ctx) == "direct"
            for mcp_tool in self.mcp_manager.build_tools():
                if not self._permission(mcp_tool.name, ctx):
                    continue
                if direct or mcp_tool.name in activated:
                    tools.append(mcp_tool)
        return tools

    def openai_tools(self, ctx: ToolContext | None = None) -> list[dict[str, Any]]:
        return [tool.openai_schema() for tool in self.list_tools(ctx)]

    def list_tool_entries(self, ctx: ToolContext | None = None) -> list[dict[str, Any]]:
        """Return all known tools with permission/availability metadata for the UI."""
        entries: list[dict[str, Any]] = []
        for tool in self._builtins.values():
            entries.append(
                {
                    "name": tool.name,
                    "description": tool.description,
                    "source": "builtin",
                    "available": self._permission(tool.name, ctx),
                    "reason": ""
                    if self._permission(tool.name, ctx)
                    else "被 tools.allow/deny 权限规则禁用",
                    "parameters": tool.parameters,
                }
            )
        if self.plugin_manager is not None:
            for tool in self.plugin_manager.build_tools():
                allowed = self._permission(tool.name, ctx)
                entries.append(
                    {
                        "name": tool.name,
                        "description": tool.description,
                        "source": "plugin",
                        "available": allowed,
                        "reason": "" if allowed else "被 tools.allow/deny 权限规则禁用",
                        "parameters": tool.parameters,
                    }
                )
        if self.mcp_manager is not None:
            for tool in self.mcp_manager.build_tools():
                allowed = self._permission(tool.name, ctx)
                entries.append(
                    {
                        "name": tool.name,
                        "description": tool.description,
                        "source": "mcp",
                        "server_id": getattr(getattr(tool, "spec", None), "server_id", ""),
                        "available": allowed,
                        "reason": "" if allowed else "被 tools.allow/deny 权限规则禁用",
                        "parameters": tool.parameters,
                    }
                )
        return entries

    def describe_tools(self, ctx: ToolContext | None = None) -> str:
        lines = []
        for tool in self.list_tools(ctx):
            snippet = " ".join(tool.description.split())
            if len(snippet) > 140:
                snippet = snippet[:137] + "…"
            lines.append(f"- {tool.name}: {snippet}")
        if self.mcp_manager is not None and self._mcp_exposure(ctx) != "direct":
            namespaces: dict[str, int] = {}
            for tool in self.all_tools(ctx):
                spec = getattr(tool, "spec", None)
                if spec is not None and self._permission(tool.name, ctx):
                    namespaces[str(spec.server_id)] = namespaces.get(str(spec.server_id), 0) + 1
            if namespaces:
                summary = ", ".join(f"{k}({v})" for k, v in sorted(namespaces.items()))
                lines.append(
                    "MCP tools are deferred to save context: use search_tools to discover and "
                    f"activate them, or call them via codemode. Namespaces: {summary}"
                )
        return "\n".join(lines)

    def search_tools(
        self,
        ctx: ToolContext | None,
        query: str,
        *,
        limit: int = 8,
        namespace: str | None = None,
    ) -> list[dict[str, Any]]:
        terms = [t for t in re.split(r"\s+", query.lower().strip()) if t]
        if not terms:
            return []
        rows: list[tuple[float, dict[str, Any]]] = []
        for tool in self.all_tools(ctx):
            spec = getattr(tool, "spec", None)
            server_id = str(getattr(spec, "server_id", "") or "")
            if namespace and namespace.lower() not in {
                server_id.lower(),
                f"mcp__{server_id}".lower(),
                f"mcp__{server_id}__".lower(),
            }:
                continue
            name = tool.name.lower()
            description = str(tool.description or "")
            haystack = f"{name} {description.lower()} {server_id.lower()}"
            score = 0.0
            for term in terms:
                if term in name:
                    score += 6.0
                if term in description.lower():
                    score += 2.0
                if term in haystack:
                    score += 0.5
            if score <= 0 and len(terms) == 1 and terms[0] in {"tools", "all", "*"}:
                score = 0.1
            if score <= 0:
                continue
            rows.append(
                (
                    score,
                    {
                        "name": tool.name,
                        "description": description,
                        "source": "mcp" if spec is not None else "builtin",
                        "namespace": server_id,
                    },
                )
            )
        rows.sort(key=lambda item: (-item[0], item[1]["name"]))
        return [row for _, row in rows[: max(1, min(limit, 30))]]

    def describe_tool(self, ctx: ToolContext | None, name: str) -> dict[str, Any] | None:
        for tool in self.all_tools(ctx):
            if tool.name == name or tool.name.replace("-", "_") == name.replace("-", "_"):
                return {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.parameters,
                }
        return None

    # ---- hooks / policy ------------------------------------------------
    def register_before_hook(self, hook: Any) -> None:
        self._before_hooks.append(hook)

    def register_after_hook(self, hook: Any) -> None:
        self._after_hooks.append(hook)

    def set_plugin_hooks(self, before: list[Any], after: list[Any]) -> None:
        self._plugin_before_hooks = list(before)
        self._plugin_after_hooks = list(after)

    @staticmethod
    def _path_protected(raw_path: str, patterns: list[str], workspace: Path) -> bool:
        if not raw_path or raw_path.startswith(("http://", "https://", "data:")):
            return False
        path = Path(raw_path).expanduser()
        try:
            if not path.is_absolute():
                path = workspace / path
            rel = path.resolve().relative_to(workspace.resolve()).as_posix()
        except Exception:
            rel = str(raw_path).replace("\\", "/").lstrip("./")
        for pattern in patterns:
            pat = str(pattern).strip()
            if not pat:
                continue
            if pat.endswith("/**"):
                prefix = pat[:-3].rstrip("/")
                if rel == prefix or rel.startswith(prefix + "/"):
                    return True
            if fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(Path(rel).name, pat):
                return True
        return False

    async def _policy_before_hook(
        self, ctx: ToolContext, name: str, args: dict[str, Any]
    ) -> ToolResult | None:
        cfg = self._tools_config(ctx)
        protected = [str(p) for p in (cfg.get("protected_paths") or [])]
        if protected and name in {
            "read_file",
            "list_dir",
            "search_text",
            "attach_file",
            "attach_image",
            "write_file",
            "edit_file",
        }:
            workspace = Path(ctx.workspace).resolve()
            for key in ("path", "source"):
                raw = str(args.get(key) or "")
                if raw and self._path_protected(raw, protected, workspace):
                    return ToolResult(
                        content=f"路径受保护，禁止访问: {raw}",
                        is_error=True,
                        metadata={"tool": name, "blocked": "protected_path"},
                    )
        require = [str(p) for p in (cfg.get("require_approval") or []) if str(p).strip()]
        if require and any(fnmatch.fnmatch(name, pattern) for pattern in require):
            umo = ""
            if ctx.event is not None:
                umo = str(getattr(ctx.event, "unified_msg_origin", "") or "")
            approved: list[str] = []
            if ctx.session_store is not None and umo:
                raw = await ctx.session_store.get_kv(f"tool_approvals:{umo}", [])
                if isinstance(raw, list):
                    approved = [str(item) for item in raw]
            if not any(fnmatch.fnmatch(name, pattern) for pattern in approved):
                return ToolResult(
                    content=(
                        f"工具 `{name}` 需要管理员审批：请先在当前会话发送 `/allow {name}` 授权后再试。"
                    ),
                    is_error=True,
                    metadata={"tool": name, "blocked": "approval_required"},
                )
        return None

    async def _run_before_hooks(
        self, ctx: ToolContext, name: str, args: dict[str, Any]
    ) -> tuple[ToolResult | None, dict[str, Any]]:
        current = dict(args)
        for hook in list(self._before_hooks) + list(self._plugin_before_hooks):
            outcome = await hook(ctx, name, current)
            if isinstance(outcome, ToolResult):
                await self._record_blocked(ctx, name, outcome)
                return outcome, current
            if isinstance(outcome, dict):
                current = outcome
        return None, current

    async def _run_after_hooks(
        self, ctx: ToolContext, name: str, args: dict[str, Any], result: ToolResult
    ) -> ToolResult:
        current = result
        for hook in list(self._after_hooks) + list(self._plugin_after_hooks):
            try:
                outcome = await hook(ctx, name, args, current)
            except Exception:
                logger.exception("Tool after-hook failed for %s", name)
                continue
            if isinstance(outcome, ToolResult):
                current = outcome
        return current

    async def _record_blocked(self, ctx: ToolContext, name: str, result: ToolResult) -> None:
        if ctx.session_store is None or ctx.event is None:
            return
        trace_id = str(getattr(ctx.event, "trace_id", "") or "")
        if not trace_id:
            return
        try:
            await ctx.session_store.record_trace(
                trace_id,
                "tool_blocked",
                {
                    "tool": name,
                    "reason": result.metadata.get("blocked", "blocked"),
                    "message": result.content[:300],
                },
            )
        except Exception:
            pass

    # ---- execution -----------------------------------------------------
    def _agent_config_for(self, ctx: ToolContext | None) -> dict[str, Any]:
        config_manager = (ctx.config_manager if ctx is not None else None) or self.config_manager
        if config_manager is None:
            return {}
        bot_id = ""
        event = ctx.event if ctx is not None else None
        if event is not None:
            try:
                bot_id = str(event.get_platform_id() or "")
            except Exception:
                bot_id = ""
        profile_id = ""
        if event is not None:
            try:
                profile_id = str(event.get_extra("config_profile_id") or "")
            except Exception:
                profile_id = ""
        if bot_id and hasattr(config_manager, "get_agent_config"):
            try:
                try:
                    return config_manager.get_agent_config(bot_id, profile_id or None)
                except TypeError:
                    return config_manager.get_agent_config(bot_id)
            except Exception:
                pass
        return config_manager.get("agent", {}) or {}

    async def execute(self, name: str, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        tool = next((t for t in self.all_tools(ctx) if t.name == name), None)
        if tool is None:
            return ToolResult(
                content=f"工具不可用或未授权: {name}",
                is_error=True,
                metadata={"tool": name, "error": "not_found_or_forbidden"},
            )
        timeout = float(self._agent_config_for(ctx).get("tool_call_timeout", 120) or 120)
        ctx._alice_tool_manager = self  # type: ignore[attr-defined]
        blocked, effective_args = await self._run_before_hooks(ctx, name, args)
        if blocked is not None:
            return blocked
        args = effective_args
        try:
            result = await asyncio.wait_for(tool.run(args, ctx), timeout=timeout)
        except TimeoutError:
            return ToolResult(
                content=f"工具调用超时（{timeout}s）: {name}",
                is_error=True,
                metadata={"tool": name, "error": "timeout"},
            )
        except PermissionError as exc:
            return ToolResult(
                content=f"工具权限拒绝: {exc}",
                is_error=True,
                metadata={"tool": name, "error": "permission_denied"},
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("Tool %s failed", name)
            return ToolResult(
                content=f"工具执行异常: {exc}",
                is_error=True,
                metadata={"tool": name, "error": str(exc)},
            )
        result = await self._run_after_hooks(ctx, name, args, result)
        return self._truncate(result, name, ctx)

    def _truncate(
        self, result: ToolResult, name: str, ctx: ToolContext | None = None
    ) -> ToolResult:
        content = result.content or ""
        max_chars = int(
            self._agent_config_for(ctx).get("tool_result_max_chars", _MAX_RESULT_CHARS) or 0
        )
        if max_chars <= 0 or len(content) <= max_chars:
            return result
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        path = self.temp_dir / f"{name}_{uuid.uuid4().hex[:10]}.txt"
        try:
            path.write_text(content, encoding="utf-8")
        except OSError:
            path = Path()
        head_len = max(1, int(max_chars * 0.625))
        tail_len = max(0, int(max_chars * 0.1875))
        if max_chars >= _MAX_RESULT_CHARS:
            head_len, tail_len = 5_000, 1_500
        head = content[:head_len]
        tail = content[-tail_len:] if tail_len else ""
        note = f"\n...[truncated {len(content) - len(head) - len(tail)} chars"
        if path.name:
            note += f"; full output saved to {path}"
        note += "]...\n"
        result.content = head + note + tail
        result.metadata = {**result.metadata, "truncated": True, "full_output_path": str(path)}
        return result

    # ---- helpers -------------------------------------------------------
    @staticmethod
    def parse_arguments(raw: str | dict[str, Any]) -> dict[str, Any]:
        if isinstance(raw, dict):
            return raw
        if not raw:
            return {}
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"工具参数不是合法 JSON: {exc}") from exc
        if not isinstance(parsed, dict):
            raise ValueError("工具参数必须是 JSON 对象")
        return parsed

    def register_tool(self, tool: Tool) -> None:
        """Register an extra tool (used by future plugin system and tests)."""
        self._builtins[tool.name] = tool
