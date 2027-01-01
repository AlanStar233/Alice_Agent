"""Data export/import helpers and cache cleanup."""

from __future__ import annotations

import base64
import json
import mimetypes
import shutil
import sqlite3
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any

import yaml

TRANSFER_FORMAT = "alice-agent-data"
TRANSFER_VERSION = 1
_ALLOWED_TOP = {
    "manifest.json",
    "config",
    "context_files",
    "skills",
    "incoming",
    "downloads",
    "public",
    "card_events.jsonl",
    "alice.db",
}
_EXCLUDED_DIRS = {"temp", "backups", "import_staging"}
EXPORT_CATEGORIES: dict[str, dict[str, str]] = {
    "config": {
        "label": "配置文件",
        "description": "config.yaml（含 Bot 凭据、Provider Key、别名、指令和记忆配置）",
        "path": "config",
    },
    "database": {
        "label": "SQLite 数据库",
        "description": "alice.db（会话、消息、Trace、用量、压缩记录、记忆）",
        "path": "alice.db",
    },
    "context_files": {
        "label": "上下文文件",
        "description": "data/context_files 下的 AGENTS.md / SOUL.md / USER.md 等",
        "path": "context_files",
    },
    "skills": {
        "label": "Skills",
        "description": "data/skills 下导入的 Skills",
        "path": "skills",
    },
    "incoming": {
        "label": "入站附件",
        "description": "用户发来的图片与文件",
        "path": "incoming",
    },
    "downloads": {
        "label": "下载视频",
        "description": "Agent 下载的视频文件",
        "path": "downloads",
    },
    "public": {
        "label": "推送图片",
        "description": "主动推送本地上传的图片文件",
        "path": "public",
    },
    "card_events": {
        "label": "卡片事件",
        "description": "data/card_events.jsonl 模板卡片按钮记录",
        "path": "card_events.jsonl",
    },
}
_CACHE_DIRS = {"temp", "downloads", "public", "backups"}


def storage_stats(data_dir: Path) -> dict[str, Any]:
    data_dir = data_dir.resolve()
    categories = {
        "temp": data_dir / "temp",
        "downloads": data_dir / "downloads",
        "public": data_dir / "public",
        "backups": data_dir / "backups",
    }
    result: list[dict[str, Any]] = []
    total_bytes = 0
    total_files = 0
    for key, path in categories.items():
        size, count = _dir_stats(path)
        total_bytes += size
        total_files += count
        result.append(
            {
                "key": key,
                "path": str(path.relative_to(data_dir))
                if path.is_relative_to(data_dir)
                else str(path),
                "bytes": size,
                "files": count,
            }
        )
    for key in ("incoming",):
        path = data_dir / key
        size, count = _dir_stats(path)
        result.append(
            {
                "key": key,
                "path": key,
                "bytes": size,
                "files": count,
                "readonly": True,
            }
        )
    return {"categories": result, "total_bytes": total_bytes, "total_files": total_files}


def _dir_stats(path: Path) -> tuple[int, int]:
    if not path.exists():
        return 0, 0
    size = 0
    count = 0
    if path.is_file():
        return path.stat().st_size, 1
    for item in path.rglob("*"):
        if item.is_file():
            try:
                size += item.stat().st_size
                count += 1
            except OSError:
                continue
    return size, count


def _category_items(data_dir: Path, key: str, limit: int = 100) -> list[dict[str, Any]]:
    meta = EXPORT_CATEGORIES[key]
    path = data_dir / meta["path"]
    files: list[Path] = []
    if path.is_file():
        files = [path]
    elif path.is_dir():
        files = [p for p in sorted(path.rglob("*")) if p.is_file()]
    items: list[dict[str, Any]] = []
    for file_path in files[:limit]:
        try:
            items.append(
                {
                    "path": file_path.relative_to(data_dir).as_posix(),
                    "bytes": file_path.stat().st_size,
                }
            )
        except OSError:
            continue
    return items


def export_categories(data_dir: Path) -> list[dict[str, Any]]:
    data_dir = data_dir.resolve()
    rows: list[dict[str, Any]] = []
    for key, meta in EXPORT_CATEGORIES.items():
        path = data_dir / meta["path"]
        size, count = _dir_stats(path)
        rows.append(
            {
                "key": key,
                "label": meta["label"],
                "description": meta["description"],
                "path": meta["path"],
                "bytes": size,
                "files": count,
                "items": _category_items(data_dir, key),
            }
        )
    return rows


