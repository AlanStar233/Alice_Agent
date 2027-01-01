"""Shared validation for user-facing resource identifiers."""

from __future__ import annotations


def validate_identifier(value: str, *, label: str = "ID", max_length: int = 120) -> str:
    cleaned = str(value or "").strip()
    if not cleaned:
        raise ValueError(f"{label}不能为空")
    if len(cleaned) > max_length:
        raise ValueError(f"{label}过长（最多 {max_length} 字符）")
    if (
        any(char in cleaned for char in ("/", "\\", ":", "\x00"))
        or cleaned in {".", ".."}
        or ".." in cleaned
        or any(ord(char) < 32 for char in cleaned)
    ):
        raise ValueError(f"{label}不能包含路径分隔符、冒号或控制字符")
    return cleaned
