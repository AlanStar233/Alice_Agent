"""Parsing and formatting helpers for quoted replies and merged-forward messages."""

from __future__ import annotations

from typing import Any

from alice_agent.core.events.models import (
    At,
    File,
    Forward,
    Image,
    Json,
    Plain,
    Quote,
    Record,
    TemplateCard,
)

_QUOTE_KEYS = (
    "quote",
    "quoted",
    "reply",
    "refer_msg",
    "quoted_message",
    "reference_message",
    "source_message",
)
_FORWARD_KEYS = (
    "forward",
    "forward_msg",
    "merged_forward",
    "forward_message",
    "chat_record",
    "record_msg",
)
_NODE_KEYS = (
    "messages",
    "nodes",
    "items",
    "records",
    "msg_list",
    "message_list",
    "list",
    "data",
)


def _first_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in ("content", "text", "message", "message_str", "msg", "title"):
            if isinstance(value.get(key), str):
                return str(value[key])
    return ""


def _sender_name(payload: dict[str, Any]) -> str:
    for key in ("from", "sender", "author", "user", "member"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, dict):
            for name_key in ("name", "nickname", "user_name", "display_name", "userid", "id"):
                name = value.get(name_key)
                if isinstance(name, str) and name.strip():
                    return name.strip()
    for key in ("sender_name", "sender_nickname", "nickname", "user_name", "userid", "sender_id"):
        name = payload.get(key)
        if isinstance(name, str) and name.strip():
            return name.strip()
    return ""


