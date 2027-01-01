"""Token estimation and structured context compaction."""

from __future__ import annotations

import json
import logging
from typing import Any

logger = logging.getLogger(__name__)

SUMMARY_PROMPT = """Summarize the conversation history in a structured Markdown format:
## Goal
## Constraints & Preferences
## Progress
### Done
### In Progress
### Blocked
## Key Decisions
## Next Steps
## Files & References
## Critical Context

Rules:
- Keep it concise but preserve concrete facts, file paths, commands, decisions and user constraints.
- Do not invent information; mark unknowns explicitly.
- Carry forward relevant items from the previous summary when present.
- Avoid writing raw tool dumps; keep the conclusions and referenced paths.
"""


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, len(text) // 4)


def _flatten_content(content: Any) -> tuple[str, int]:
    """Return text portion and image count for string or multimodal content."""
    if isinstance(content, list):
        texts: list[str] = []
        images = 0
        for part in content:
            if isinstance(part, dict):
                part_type = str(part.get("type") or "")
                if part_type == "text":
                    texts.append(str(part.get("text") or ""))
                elif part_type in {"image_url", "image"}:
                    images += 1
            elif part is not None:
                texts.append(str(part))
        return "\n".join(texts), images
    return str(content or ""), 0


def estimate_messages_tokens(messages: list[dict[str, Any]]) -> int:
    total = 0
    for message in messages:
        text, images = _flatten_content(message.get("content"))
        total += estimate_tokens(text) + images * 800 + 4
    return total


def should_compact(
    *,
    estimated_tokens: int,
    context_window: int,
    reserve_tokens: int,
    trigger_ratio: float,
) -> bool:
    if context_window <= 0:
        return False
    threshold = min(context_window - reserve_tokens, int(context_window * trigger_ratio))
    return estimated_tokens > max(1, threshold)


def serialize_messages(messages: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for message in messages:
        role = str(message.get("role") or "user")
        content, images = _flatten_content(message.get("content"))
        if images:
            content = (content + "\n" if content else "") + f"[{images} image(s)]"
        if len(content) > 4000:
            content = content[:2000] + "\n...[truncated]...\n" + content[-1500:]
        lines.append(f"[{role}]: {content}")
    return "\n\n".join(lines)


def extract_tracked_files(messages: list[dict[str, Any]]) -> list[str]:
    """Extract workspace paths referenced by tool calls for cumulative tracking."""
    paths: list[str] = []
    seen: set[str] = set()
    for message in messages:
        meta = message.get("meta") if isinstance(message.get("meta"), dict) else {}
        for call in meta.get("tool_calls") or []:
            if not isinstance(call, dict):
                continue
            function = call.get("function") or {}
            name = str(function.get("name") or "")
            raw_args = function.get("arguments") or "{}"
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
            except Exception:
                continue
            if not isinstance(args, dict):
                continue
            candidates: list[str] = []
            if name in {
                "read_file",
                "list_dir",
                "search_text",
                "attach_file",
                "attach_image",
                "attach_card",
            }:
                for key in ("path", "source"):
                    if args.get(key):
                        candidates.append(str(args[key]))
            elif name == "read_skill" and args.get("name"):
                candidates.append(f"skill:{args['name']}")
            elif name == "download_video" and args.get("filename"):
                candidates.append(f"download:{args['filename']}")
            for path in candidates:
                if path and path not in seen:
                    seen.add(path)
                    paths.append(path)
    return paths


def _adjust_cut_for_turn_boundary(messages: list[dict[str, Any]], cut: int) -> int:
    """Avoid keeping a tool result without its owning user message."""
    if cut <= 0 or cut >= len(messages):
        return cut
    if str(messages[cut].get("role") or "") == "user":
        return cut
    for idx in range(cut, -1, -1):
        if str(messages[idx].get("role") or "") == "user":
            return idx if idx > 0 else cut
    return cut


def pick_kept_messages(
    messages: list[dict[str, Any]], keep_recent_tokens: int
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split messages into (older_to_summarize, recent_to_keep) by token budget."""
    kept: list[dict[str, Any]] = []
    used = 0
    for message in reversed(messages):
        tokens = estimate_tokens(str(message.get("content") or "")) + 4
        if kept and used + tokens > keep_recent_tokens:
            break
        kept.append(message)
        used += tokens
    kept.reverse()
    cut = len(messages) - len(kept)
    cut = _adjust_cut_for_turn_boundary(messages, cut)
    return messages[:cut], messages[cut:]


async def summarize_messages(
    provider_manager: Any,
    messages: list[dict[str, Any]],
    *,
    model_id: str | None = None,
    previous_summary: str = "",
    custom_instructions: str = "",
    tracked_files: list[str] | None = None,
) -> str:
    history_text = serialize_messages(messages)
    prompt = SUMMARY_PROMPT
    if custom_instructions.strip():
        prompt += f"\nAdditional summarization instructions:\n{custom_instructions.strip()}\n"
    if previous_summary:
        prompt += f"\nPrevious summary:\n{previous_summary}\n"
    files = tracked_files if tracked_files is not None else extract_tracked_files(messages)
    if files:
        prompt += (
            "\nKnown referenced files (cumulative):\n"
            + "\n".join(f"- {item}" for item in files[:80])
            + "\n"
        )
    prompt += f"\nConversation to summarize:\n{history_text}"
    parts: list[str] = []
    async for chunk in provider_manager.chat_stream(
        [{"role": "user", "content": prompt}],
        model_id=model_id,
    ):
        if chunk.type == "text":
            parts.append(chunk.text)
    return "".join(parts).strip()
