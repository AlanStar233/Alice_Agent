"""Project/business context files (AGENTS.md etc.) discovery."""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)


def discover_context_files(
    root: Path,
    *,
    filenames: list[str] | None = None,
    workspace: Path | None = None,
) -> list[dict[str, str]]:
    """Load context files from the workspace up to ``root``.

    Supports per-directory override semantics: when an ``AGENTS.override.md``
    exists in a directory, matching base files in that same directory are skipped.
    """
    names = filenames or ["AGENTS.md", "AGENTS.override.md", ".alice/AGENTS.md"]
    root = Path(root).expanduser().resolve()
    cwd = Path(workspace or root).expanduser().resolve()
    # Clamp to root boundaries when possible.
    dirs: list[Path] = []
    cur = cwd
    while True:
        dirs.append(cur)
        if cur == root or cur.parent == cur:
            break
        cur = cur.parent
        if not cur.is_relative_to(root):
            break
    dirs.reverse()  # root → workspace

    found: list[dict[str, str]] = []
    for directory in dirs:
        has_override = (directory / "AGENTS.override.md").is_file()
        for name in names:
            if has_override and name == "AGENTS.md":
                continue
            path = directory / name
            if not path.is_file():
                continue
            try:
                content = path.read_text(encoding="utf-8").strip()
            except OSError as exc:
                logger.warning("Failed to read context file %s: %s", path, exc)
                continue
            if content:
                found.append({"path": str(path), "content": content})
    return found
