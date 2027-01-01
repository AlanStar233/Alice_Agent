"""MCP manager: persistent stdio / Streamable-HTTP clients exposed as Tools."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from contextlib import AsyncExitStack, suppress
from dataclasses import dataclass, field
from typing import Any

from alice_agent.core.agent.tools.base import Tool, ToolContext, ToolResult
from alice_agent.core.events.models import Image

logger = logging.getLogger(__name__)


@dataclass
class McpToolSpec:
    server_id: str
    name: str
    description: str
    input_schema: dict[str, Any] = field(default_factory=dict)

    @property
    def full_name(self) -> str:
        return f"mcp__{self.server_id}__{self.name}"


class McpTool(Tool):
    def __init__(self, manager: McpManager, spec: McpToolSpec) -> None:
        self.manager = manager
        self.spec = spec
        self.name = spec.full_name
        self.description = spec.description or f"MCP tool {spec.name} from {spec.server_id}"
        self.parameters = spec.input_schema or {"type": "object", "properties": {}}

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        return await self.manager.call_tool(self.spec.server_id, self.spec.name, args)


class McpServerWorker:
    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config
        self.server_id = str(config.get("id") or "").strip()
        transport = str(config.get("transport") or "stdio").strip().lower().replace("-", "_")
        if transport == "streamablehttp":
            transport = "streamable_http"
        self.transport = transport
        self.timeout = float(config.get("timeout") or 30)
        self.state = "stopped"
        self.error = ""
        self.tools: list[McpToolSpec] = []
        self._ready = asyncio.Event()
        self._queue: asyncio.Queue[tuple[str, dict[str, Any], asyncio.Future[Any]] | None] = (
            asyncio.Queue()
        )
        self._task: asyncio.Task[Any] | None = None
        self._stopped = False

    # ---- lifecycle -----------------------------------------------------
    def start(self) -> None:
        if self._task is None:
            self._stopped = False
            self._task = asyncio.create_task(self._run(), name=f"mcp_{self.server_id}")

    async def stop(self) -> None:
        self._stopped = True
        self._ready.clear()
        if self._task is not None:
            with suppress(Exception):
                self._queue.put_nowait(None)
            self._task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await self._task
            self._task = None
        self.state = "stopped"

    async def wait_ready(self, timeout: float = 8.0) -> bool:
        try:
            await asyncio.wait_for(self._ready.wait(), timeout=timeout)
            return True
        except TimeoutError:
            return False

    # ---- connection loop ----------------------------------------------
    async def _run(self) -> None:
        backoff = 1.0
        while not self._stopped:
            self.state = "connecting"
            self.error = ""
            try:
                async with AsyncExitStack() as stack:
                    session = await self._open_session(stack)
                    await session.initialize()
                    result = await session.list_tools()
                    self.tools = [
                        McpToolSpec(
                            server_id=self.server_id,
                            name=tool.name,
                            description=tool.description or "",
                            input_schema=_to_schema(tool.inputSchema),
                        )
                        for tool in (result.tools or [])
                    ]
                    self.state = "ready"
                    self._ready.set()
                    backoff = 1.0
                    logger.info("MCP 服务 %s 已就绪（%d 个工具）", self.server_id, len(self.tools))
                    await self._serve(session)
                    return
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                message = _format_mcp_error(exc)
                self.state = "error"
                self.error = message
                self._ready.clear()
                logger.warning(
                    "MCP 服务 %s 暂不可用，%.0fs 后重试: %s",
                    self.server_id,
                    backoff,
                    message,
                )
                self._fail_pending(message)
                if self._stopped:
                    return
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30.0)

    async def _open_session(self, stack: AsyncExitStack) -> Any:
        from mcp import ClientSession, StdioServerParameters

        if self.transport == "stdio":
            from mcp.client.stdio import stdio_client

            command = str(self.config.get("command") or "")
            if not command:
                raise ValueError("MCP stdio transport requires command")
            env = {
                **os.environ,
                **{str(k): str(v) for k, v in (self.config.get("env") or {}).items()},
            }
            params = StdioServerParameters(
                command=command,
                args=[str(a) for a in (self.config.get("args") or [])],
                env=env,
            )
            read, write = await stack.enter_async_context(stdio_client(params))
            return await stack.enter_async_context(ClientSession(read, write))
        if self.transport in ("streamable_http", "http"):
            from mcp.client.streamable_http import streamablehttp_client

            url = str(self.config.get("url") or "")
            if not url:
                raise ValueError("MCP HTTP transport requires url")
            headers = {str(k): str(v) for k, v in (self.config.get("headers") or {}).items()}
            read, write, _ = await stack.enter_async_context(
                streamablehttp_client(url, headers=headers or None, timeout=self.timeout)
            )
            return await stack.enter_async_context(ClientSession(read, write))
        if self.transport == "sse":
            from mcp.client.sse import sse_client

            url = str(self.config.get("url") or "")
            if not url:
                raise ValueError("MCP SSE transport requires url")
            headers = {str(k): str(v) for k, v in (self.config.get("headers") or {}).items()}
            read, write = await stack.enter_async_context(
                sse_client(url, headers=headers or None, timeout=self.timeout)
            )
            return await stack.enter_async_context(ClientSession(read, write))
        raise ValueError(f"Unsupported MCP transport: {self.transport}")

    async def _serve(self, session: Any) -> None:
        while not self._stopped:
            item = await self._queue.get()
            if item is None:
                return
            tool_name, args, future = item
            if future.done():
                continue
            try:
                result = await asyncio.wait_for(
                    session.call_tool(tool_name, arguments=args), timeout=self.timeout
                )
                if not future.done():
                    future.set_result(result)
            except Exception as exc:  # noqa: BLE001
                if not future.done():
                    future.set_exception(exc)

    def _fail_pending(self, message: str) -> None:
        while not self._queue.empty():
            item = self._queue.get_nowait()
            if item is None:
                continue
            _, _, future = item
            if not future.done():
                future.set_exception(
                    RuntimeError(f"MCP server {self.server_id} unavailable: {message}")
                )

    async def call_tool(self, tool_name: str, args: dict[str, Any]) -> Any:
        if not self._ready.is_set():
            raise RuntimeError(
                f"MCP server {self.server_id} is not ready ({self.error or self.state})"
            )
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        await self._queue.put((tool_name, args, future))
        return await asyncio.wait_for(future, timeout=self.timeout + 5)

    def status(self) -> dict[str, Any]:
        return {
            "id": self.server_id,
            "name": str(self.config.get("name") or self.server_id),
            "enabled": bool(self.config.get("enabled", True)),
            "transport": self.transport,
            "state": self.state,
            "error": self.error,
            "tools": [
                {
                    "name": t.name,
                    "description": t.description,
                    "full_name": t.full_name,
                    "parameters": t.input_schema,
                }
                for t in self.tools
            ],
        }


def _format_mcp_error(exc: Exception) -> str:
    """Unwrap AnyIO ExceptionGroup so logs show the useful root cause."""
    current: Any = exc
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        nested = getattr(current, "exceptions", None)
        if nested:
            current = nested[0]
            continue
        cause = getattr(current, "__cause__", None) or getattr(current, "__context__", None)
        if cause is not None:
            current = cause
            continue
        break
    text = str(current or exc)
    return text or current.__class__.__name__


def _to_schema(schema: Any) -> dict[str, Any]:
    if not isinstance(schema, dict):
        try:
            schema = schema.model_dump()
        except Exception:  # noqa: BLE001
            schema = {}
    if not isinstance(schema, dict):
        schema = {}
    if "type" not in schema:
        schema["type"] = "object"
    if "properties" not in schema:
        schema["properties"] = {}
    return schema


class McpManager:
    def __init__(self, config_manager: Any) -> None:
        self.config_manager = config_manager
        self.workers: dict[str, McpServerWorker] = {}
        self._reload_lock = asyncio.Lock()

    async def start(self, *, wait: bool = True) -> None:
        """Start configured MCP servers.

        When ``wait`` is False, workers connect in the background and never block
        application startup.
        """
        await self.reload(wait=wait)

    async def reload(self, *, wait: bool = True, wait_timeout: float = 8.0) -> None:
        async with self._reload_lock:
            await self._stop_all()
            servers = self.config_manager.get("mcp.servers", []) or []
            for server in servers:
                if not isinstance(server, dict) or not server.get("enabled", True):
                    continue
                server_id = str(server.get("id") or "").strip()
                if not server_id:
                    continue
                if server_id in self.workers:
                    logger.warning("忽略重复的 MCP 服务 ID: %s", server_id)
                    continue
                worker = McpServerWorker(server)
                self.workers[server_id] = worker
                worker.start()
            if wait and self.workers:
                await asyncio.gather(
                    *(worker.wait_ready(wait_timeout) for worker in self.workers.values()),
                    return_exceptions=True,
                )

    async def sync_server(
        self, server_id: str, *, wait: bool = True, wait_timeout: float = 8.0
    ) -> None:
        """Hot-plug a single server without disturbing other running workers."""
        async with self._reload_lock:
            old_worker = self.workers.pop(server_id, None)
            if old_worker is not None:
                await old_worker.stop()
            config = self.get_server_config(server_id)
            if not config or not config.get("enabled", True):
                return
            worker = McpServerWorker(config)
            self.workers[server_id] = worker
            worker.start()
            if wait:
                await worker.wait_ready(wait_timeout)

    async def _stop_all(self) -> None:
        for worker in list(self.workers.values()):
            await worker.stop()
        self.workers.clear()

    async def stop(self) -> None:
        async with self._reload_lock:
            await self._stop_all()

    def build_tools(self) -> list[McpTool]:
        tools: list[McpTool] = []
        for worker in self.workers.values():
            if worker.state != "ready":
                continue
            for spec in worker.tools:
                tools.append(McpTool(self, spec))
        return tools

    async def call_tool(self, server_id: str, tool_name: str, args: dict[str, Any]) -> ToolResult:
        import time

        started = time.monotonic()
        try:
            payload_text = json.dumps(args, ensure_ascii=False, default=str)
        except Exception:  # noqa: BLE001
            payload_text = str(args)
        if len(payload_text) > 4000:
            payload_text = payload_text[:4000] + "…(truncated)"
        worker = self.workers.get(server_id)
        if worker is None:
            logger.warning(
                "MCP 调用 [%s] %s payload=%s → 失败：server not found",
                server_id,
                tool_name,
                payload_text,
            )
            return ToolResult(content=f"MCP server not found: {server_id}", is_error=True)
        try:
            result = await worker.call_tool(tool_name, args)
        except Exception as exc:  # noqa: BLE001
            elapsed_ms = (time.monotonic() - started) * 1000
            logger.warning(
                "MCP 调用 [%s] %s payload=%s → 失败（%.0fms）：%s",
                server_id,
                tool_name,
                payload_text,
                elapsed_ms,
                exc,
            )
            return ToolResult(content=f"MCP 调用失败: {exc}", is_error=True)
        elapsed_ms = (time.monotonic() - started) * 1000
        formatted = _format_call_result(result)
        if formatted.is_error:
            error_text = " ".join((formatted.content or "").split())[:500] or "MCP tool error"
            logger.warning(
                "MCP 调用 [%s] %s payload=%s → 失败（%.0fms）：%s",
                server_id,
                tool_name,
                payload_text,
                elapsed_ms,
                error_text,
            )
        else:
            logger.info(
                "MCP 调用 [%s] %s payload=%s → 成功（%.0fms，%d 字符）",
                server_id,
                tool_name,
                payload_text,
                elapsed_ms,
                len(formatted.content or ""),
            )
        return formatted

    def status(self) -> list[dict[str, Any]]:
        statuses: dict[str, dict[str, Any]] = {
            worker.server_id: worker.status() for worker in self.workers.values()
        }
        for server in self.config_manager.get("mcp.servers", []) or []:
            if not isinstance(server, dict):
                continue
            server_id = str(server.get("id") or "").strip()
            if not server_id or server_id in statuses:
                continue
            statuses[server_id] = {
                "id": server_id,
                "name": str(server.get("name") or server_id),
                "transport": server.get("transport", "stdio"),
                "state": "disabled" if not server.get("enabled", True) else "stopped",
                "error": "",
                "tools": [],
                "enabled": bool(server.get("enabled", True)),
            }
        return list(statuses.values())

    def get_server_config(self, server_id: str) -> dict[str, Any] | None:
        for server in self.config_manager.get("mcp.servers", []) or []:
            if isinstance(server, dict) and str(server.get("id") or "").strip() == server_id:
                return server
        return None


async def test_mcp_server(config: dict[str, Any], timeout: float = 10.0) -> dict[str, Any]:
    """One-off connection test for an MCP server config (does not touch running workers)."""
    server_id = str(config.get("id") or "test")
    if not str(config.get("command") or "").strip() and not str(config.get("url") or "").strip():
        # Let the worker produce the real validation error, but return fast on empty.
        return {
            "id": server_id,
            "transport": config.get("transport", "stdio"),
            "state": "error",
            "error": "缺少 command（stdio）或 url（HTTP/SSE）",
            "tools": [],
        }
    worker = McpServerWorker(config)
    worker.start()
    loop = asyncio.get_running_loop()
    deadline = loop.time() + max(1.0, timeout)
    try:
        while loop.time() < deadline:
            if worker.state == "ready":
                break
            if worker.state == "error" and worker.error:
                break
            await asyncio.sleep(0.05)
        return worker.status()
    finally:
        await worker.stop()


def _format_call_result(result: Any) -> ToolResult:
    parts: list[str] = []
    images: list[Image] = []
    content = getattr(result, "content", None) or []
    for item in content:
        item_type = getattr(item, "type", None)
        if item_type == "text":
            parts.append(str(getattr(item, "text", "")))
        elif item_type == "image":
            data = str(getattr(item, "data", "") or "")
            mime_type = str(getattr(item, "mimeType", "") or "image/png")
            if data:
                images.append(Image(base64=data, mime_type=mime_type))
                parts.append(f"[图片: {mime_type}]")
        else:
            try:
                parts.append(json.dumps(item.model_dump(), ensure_ascii=False))
            except Exception:  # noqa: BLE001
                parts.append(str(item))
    text = "\n".join(p for p in parts if p)
    if not text:
        structured = getattr(result, "structuredContent", None)
        if structured:
            text = json.dumps(structured, ensure_ascii=False)
    is_error = bool(getattr(result, "isError", False))
    return ToolResult(
        content=text or ("MCP tool error" if is_error else ""),
        is_error=is_error,
        images=images,
    )
