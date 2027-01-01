"""Workspace trust checks for project-provided context files and skills."""

from __future__ import annotations

import fnmatch
from pathlib import Path
from typing import Any


def normalize_project_path(path: Path | str, *, base: Path | None = None) -> Path:
    raw = Path(str(path)).expanduser()
    if not raw.is_absolute() and base is not None:
        raw = base / raw
    return raw.resolve()


def _matches(entry: str, workspace: Path, root: Path) -> bool:
    clean = str(entry or "").strip()
    if not clean:
        return False
    raw = Path(clean).expanduser()
    if not raw.is_absolute():
        raw = root / raw
    candidate = str(raw.resolve())
    target = str(workspace)
    if target == candidate or target.startswith(candidate.rstrip("/") + "/"):
        return True
    return fnmatch.fnmatch(target, candidate) or fnmatch.fnmatch(target, clean)


def workspace_trust_status(
    config_manager: Any, workspace: Path | str | None = None
) -> dict[str, Any]:
    cfg = config_manager.get("security", {}) or {}
    required = bool(cfg.get("require_workspace_trust", False))
    root = Path(config_manager.root).expanduser().resolve()
    target = normalize_project_path(workspace or root, base=root)
    entries = [str(item) for item in (cfg.get("trusted_projects") or []) if str(item).strip()]
    matched = next((entry for entry in entries if _matches(entry, target, root)), "")
    return {
        "required": required,
        "trusted": (not required) or bool(matched),
        "workspace": str(target),
        "matched": matched,
        "entries": entries,
    }


def is_workspace_trusted(config_manager: Any, workspace: Path | str | None = None) -> bool:
    return bool(workspace_trust_status(config_manager, workspace)["trusted"])


def filter_trusted_skills(
    config_manager: Any,
    skills: list[Any],
    workspace: Path | str | None = None,
):
    if is_workspace_trusted(config_manager, workspace):
        return list(skills)
    data_skills = (Path(config_manager.data_dir) / "skills").resolve()
    trusted = []
    for skill in skills:
        directory = getattr(skill, "directory", "") or str(Path(skill.path).parent)
        try:
            if Path(directory).resolve().is_relative_to(data_skills):
                trusted.append(skill)
        except OSError:
            continue
    return trusted


def add_trusted_project(config_manager: Any, project: Path | str) -> list[str]:
    root = Path(config_manager.root).expanduser().resolve()
    target = normalize_project_path(project, base=root)
    value = str(target)
    entries = [
        str(item)
        for item in (config_manager.get("security.trusted_projects", []) or [])
        if str(item).strip()
    ]
    if value not in entries:
        entries.append(value)
        config_manager.update_section("security", {"trusted_projects": entries})
    return entries


def remove_trusted_project(config_manager: Any, project: Path | str) -> list[str]:
    root = Path(config_manager.root).expanduser().resolve()
    raw = str(project or "").strip()
    target = str(normalize_project_path(raw, base=root)) if raw else ""
    entries = [
        str(item)
        for item in (config_manager.get("security.trusted_projects", []) or [])
        if str(item).strip() and str(item).strip() != raw and str(item).strip() != target
    ]
    config_manager.update_section("security", {"trusted_projects": entries})
    return entries
