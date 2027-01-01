"""Managed Markdown context files (AGENTS.md / SOUL.md / custom) stored under data."""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

from alice_agent.core.utils.identifiers import validate_identifier

CONTEXT_FILE_TYPES: list[dict[str, str]] = [
    {
        "name": "AGENTS.md",
        "label": "AGENTS.md · 工作规范 / 业务准则",
        "description": "项目或业务的操作规范、审核标准、输出要求；每次对话自动注入上下文。",
    },
    {
        "name": "SOUL.md",
        "label": "SOUL.md · 角色人格 / 价值观",
        "description": "定义 Agent 的身份、语气、价值观和行为边界，适合作为长期人格设定。",
    },
    {
        "name": "USER.md",
        "label": "USER.md · 用户画像 / 偏好",
        "description": "记录服务对象、业务背景与称呼偏好等信息。",
    },
    {
        "name": "CLAUDE.md",
        "label": "CLAUDE.md · 通用协作约定",
        "description": "通用协作约定与工作方式说明。",
    },
]

_PRIORITY = ["SOUL.md", "USER.md", "AGENTS.md", "CLAUDE.md"]
_NAME_RE = re.compile(r"^[\w.\- ]+\.md$", re.UNICODE)


def validate_context_file_name(name: str) -> str:
    """Validate a managed context file name (no path traversal, must end with .md)."""
    cleaned = str(name or "").strip()
    if not cleaned:
        raise ValueError("文件名不能为空")
    if len(cleaned) > 80:
        raise ValueError("文件名过长（最多 80 字符）")
    if "/" in cleaned or "\\" in cleaned or ".." in cleaned or "\x00" in cleaned:
        raise ValueError("文件名不能包含路径分隔符或 ..")
    if not cleaned.endswith(".md"):
        raise ValueError("上下文文件名必须以 .md 结尾")
    if not _NAME_RE.match(cleaned):
        raise ValueError("文件名只能包含字母、数字、中文、下划线、点、短横线和空格")
    return cleaned


def validate_bot_id(bot_id: str) -> str:
    return validate_identifier(bot_id, label="机器人实例 ID")


def bot_context_dir(data_dir: Path | str, bot_id: str) -> Path:
    base = Path(data_dir) / "context_files" / "bots"
    target = base / validate_bot_id(bot_id)
    return target


def ensure_bot_context_files(data_dir: Path | str, bot_id: str) -> int:
    """Initialize a bot-specific context directory from global default files once."""
    target = bot_context_dir(data_dir, bot_id)
    if target.exists():
        return 0
    target.mkdir(parents=True, exist_ok=True)
    legacy = Path(data_dir) / "context_files"
    copied = 0
    if legacy.is_dir():
        for path in legacy.iterdir():
            if path.is_file() and path.suffix.lower() == ".md":
                try:
                    shutil.copy2(path, target / path.name)
                    copied += 1
                except OSError:
                    continue
    return copied


class ContextFileStore:
    def __init__(self, data_dir: Path | str, bot_id: str | None = None) -> None:
        self.data_dir = Path(data_dir)
        self.bot_id = str(bot_id).strip() if bot_id else None
        if self.bot_id:
            ensure_bot_context_files(self.data_dir, self.bot_id)
            self.dir = bot_context_dir(self.data_dir, self.bot_id)
        else:
            self.dir = self.data_dir / "context_files"

    def _path(self, name: str) -> Path:
        validated = validate_context_file_name(name)
        path = (self.dir / validated).resolve()
        if not path.is_relative_to(self.dir.resolve()):
            raise ValueError("非法文件路径")
        return path

    def _sorted_names(self) -> list[str]:
        if not self.dir.is_dir():
            return []
        names = [
            p.name
            for p in self.dir.iterdir()
            if p.is_file() and p.suffix.lower() == ".md" and not p.name.startswith(".")
        ]

        def sort_key(name: str) -> tuple[int, str]:
            if name in _PRIORITY:
                return (_PRIORITY.index(name), name.lower())
            return (len(_PRIORITY), name.lower())

        return sorted(names, key=sort_key)

    def list_files(self) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for name in self._sorted_names():
            path = self.dir / name
            try:
                stat = path.stat()
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            preview = " ".join(text.strip().split())[:180]
            result.append(
                {
                    "name": name,
                    "size": stat.st_size,
                    "updated_at": stat.st_mtime,
                    "preview": preview,
                    "type_meta": next((t for t in CONTEXT_FILE_TYPES if t["name"] == name), None),
                }
            )
        return result

    def read(self, name: str) -> dict[str, Any]:
        path = self._path(name)
        if not path.is_file():
            raise FileNotFoundError(name)
        stat = path.stat()
        return {
            "name": path.name,
            "content": path.read_text(encoding="utf-8", errors="replace"),
            "size": stat.st_size,
            "updated_at": stat.st_mtime,
        }

    def write(self, name: str, content: str) -> dict[str, Any]:
        if len(content) > 300_000:
            raise ValueError("上下文文件内容过长（最多 300000 字符）")
        path = self._path(name)
        self.dir.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=self.dir, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(content)
            os.replace(tmp_name, path)
        finally:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        return self.read(path.name)

    def delete(self, name: str) -> None:
        path = self._path(name)
        if not path.is_file():
            raise FileNotFoundError(name)
        path.unlink()

    def load_all(self) -> list[dict[str, str]]:
        """Return all managed files as prompt context entries."""
        entries: list[dict[str, str]] = []
        for name in self._sorted_names():
            path = self.dir / name
            try:
                content = path.read_text(encoding="utf-8", errors="replace").strip()
            except OSError:
                continue
            if content:
                entries.append({"path": str(path), "content": content, "name": name})
        return entries


def load_managed_context_files(
    data_dir: Path | str, bot_id: str | None = None
) -> list[dict[str, str]]:
    store = ContextFileStore(data_dir, bot_id=bot_id)
    if not store.dir.is_dir():
        return []
    return store.load_all()


def context_file_type_label(name: str) -> dict[str, str] | None:
    return next((t for t in CONTEXT_FILE_TYPES if t["name"] == name), None)


def utc_timestamp() -> float:
    return time.time()
