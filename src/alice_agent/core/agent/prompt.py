"""Structured system prompt builder (stable prefix first)."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def render_project_context(context_files: list[dict[str, str]]) -> str:
    if not context_files:
        return ""
    parts = ["Project-specific instructions and guidelines:"]
    for item in context_files:
        parts.append(
            f'<project_instructions path="{item["path"]}">\n{item["content"]}\n</project_instructions>'
        )
    return "\n\n".join(parts)


def build_system_prompt(
    *,
    agent_name: str,
    base_prompt: str,
    cwd: Path | str,
    context_files: list[dict[str, str]],
    skills_prompt: str = "",
    model_name: str = "",
    extra_sections: dict[str, str] | None = None,
) -> str:
    sections: dict[str, str] = {}
    preamble = base_prompt.strip() or (
        "You are a helpful enterprise assistant running inside Alice_Agent."
    )
    sections["preamble"] = preamble
    rules = [
        "Be concise and accurate in your responses.",
        "Show file paths or tool results clearly when relevant.",
        "Never invent tool results; say when information is unavailable.",
    ]
    sections["rules"] = "\n".join(f"- {rule}" for rule in rules)
    if context_files:
        sections["project_context"] = render_project_context(context_files)
    if skills_prompt:
        sections["skills"] = skills_prompt
    if model_name:
        sections["model"] = f"You are powered by the model {model_name}."
    sections["cwd"] = str(Path(cwd).resolve())
    if extra_sections:
        for key, value in extra_sections.items():
            if value:
                sections[key] = value
    # Keep the preamble first; wrap remaining sections in stable XML-like tags.
    rendered = [f"<preamble>\n{sections['preamble']}\n</preamble>"]
    for key, value in sections.items():
        if key == "preamble" or not value:
            continue
        rendered.append(f"<{key}>\n{value}\n</{key}>")
    return "\n\n".join(rendered)


def build_messages(
    system_prompt: str,
    history: list[dict],
    user_text: str,
    summary: str = "",
    *,
    user_content: Any | None = None,
) -> list[dict]:
    messages: list[dict] = [{"role": "system", "content": system_prompt}]
    if summary:
        messages.append(
            {
                "role": "user",
                "content": ("Previous conversation summary (compacted context):\n" + summary),
            }
        )
    for item in history:
        role = item.get("role")
        meta = item.get("meta") if isinstance(item.get("meta"), dict) else {}
        if meta.get("exclude_from_context"):
            continue
        content = item.get("content") or ""
        if role == "tool":
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": str(meta.get("tool_call_id") or ""),
                    "content": content,
                }
            )
            continue
        if role not in ("user", "assistant"):
            continue
        tool_calls = meta.get("tool_calls") if role == "assistant" else None
        if not content and not tool_calls:
            continue
        message: dict = {"role": role, "content": content}
        if tool_calls:
            message["tool_calls"] = tool_calls
            if not content:
                message["content"] = None
        messages.append(message)
    messages.append(
        {"role": "user", "content": user_content if user_content is not None else user_text}
    )
    return messages
