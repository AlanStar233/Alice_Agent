"""Agent tools for searching built-in and external knowledge bases."""

from __future__ import annotations

from typing import Any

from alice_agent.core.agent.tools.base import FunctionTool, ToolContext, ToolResult


async def list_knowledge_bases(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    manager = getattr(ctx, "knowledge_manager", None)
    if manager is None:
        return ToolResult(content="知识库功能未启用", is_error=True)
    event = ctx.event
    adapter_id = ""
    try:
        adapter_id = str(event.get_platform_id() or "") if event is not None else ""
    except Exception:
        adapter_id = ""
    access = manager.bot_access(adapter_id)
    if not access.get("enabled"):
        if access.get("mode") == "none":
            return ToolResult(content="当前机器人已禁用知识库访问")
        return ToolResult(content="当前机器人未配置可访问的知识库范围")
    scope_set = access.get("scope_set")
    lines: list[str] = []
    try:
        builtin = await manager.list_builtin_async()
    except Exception as exc:  # noqa: BLE001
        builtin = []
        lines.append(f"读取内置知识库失败: {exc}")
    if scope_set is not None:
        builtin = [kb for kb in builtin if str(kb.get("id") or "") in scope_set]
    if builtin:
        lines.append(f"内置知识库（{len(builtin)}）：")
        for kb in builtin:
            lines.append(
                f"- `{kb.get('id')}` {kb.get('name')} | 文档 {kb.get('document_count', 0)} | "
                f"分块 {kb.get('chunk_count', 0)} | embedding={kb.get('effective_embedding_model') or '未配置'}"
                + (f"\n  {kb.get('description')}" if kb.get("description") else "")
            )
    else:
        lines.append("内置知识库：暂无")
    external = manager.external_providers(enabled_only=True)
    if scope_set is not None:
        external = [provider for provider in external if str(provider.get("id") or "") in scope_set]
    if external:
        lines.append(f"外部知识库（{len(external)}）：")
        for provider in external:
            lines.append(
                f"- `{provider.get('id')}` {provider.get('name') or provider.get('id')} | "
                f"type={provider.get('type')} | dataset={provider.get('dataset_id') or '-'}"
            )
    else:
        lines.append("外部知识库：暂无")
    return ToolResult(content="\n".join(lines))


async def knowledge_search(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    manager = getattr(ctx, "knowledge_manager", None)
    if manager is None:
        return ToolResult(content="知识库功能未启用", is_error=True)
    query = str(args.get("query") or "").strip()
    if not query:
        return ToolResult(content="query 必填（要检索的问题或关键词）", is_error=True)
    top_k = max(1, min(int(args.get("top_k") or 5), 20))
    kb_id = str(args.get("kb_id") or "").strip()
    provider_id = str(args.get("provider_id") or "").strip()
    event = ctx.event
    adapter_id = ""
    try:
        adapter_id = str(event.get_platform_id() or "") if event is not None else ""
    except Exception:
        adapter_id = ""
    access = manager.bot_access(adapter_id)
    if not access.get("enabled"):
        if access.get("mode") == "none":
            return ToolResult(content="当前机器人已禁用知识库访问", is_error=True)
        return ToolResult(content="当前机器人未配置可访问的知识库范围", is_error=True)
    scope = access.get("scope")
    scope_set = access.get("scope_set")
    if scope_set is not None:
        if kb_id and kb_id not in scope_set:
            return ToolResult(content=f"当前机器人无权访问该知识库: {kb_id}", is_error=True)
        if provider_id and provider_id not in scope_set:
            return ToolResult(
                content=f"当前机器人无权访问该外部知识库: {provider_id}", is_error=True
            )
    kb_ids = [kb_id] if kb_id else scope
    provider_ids = [provider_id] if provider_id else scope
    include_builtin = bool(provider_ids is None or kb_ids is not None)
    include_external = bool(kb_ids is None or provider_ids is not None)
    try:
        hits = await manager.search_all(
            query,
            kb_ids=kb_ids,
            provider_ids=provider_ids,
            top_k=top_k,
            include_builtin=include_builtin,
            include_external=include_external,
        )
    except Exception as exc:  # noqa: BLE001
        return ToolResult(content=f"知识库检索失败: {exc}", is_error=True)
    if not hits:
        return ToolResult(content="没有检索到相关知识")
    lines = [f"知识库检索结果（{len(hits)} 条）："]
    for idx, hit in enumerate(hits, start=1):
        source = hit.get("citation") or hit.get("kb_name") or "知识库"
        content = " ".join(str(hit.get("content") or "").split())
        lines.append(f"[{idx}] [来源: {source}] score={hit.get('score', 0)}\n{content[:3000]}")
    return ToolResult(content="\n\n".join(lines))


def build_knowledge_tools() -> list[FunctionTool]:
    return [
        FunctionTool(
            name="list_knowledge_bases",
            description=(
                "List available knowledge bases: built-in RAG knowledge bases (with document/chunk "
                "counts and embedding model) and configured external knowledge providers."
            ),
            parameters={"type": "object", "properties": {}},
            fn=list_knowledge_bases,
        ),
        FunctionTool(
            name="knowledge_search",
            description=(
                "Search built-in and/or external knowledge bases for relevant chunks. Use this when "
                "the user asks about business rules, documentation, internal knowledge, or when "
                "you need source-grounded evidence. Returns ranked chunks with source citations; "
                "cite sources in your answer. Optionally restrict to kb_id (built-in) or "
                "provider_id (external)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query"},
                    "top_k": {"type": "integer", "default": 5, "minimum": 1, "maximum": 20},
                    "kb_id": {"type": "string", "description": "Optional built-in KB ID"},
                    "provider_id": {
                        "type": "string",
                        "description": "Optional external knowledge provider ID",
                    },
                },
                "required": ["query"],
            },
            fn=knowledge_search,
        ),
    ]