def _entry_category(name: str) -> str:
    top = Path(name).parts[0] if Path(name).parts else name
    if top == "config":
        return "config"
    if top == "alice.db":
        return "database"
    if top == "context_files":
        return "context_files"
    if top == "skills":
        return "skills"
    if top == "incoming":
        return "incoming"
    if top == "downloads":
        return "downloads"
    if top == "public":
        return "public"
    if top == "card_events.jsonl":
        return "card_events"
    return ""


def create_export_archive(
    data_dir: Path,
    *,
    app_version: str = "",
    db_snapshot: Path | None = None,
    selected: list[str] | None = None,
) -> Path:
    data_dir = data_dir.resolve()
    if selected is None:
        selected_categories = list(EXPORT_CATEGORIES.keys())
    else:
        selected_categories = [str(item).strip() for item in selected if str(item).strip()]
    unknown = [key for key in selected_categories if key not in EXPORT_CATEGORIES]
    if unknown:
        raise ValueError(f"不支持的导出分类: {', '.join(unknown)}")
    if not selected_categories:
        raise ValueError("至少选择一个要导出的数据分类")
    tmp = tempfile.NamedTemporaryFile(prefix="alice_export_", suffix=".zip", delete=False)
    tmp_path = Path(tmp.name)
    tmp.close()
    manifest = {
        "format": TRANSFER_FORMAT,
        "version": TRANSFER_VERSION,
        "app_version": app_version,
        "created_at": time.time(),
        "categories": selected_categories,
        "excludes": ["temp", "backups", "import_staging"],
    }
    with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        for category in selected_categories:
            path = data_dir / EXPORT_CATEGORIES[category]["path"]
            if category == "database":
                source = db_snapshot if db_snapshot and db_snapshot.is_file() else path
                if source.is_file():
                    zf.write(source, "alice.db")
                continue
            if path.is_dir():
                for file_path in sorted(path.rglob("*")):
                    if not file_path.is_file():
                        continue
                    rel = file_path.relative_to(data_dir)
                    if any(part in _EXCLUDED_DIRS for part in rel.parts):
                        continue
                    zf.write(file_path, rel.as_posix())
            elif path.is_file():
                zf.write(path, path.relative_to(data_dir).as_posix())
    return tmp_path


def _validate_zip_info(info: zipfile.ZipInfo) -> None:
    name = info.filename
    if name.startswith("/") or "\\" in name:
        raise ValueError(f"非法归档路径: {name}")
    parts = Path(name).parts
    if not parts or any(part in {"..", ""} for part in parts):
        raise ValueError(f"非法归档路径: {name}")
    top = parts[0]
    if top not in _ALLOWED_TOP:
        raise ValueError(f"归档包含不允许的目录/文件: {top}")


def inspect_import_archive(archive_path: Path) -> dict[str, Any]:
    if not zipfile.is_zipfile(archive_path):
        raise ValueError("上传文件不是有效的 zip 数据包")
    with zipfile.ZipFile(archive_path) as zf:
        infos = zf.infolist()
        if len(infos) > 20000:
            raise ValueError("数据包文件数量过多")
        manifest = None
        category_stats: dict[str, dict[str, Any]] = {}
        total_size = 0
        for info in infos:
            _validate_zip_info(info)
            name = info.filename
            if name == "manifest.json":
                manifest = json.loads(zf.read(info).decode("utf-8"))
                continue
            if info.is_dir():
                continue
            total_size += info.file_size
            if total_size > 500 * 1024 * 1024:
                raise ValueError("数据包过大（超过 500MB）")
            category = _entry_category(name)
            if not category:
                continue
            row = category_stats.setdefault(
                category, {"key": category, "files": 0, "bytes": 0, "items": []}
            )
            row["files"] += 1
            row["bytes"] += info.file_size
            if len(row["items"]) < 100:
                row["items"].append({"path": name, "bytes": info.file_size})
    if not isinstance(manifest, dict) or manifest.get("format") != TRANSFER_FORMAT:
        raise ValueError("数据包缺少有效的 manifest.json")
    if int(manifest.get("version") or 0) > TRANSFER_VERSION:
        raise ValueError("数据包版本高于当前程序支持的版本")
    if not category_stats:
        raise ValueError("数据包中没有任何可导入的数据")
    categories: list[dict[str, Any]] = []
    for key, meta in EXPORT_CATEGORIES.items():
        row = category_stats.get(key)
        if not row:
            continue
        categories.append(
            {
                **row,
                "label": meta["label"],
                "description": meta["description"],
            }
        )
    return {
        "manifest": manifest,
        "categories": categories,
        "total_files": sum(row["files"] for row in categories),
        "total_bytes": sum(row["bytes"] for row in categories),
    }


