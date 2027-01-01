"""Markdown prompt templates exposed as /commands."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from alice_agent.core.skills.loader import parse_frontmatter

_NAME_RE = re.compile(r"^[A-Za-z0-9_\-\u4e00-\u9fff]{1,64}$")
_ARG_RE = re.compile(
    r"\$\{@:(\d+)(?::(\d+))?\}"
    r"|\$\{(-?\d+):-([^}]*)\}"
    r"|\$\{@:-([^}]*)\}"
    r"|\$\{(\d+)\}"
    r"|\$@|\$ARGUMENTS"
    r"|\$(\d+)"
)


def templates_dir(data_dir: Path | str) -> Path:
    return Path(data_dir) / "prompts"


def _template_path(data_dir: Path | str, name: str) -> Path:
    clean = str(name or "").strip()
    if not _NAME_RE.fullmatch(clean):
        raise ValueError("模板名称只能包含字母、数字、下划线、短横线和中文，最长 64 字符")
    return templates_dir(data_dir) / f"{clean}.md"


def _parse_template_file(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8", errors="replace")
    meta, body = parse_frontmatter(text)
    description = str(meta.get("description") or "").strip()
    if not description:
        for line in body.splitlines():
            if line.strip():
                description = line.strip()[:120]
                break
    argument_hint = str(meta.get("argument-hint") or meta.get("argument_hint") or "").strip()
    return {
        "name": path.stem,
        "description": description,
        "argument_hint": argument_hint,
        "content": body.strip(),
        "updated_at": path.stat().st_mtime,
    }


def list_prompt_templates(data_dir: Path | str) -> list[dict[str, Any]]:
    directory = templates_dir(data_dir)
    if not directory.is_dir():
        return []
    rows: list[dict[str, Any]] = []
    for path in sorted(directory.glob("*.md")):
        if not path.is_file():
            continue
        try:
            rows.append(_parse_template_file(path))
        except OSError:
            continue
    return rows


def get_prompt_template(data_dir: Path | str, name: str) -> dict[str, Any] | None:
    try:
        path = _template_path(data_dir, name)
    except ValueError:
        return None
    if not path.is_file():
        return None
    return _parse_template_file(path)


def save_prompt_template(
    data_dir: Path | str,
    name: str,
    *,
    content: str,
    description: str = "",
    argument_hint: str = "",
) -> dict[str, Any]:
    path = _template_path(data_dir, name)
    body = str(content or "").strip()
    if not body:
        raise ValueError("模板内容不能为空")
    meta: dict[str, Any] = {}
    if description.strip():
        meta["description"] = description.strip()
    if argument_hint.strip():
        meta["argument-hint"] = argument_hint.strip()
    text = body + "\n"
    if meta:
        text = "---\n" + yaml.safe_dump(meta, allow_unicode=True, sort_keys=False) + "---\n" + text
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return _parse_template_file(path)


def delete_prompt_template(data_dir: Path | str, name: str) -> bool:
    try:
        path = _template_path(data_dir, name)
    except ValueError:
        return False
    if not path.is_file():
        return False
    path.unlink()
    return True


def expand_prompt_template(content: str, argv: list[str]) -> str:
    def repl(match: re.Match[str]) -> str:
        if match.group(1) is not None:
            start = max(1, int(match.group(1)))
            if match.group(2) is not None:
                count = max(0, int(match.group(2)))
                return " ".join(argv[start - 1 : start - 1 + count])
            return " ".join(argv[start - 1 :])
        if match.group(3) is not None:
            index = int(match.group(3))
            default = match.group(4) or ""
            if 1 <= index <= len(argv) and argv[index - 1]:
                return argv[index - 1]
            return default
        if match.group(5) is not None:
            return " ".join(argv) if argv else (match.group(5) or "")
        if match.group(6) is not None:
            index = int(match.group(6))
            return argv[index - 1] if 1 <= index <= len(argv) else ""
        if match.group(0) in {"$@", "$ARGUMENTS"}:
            return " ".join(argv)
        if match.group(7) is not None:
            index = int(match.group(7))
            return argv[index - 1] if 1 <= index <= len(argv) else ""
        return match.group(0)

    return _ARG_RE.sub(repl, content)


def write_template_frontmatter_check(text: str) -> bool:
    """Validate basic frontmatter using yaml; used by tests/API if needed."""
    try:
        yaml.safe_load(text)
        return True
    except yaml.YAMLError:
        return False
