"""Skills discovery with progressive disclosure (name/description/path only)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

logger = logging.getLogger(__name__)


@dataclass
class SkillInfo:
    name: str
    description: str
    path: str
    directory: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "path": self.path,
            "directory": self.directory,
        }


def parse_frontmatter(text: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    try:
        meta = yaml.safe_load(parts[1]) or {}
    except yaml.YAMLError:
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    return meta, parts[2].lstrip("\n")


def discover_skills(root: Path, directories: list[str]) -> list[SkillInfo]:
    root = Path(root).expanduser().resolve()
    skills: dict[str, SkillInfo] = {}
    for raw_dir in directories or []:
        base = Path(raw_dir).expanduser()
        if not base.is_absolute():
            base = root / base
        if not base.is_dir():
            continue
        for skill_md in sorted(base.rglob("SKILL.md")):
            try:
                text = skill_md.read_text(encoding="utf-8")
            except OSError as exc:
                logger.warning("Failed to read skill %s: %s", skill_md, exc)
                continue
            meta, _ = parse_frontmatter(text)
            name = str(meta.get("name") or skill_md.parent.name).strip()
            description = str(meta.get("description") or "").strip()
            skills[name] = SkillInfo(
                name=name,
                description=description,
                path=str(skill_md),
                directory=str(skill_md.parent),
            )
    return list(skills.values())


def format_skills_prompt(skills: list[SkillInfo]) -> str:
    if not skills:
        return ""
    lines = [
        "Available skills are listed below with name, description and path.",
        "Read a skill's SKILL.md only when the task requires it.",
    ]
    for skill in skills:
        lines.append(f"- {skill.name}: {skill.description} (path: {skill.path})")
    return "\n".join(lines)


def skill_directory(skill: SkillInfo) -> Path:
    return Path(skill.directory or Path(skill.path).parent).resolve()


def list_skill_files(skill: SkillInfo, limit: int = 200) -> list[dict[str, Any]]:
    """List files bundled inside a skill directory (SKILL.md first)."""
    base = skill_directory(skill)
    if not base.is_dir():
        return []
    items: list[dict[str, Any]] = []
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        rel = path.relative_to(base).as_posix()
        items.append(
            {
                "path": rel,
                "size": stat.st_size,
                "is_entry": rel == "SKILL.md",
            }
        )
        if len(items) >= limit:
            break
    items.sort(key=lambda item: (not item["is_entry"], item["path"]))
    return items


def read_skill_file(skill: SkillInfo, relative: str = "SKILL.md") -> str:
    """Read a file inside a skill directory, rejecting path traversal."""
    base = skill_directory(skill)
    rel = str(relative or "SKILL.md").replace("\\", "/").strip("/")
    if not rel or rel.startswith("/") or ".." in Path(rel).parts:
        raise ValueError("无效的 Skill 文件路径")
    target = (base / rel).resolve()
    if not target.is_relative_to(base):
        raise ValueError("无效的 Skill 文件路径")
    if not target.is_file():
        raise FileNotFoundError(rel)
    if target.stat().st_size > 2_000_000:
        raise ValueError("Skill 文件过大（最多 2MB）")
    return target.read_text(encoding="utf-8", errors="replace")