def validate_and_extract_import(
    archive_path: Path,
    staging_dir: Path,
    selected_categories: list[str] | None = None,
) -> dict[str, Any]:
    preview = inspect_import_archive(archive_path)
    available = {row["key"] for row in preview["categories"]}
    if selected_categories is None:
        selected = set(available)
    else:
        selected = {str(item).strip() for item in selected_categories if str(item).strip()}
        unknown = selected - set(EXPORT_CATEGORIES)
        if unknown:
            raise ValueError(f"不支持的导入分类: {', '.join(sorted(unknown))}")
        missing = selected - available
        if missing:
            raise ValueError(f"数据包中不包含所选分类: {', '.join(sorted(missing))}")
        if not selected:
            raise ValueError("至少选择一个要导入的数据分类")
    staging_dir = staging_dir.resolve()
    staging_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive_path) as zf:
        for info in zf.infolist():
            _validate_zip_info(info)
            if info.is_dir() or info.filename == "manifest.json":
                continue
            category = _entry_category(info.filename)
            if category not in selected:
                continue
            target = (staging_dir / Path(info.filename)).resolve()
            if not target.is_relative_to(staging_dir):
                raise ValueError(f"非法归档路径: {info.filename}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)
    return preview["manifest"]


def apply_import_staging(staging_dir: Path, data_dir: Path) -> list[str]:
    data_dir = data_dir.resolve()
    staging_dir = staging_dir.resolve()
    replaced: list[str] = []
    for item in sorted(staging_dir.iterdir()):
        if item.name == "manifest.json":
            continue
        target = data_dir / item.name
        if target.exists():
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink()
        shutil.move(str(item), str(target))
        replaced.append(item.name)
    return replaced


def list_cleanup_items(data_dir: Path, limit: int = 2000) -> dict[str, Any]:
    data_dir = data_dir.resolve()
    items: list[dict[str, Any]] = []
    total_bytes = 0
    total_files = 0
    for key in sorted(_CACHE_DIRS):
        base = data_dir / key
        if not base.is_dir():
            continue
        for file_path in sorted(base.rglob("*")):
            if not file_path.is_file():
                continue
            try:
                stat = file_path.stat()
            except OSError:
                continue
            total_files += 1
            total_bytes += stat.st_size
            if len(items) < limit:
                items.append(
                    {
                        "path": file_path.relative_to(data_dir).as_posix(),
                        "category": key,
                        "name": file_path.name,
                        "bytes": stat.st_size,
                        "modified_at": stat.st_mtime,
                    }
                )
    items.sort(key=lambda item: item["modified_at"], reverse=True)
    return {
        "items": items,
        "total_files": total_files,
        "total_bytes": total_bytes,
        "truncated": total_files > len(items),
    }


def cleanup_paths(data_dir: Path, paths: list[str]) -> dict[str, Any]:
    data_dir = data_dir.resolve()
    freed = 0
    removed = 0
    for raw in paths:
        raw_path = str(raw or "").strip()
        if not raw_path:
            continue
        relative = Path(raw_path)
        if relative.is_absolute() or any(part in {"..", ""} for part in relative.parts):
            raise ValueError(f"非法缓存路径: {raw_path}")
        if not relative.parts or relative.parts[0] not in _CACHE_DIRS:
            raise ValueError(f"不允许清理该路径: {raw_path}")
        target = (data_dir / relative).resolve()
        if not target.is_relative_to(data_dir) or not target.is_relative_to(
            data_dir / relative.parts[0]
        ):
            raise ValueError(f"非法缓存路径: {raw_path}")
        if not target.exists():
            continue
        if target.is_dir():
            for item in sorted(target.rglob("*"), key=lambda p: len(p.parts), reverse=True):
                if item.is_file():
                    try:
                        freed += item.stat().st_size
                        item.unlink()
                        removed += 1
                    except OSError:
                        continue
                elif item.is_dir():
                    try:
                        item.rmdir()
                    except OSError:
                        continue
            try:
                target.rmdir()
            except OSError:
                pass
        else:
            try:
                freed += target.stat().st_size
                target.unlink()
                removed += 1
            except OSError:
                continue
    return {"freed_bytes": freed, "removed_files": removed, "paths": list(paths)}


def cleanup_cache(data_dir: Path, targets: list[str]) -> dict[str, Any]:
    data_dir = data_dir.resolve()
    allowed = {"temp", "downloads", "public", "backups"}
    selected = {str(t).strip().lower() for t in targets if str(t).strip()}
    unknown = selected - allowed
    if unknown:
        raise ValueError(f"不支持清理的目标: {', '.join(sorted(unknown))}")
    freed = 0
    removed = 0
    for target in sorted(selected):
        path = (data_dir / target).resolve()
        if not path.is_relative_to(data_dir) or path == data_dir:
            continue
        if target == "backups":
            backups: list[Path] = []
            if path.is_dir():
                backups = sorted(
                    [p for p in path.iterdir() if p.is_file()],
                    key=lambda p: p.stat().st_mtime,
                    reverse=True,
                )
            for item in backups[3:]:
                try:
                    freed += item.stat().st_size
                    item.unlink()
                    removed += 1
                except OSError:
                    continue
            continue
        if not path.exists():
            continue
        if path.is_dir():
            for item in list(path.rglob("*")):
                if item.is_file():
                    try:
                        freed += item.stat().st_size
                        item.unlink()
                        removed += 1
                    except OSError:
                        continue
            for item in sorted(path.rglob("*"), key=lambda p: len(p.parts), reverse=True):
                if item.is_dir():
                    try:
                        item.rmdir()
                    except OSError:
                        continue
        else:
            try:
                freed += path.stat().st_size
                path.unlink()
                removed += 1
            except OSError:
                pass
    return {"freed_bytes": freed, "removed_files": removed, "targets": sorted(selected)}


_PREVIEW_ALLOWED_TOP = {
    "config",
    "context_files",
    "skills",
    "incoming",
    "downloads",
    "public",
    "card_events.jsonl",
    "alice.db",
    "temp",
    "backups",
}
_TEXT_SUFFIXES = {
    ".md",
    ".markdown",
    ".txt",
    ".json",
    ".jsonl",
    ".yaml",
    ".yml",
    ".log",
    ".csv",
    ".tsv",
    ".xml",
    ".html",
    ".css",
    ".js",
    ".ts",
    ".py",
    ".sql",
}
_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
_PREVIEW_MAX_TEXT = 200_000
_PREVIEW_MAX_IMAGE = 5 * 1024 * 1024


def _is_secret_key(key: str) -> bool:
    lower = key.lower()
    return (
        lower
        in {
            "password",
            "password_hash",
            "secret",
            "secret_key",
            "token",
            "api_key",
            "authorization",
        }
        or lower.endswith(("_secret", "_api_key", "_token", "_aes_key"))
        or "password" in lower
    )


def _mask_config_data(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            str(k): "********" if _is_secret_key(str(k)) else _mask_config_data(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_mask_config_data(item) for item in value]
    return value


def _preview_database(db_path: Path) -> dict[str, Any]:
    tables: dict[str, int] = {}
    recent_sessions: list[dict[str, Any]] = []
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
    except Exception as exc:  # noqa: BLE001
        return {"kind": "info", "message": f"无法打开数据库预览: {exc}"}
    try:
        names = [
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            )
        ]
        for name in names:
            try:
                count = conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
                tables[name] = int(count)
            except Exception:
                continue
        if "sessions" in names and "messages" in names:
            rows = conn.execute(
                "SELECT s.id, s.umo, s.title, s.updated_at, "
                "(SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id) AS message_count "
                "FROM sessions s ORDER BY s.updated_at DESC LIMIT 10"
            ).fetchall()
            recent_sessions = [
                {
                    "id": row["id"],
                    "umo": row["umo"],
                    "title": row["title"],
                    "updated_at": row["updated_at"],
                    "messages": row["message_count"],
                }
                for row in rows
            ]
    finally:
        conn.close()
    return {
        "kind": "database",
        "tables": tables,
        "recent_sessions": recent_sessions,
        "content": "",
    }


def _preview_raw_bytes(name: str, raw: bytes, size: int | None = None) -> dict[str, Any]:
    suffix = Path(name).suffix.lower()
    total_size = size if size is not None else len(raw)
    if suffix in _IMAGE_SUFFIXES:
        if len(raw) > _PREVIEW_MAX_IMAGE:
            return {
                "kind": "info",
                "message": f"图片过大（{len(raw)} 字节），超过 5MB 预览上限",
                "size": total_size,
                "mime": mimetypes.guess_type(name)[0]
                if hasattr(mimetypes, "guess_type")
                else "image/png",
            }
        mime = mimetypes.guess_type(name)[0] or "image/png"
        encoded = base64.b64encode(raw).decode()
        return {
            "kind": "image",
            "mime": mime,
            "size": total_size,
            "content": f"data:{mime};base64,{encoded}",
        }
    if suffix in {".yaml", ".yml"} and name.startswith("config/"):
        try:
            data = yaml.safe_load(raw.decode("utf-8")) or {}
            masked = _mask_config_data(data)
            return {
                "kind": "yaml",
                "size": total_size,
                "content": yaml.safe_dump(masked, allow_unicode=True, sort_keys=False),
            }
        except Exception:
            pass
    if suffix in _TEXT_SUFFIXES or suffix in {".jsonl"}:
        truncated = len(raw) > _PREVIEW_MAX_TEXT
        text = raw[:_PREVIEW_MAX_TEXT].decode("utf-8", errors="replace")
        if truncated:
            text += f"\n\n…（内容过长，仅预览前 {_PREVIEW_MAX_TEXT} 字节）"
        if suffix == ".json":
            try:
                parsed = json.loads(text)
                text = json.dumps(parsed, ensure_ascii=False, indent=2)
            except Exception:
                pass
        kind = (
            "markdown"
            if suffix in {".md", ".markdown"}
            else ("json" if suffix == ".json" else "text")
        )
        return {"kind": kind, "content": text, "size": total_size, "truncated": truncated}
    mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
    return {
        "kind": "info",
        "message": "二进制文件不支持内容预览",
        "size": total_size,
        "mime": mime,
    }


def _resolve_preview_path(data_dir: Path, relative_path: str) -> Path:
    data_dir = data_dir.resolve()
    raw = str(relative_path or "").strip()
    relative = Path(raw)
    if not raw or relative.is_absolute() or any(part in {"..", ""} for part in relative.parts):
        raise ValueError("非法预览路径")
    if not relative.parts or relative.parts[0] not in _PREVIEW_ALLOWED_TOP:
        raise ValueError("不允许预览该路径")
    target = (data_dir / relative).resolve()
    if not target.is_relative_to(data_dir):
        raise ValueError("非法预览路径")
    return target


def preview_file_content(data_dir: Path, relative_path: str) -> dict[str, Any]:
    data_dir = data_dir.resolve()
    raw = str(relative_path or "").strip()
    if raw == "alice.db":
        db_path = data_dir / "alice.db"
        if not db_path.is_file():
            raise ValueError("数据库文件不存在")
        return {"path": raw, "size": db_path.stat().st_size, **_preview_database(db_path)}
    target = _resolve_preview_path(data_dir, raw)
    if not target.is_file():
        raise ValueError("文件不存在")
    if target.name == "alice.db":
        return {"path": raw, "size": target.stat().st_size, **_preview_database(target)}
    if target.stat().st_size > 50 * 1024 * 1024:
        return {
            "path": raw,
            "size": target.stat().st_size,
            "kind": "info",
            "message": "文件过大（超过 50MB），不支持内容预览",
        }
    raw_bytes = target.read_bytes()
    result = _preview_raw_bytes(raw, raw_bytes)
    return {"path": raw, **result}


def preview_archive_entry(archive_path: Path, relative_path: str) -> dict[str, Any]:
    raw_path = str(relative_path or "").strip()
    relative = Path(raw_path)
    if not raw_path or relative.is_absolute() or any(part in {"..", ""} for part in relative.parts):
        raise ValueError("非法预览路径")
    if not relative.parts or relative.parts[0] not in _PREVIEW_ALLOWED_TOP:
        raise ValueError("不允许预览该路径")
    if not zipfile.is_zipfile(archive_path):
        raise ValueError("上传文件不是有效的 zip 数据包")
    with zipfile.ZipFile(archive_path) as zf:
        try:
            info = zf.getinfo(raw_path)
        except KeyError as exc:
            raise ValueError("数据包中不存在该文件") from exc
        _validate_zip_info(info)
        if info.file_size > 50 * 1024 * 1024:
            return {
                "path": raw_path,
                "size": info.file_size,
                "kind": "info",
                "message": "文件过大（超过 50MB），不支持内容预览",
            }
        raw = zf.read(info)
    if raw_path == "alice.db":
        with tempfile.NamedTemporaryFile(
            prefix="alice_preview_db_", suffix=".db", delete=False
        ) as tmp:
            tmp.write(raw)
            db_path = Path(tmp.name)
        try:
            result = _preview_database(db_path)
        finally:
            db_path.unlink(missing_ok=True)
        return {"path": raw_path, "size": len(raw), **result}
    return {"path": raw_path, **_preview_raw_bytes(raw_path, raw, len(raw))}