def describe_message_payload(payload: Any, *, depth: int = 0) -> str:
    """Extract readable text from generic message-like payload structures."""
    if payload is None or depth > 6:
        return ""
    if isinstance(payload, str):
        return payload.strip()
    if isinstance(payload, list):
        parts = [describe_message_payload(item, depth=depth + 1) for item in payload]
        return "\n".join(part for part in parts if part).strip()
    if not isinstance(payload, dict):
        return str(payload).strip()

    msg_type = str(payload.get("msgtype") or payload.get("type") or "").strip().lower()
    if msg_type == "text":
        text_obj = payload.get("text")
        if isinstance(text_obj, dict):
            return str(text_obj.get("content") or text_obj.get("text") or "").strip()
        if isinstance(text_obj, str):
            return text_obj.strip()
    if msg_type == "image":
        return "[图片]"
    if msg_type == "file":
        file_obj = payload.get("file") if isinstance(payload.get("file"), dict) else {}
        name = str(
            file_obj.get("name")
            or file_obj.get("file_name")
            or file_obj.get("filename")
            or payload.get("name")
            or ""
        ).strip()
        return f"[文件: {name}]" if name else "[文件]"
    if msg_type in {"voice", "audio"}:
        return "[语音]"
    if msg_type == "video":
        return "[视频]"
    if msg_type == "mixed":
        mixed = payload.get("mixed") if isinstance(payload.get("mixed"), dict) else {}
        items = mixed.get("msg_item") or payload.get("msg_item") or []
        parts = [describe_message_payload(item, depth=depth + 1) for item in items]
        return "\n".join(part for part in parts if part).strip()
    if msg_type in {"quote", "reply", "quoted"}:
        quote = parse_quote(payload)
        return format_quote_text(quote) if quote else _first_text(payload)
    if msg_type in {"forward", "merged_forward"}:
        forward = parse_forward(payload)
        return format_forward_text(forward) if forward else _first_text(payload)

    parts: list[str] = []
    for key in ("content", "text", "message_str", "message", "body", "snippet", "summary"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            if value.strip() not in parts:
                parts.append(value.strip())
        elif isinstance(value, (dict, list)):
            nested = describe_message_payload(value, depth=depth + 1)
            if nested and nested not in parts:
                parts.append(nested)
    if not parts and "forward" in payload:
        forward = parse_forward(payload.get("forward"))
        if forward:
            return format_forward_text(forward)
    return "\n".join(parts).strip()


def parse_quote(payload: Any) -> Quote | None:
    if payload is None:
        return None
    if isinstance(payload, str):
        content = payload.strip()
        return Quote(content=content) if content else None
    if not isinstance(payload, dict):
        return None
    content = describe_message_payload(payload)
    # Handle nested message wrapper without duplicating sender text.
    if not content:
        for key in ("quote", "reply", "refer_msg", "quoted_message"):
            nested = payload.get(key)
            if nested is not None:
                content = describe_message_payload(nested)
                if content:
                    break
    if not content:
        return None
    sender = _sender_name(payload)
    msg_id = str(
        payload.get("msgid")
        or payload.get("id")
        or payload.get("message_id")
        or payload.get("msg_id")
        or ""
    )
    return Quote(sender_name=sender, message_id=msg_id, content=content[:4000])


def _extract_forward_nodes(payload: Any) -> list[Any]:
    if isinstance(payload, list):
        return payload
    if not isinstance(payload, dict):
        return []
    for key in _NODE_KEYS:
        value = payload.get(key)
        if isinstance(value, list):
            return value
        if isinstance(value, dict):
            nested = _extract_forward_nodes(value)
            if nested:
                return nested
    return []


def parse_forward(payload: Any) -> Forward | None:
    if payload is None:
        return None
    title = ""
    nodes: list[Any] = []
    if isinstance(payload, list):
        nodes = payload
        title = "合并转发"
    elif isinstance(payload, dict):
        title = str(payload.get("title") or payload.get("name") or "合并转发").strip()
        nodes = _extract_forward_nodes(payload)
        if not nodes:
            inner = payload.get("forward") or payload.get("forward_msg")
            if inner is not None and inner is not payload:
                return parse_forward(inner)
    elif isinstance(payload, str):
        text = payload.strip()
        return Forward(content=text) if text else None
    else:
        return None
    lines: list[str] = []
    for node in nodes:
        if isinstance(node, str):
            text = node.strip()
            if text:
                lines.append(text)
            continue
        if not isinstance(node, dict):
            continue
        sender = _sender_name(node)
        content = describe_message_payload(node)
        if not content:
            for key in ("content", "message", "text", "msg"):
                value = node.get(key)
                if isinstance(value, str) and value.strip():
                    content = value.strip()
                    break
                if isinstance(value, dict):
                    content = describe_message_payload(value)
                    if content:
                        break
        if not content:
            continue
        lines.append(f"{sender}: {content}" if sender else content)
    content = "\n".join(lines).strip()
    if not content and isinstance(payload, dict):
        fallback = describe_message_payload(payload)
        content = fallback if fallback and fallback != title else ""
    if not content:
        return None
    return Forward(title=title or "合并转发", content=content[:8000], message_count=len(lines))


def parse_reference_components(data: Any) -> list[Any]:
    """Extract Quote/Forward components from an incoming message payload."""
    if not isinstance(data, dict):
        return []
    components: list[Any] = []
    seen_quotes: set[tuple[str, str]] = set()
    seen_forwards: set[str] = set()

    def add_quote(value: Any) -> None:
        quote = parse_quote(value)
        if quote is None:
            return
        key = (quote.sender_name, quote.content)
        if key in seen_quotes:
            return
        seen_quotes.add(key)
        components.append(quote)

    def add_forward(value: Any) -> None:
        forward = parse_forward(value)
        if forward is None:
            return
        key = f"{forward.title}:{forward.content}"
        if key in seen_forwards:
            return
        seen_forwards.add(key)
        components.append(forward)

    for key in _QUOTE_KEYS:
        value = data.get(key)
        if value is None:
            continue
        if isinstance(value, list):
            for item in value:
                add_quote(item)
        else:
            add_quote(value)
    for key in _FORWARD_KEYS:
        value = data.get(key)
        if value is None:
            continue
        if isinstance(value, list) and key not in {"forward", "forward_msg"}:
            for item in value:
                add_forward(item)
        elif isinstance(value, list) and key in {"forward", "forward_msg"}:
            # List can be either a node list or a list of forward payloads.
            if value and all(
                isinstance(item, dict) and any(k in item for k in _NODE_KEYS) for item in value
            ):
                add_forward(value)
            else:
                add_forward(value)
        else:
            add_forward(value)
    mixed = data.get("mixed") if isinstance(data.get("mixed"), dict) else {}
    items = mixed.get("msg_item") or data.get("msg_item") or []
    if isinstance(items, list):
        for item in items:
            if not isinstance(item, dict):
                continue
            item_type = str(item.get("msgtype") or item.get("type") or "").lower()
            if item_type in {"quote", "reply", "quoted"}:
                add_quote(item)
            elif item_type in {"forward", "merged_forward"}:
                add_forward(item)
            else:
                if any(k in item for k in _QUOTE_KEYS):
                    for key in _QUOTE_KEYS:
                        if key in item:
                            add_quote(item.get(key))
                if any(k in item for k in _FORWARD_KEYS):
                    for key in _FORWARD_KEYS:
                        if key in item:
                            add_forward(item.get(key))
    return components


def format_quote_text(quote: Quote | None) -> str:
    if quote is None:
        return ""
    content = " ".join(str(quote.content or "").split())
    if content:
        if quote.sender_name:
            return f"[引用 {quote.sender_name}: {content}]"
        return f"[引用: {content}]"
    return "[引用消息]"


def format_forward_text(forward: Forward | None) -> str:
    if forward is None:
        return ""
    title = forward.title or "合并转发"
    content = str(forward.content or "").strip()
    if content:
        return f"[合并转发 {title}]\n{content}"
    return f"[合并转发 {title}]"


def format_component_text(component: Any) -> str:
    if component is None:
        return ""
    if isinstance(component, Plain):
        return str(component.text or "")
    if isinstance(component, Quote):
        return format_quote_text(component)
    if isinstance(component, Forward):
        return format_forward_text(component)
    if isinstance(component, Image):
        return "[图片]"
    if isinstance(component, File):
        name = str(component.name or "").strip()
        return f"[文件: {name}]" if name else "[文件]"
    if isinstance(component, At):
        name = str(component.name or component.qq or "")
        return f"@{name}" if name else "@"
    if isinstance(component, Record):
        return "[语音]"
    if isinstance(component, Json):
        return "[卡片]"
    if isinstance(component, TemplateCard):
        return "[模板卡片]"
    comp_type = str(getattr(component, "type", "") or "")
    if comp_type == "file":
        name = str(getattr(component, "name", "") or "")
        return f"[文件: {name}]" if name else "[文件]"
    if comp_type == "template_card":
        return "[模板卡片]"
    return f"[{comp_type}]" if comp_type else ""


def format_quote_forward_text(components: list[Any] | None) -> str:
    if not components:
        return ""
    lines = [
        format_component_text(component)
        for component in components
        if isinstance(component, (Quote, Forward))
    ]
    return "\n".join(line for line in lines if line)


def format_all_components_text(components: list[Any] | None) -> str:
    if not components:
        return ""
    parts: list[str] = []
    plain_buffer = ""
    for component in components:
        if isinstance(component, Plain):
            plain_buffer += str(component.text or "")
            continue
        if plain_buffer.strip():
            parts.append(plain_buffer.strip())
        plain_buffer = ""
        text = format_component_text(component)
        if text:
            parts.append(text)
    if plain_buffer.strip():
        parts.append(plain_buffer.strip())
    return "\n".join(parts)
