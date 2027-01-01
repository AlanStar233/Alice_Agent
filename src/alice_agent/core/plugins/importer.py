"""Plugin folder / zip parsing and installation."""

from __future__ import annotations

import base64
import io
import json
import re
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any

PLUGIN_ID_RE = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")
MAX_FILES = 2000
MAX_TOTAL_BYTES = 20 * 1024 * 1024


def _safe_rel(path: str) -> str:
    raw = str(path or "").replace("\\", "/").strip()
    if not raw or raw.startswith("/") or ".." in Path(raw).parts:
        raise ValueError(f"非法文件路径: {path}")
    parts = [p for p in Path(raw).parts if p not in {"", "."}]
    if not parts:
        raise ValueError(f"非法文件路径: {path}")
    return "/".join(parts)


def _parse_manifest(manifest: Any, folder_name: str, files: dict[str, bytes]) -> dict[str, Any]:
    if not isinstance(manifest, dict):
        raise ValueError("plugin.json 必须是 JSON 对象")
    plugin_id = str(manifest.get("id") or folder_name or "").strip()
    if not PLUGIN_ID_RE.fullmatch(plugin_id):
        raise ValueError("插件 id 只能包含字母、数字、下划线、短横线，最长 64 字符")
    entry = _safe_rel(str(manifest.get("entry") or "plugin.py"))
    if entry not in files:
        raise ValueError(f"插件入口文件不存在: {entry}")
    if not entry.endswith(".py"):
        raise ValueError("插件入口必须是 .py 文件")
    schema = manifest.get("config_schema") or []
    if not isinstance(schema, list):
        raise ValueError("config_schema 必须是数组")
    normalized_schema: list[dict[str, Any]] = []
    for field in schema:
        if not isinstance(field, dict) or not str(field.get("key") or "").strip():
            raise ValueError("config_schema 每项需要包含 key")
        item = dict(field)
        key = str(item["key"]).strip()
        item["key"] = key
        item.setdefault("type", "string")
        item.setdefault("label", key)
        item.setdefault("default", "")
        normalized_schema.append(item)
    defaults = manifest.get("defaults") or {}
    if not isinstance(defaults, dict):
        raise ValueError("defaults 必须是对象")
    normalized = {
        "id": plugin_id,
        "name": str(manifest.get("name") or plugin_id),
        "version": str(manifest.get("version") or "0.0.0"),
        "description": str(manifest.get("description") or ""),
        "entry": entry,
        "enabled": bool(manifest.get("enabled", True)),
        "defaults": defaults,
        "config_schema": normalized_schema,
    }
    return normalized


def _choose_root(entries: dict[str, bytes]) -> tuple[str, str]:
    manifests = [path for path in entries if Path(path).name == "plugin.json"]
    if not manifests:
        raise ValueError("未找到 plugin.json（插件清单）")
    manifests.sort(key=lambda p: (len(Path(p).parts), p))
    manifest_path = manifests[0]
    root = str(Path(manifest_path).parent)
    if root == ".":
        root = ""
    if not root:
        return "", manifest_path
    prefix = root.rstrip("/") + "/"
    if any(path.startswith(prefix) and Path(path).name == "plugin.json" for path in manifests[1:]):
        raise ValueError("检测到多个插件根目录，请只上传一个插件")
    return prefix, manifest_path


def parse_zip_bytes(data: bytes) -> dict[str, Any]:
    if not data:
        raise ValueError("上传文件为空")
    if len(data) > MAX_TOTAL_BYTES:
        raise ValueError("插件包过大（最多 20MB）")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ValueError("上传文件不是有效的 zip") from exc
    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_FILES:
            raise ValueError("插件包文件数量过多")
        all_entries: dict[str, bytes] = {}
        total = 0
        for info in infos:
            if info.is_dir():
                continue
            name = _safe_rel(info.filename)
            if any(
                part in {"__MACOSX", ".DS_Store"} or part.startswith(".") and part != ".env"
                for part in Path(name).parts
            ):
                if "__MACOSX" in name or Path(name).name == ".DS_Store":
                    continue
            total += info.file_size
            if total > MAX_TOTAL_BYTES:
                raise ValueError("插件包解压后过大（最多 20MB）")
            all_entries[name] = zf.read(info)
    prefix, manifest_path = _choose_root(all_entries)
    files = {
        path[len(prefix) :]: content
        for path, content in all_entries.items()
        if not prefix or path.startswith(prefix)
    }
    manifest_name = manifest_path[len(prefix) :]
    manifest = json.loads(files[manifest_name].decode("utf-8"))
    folder_name = Path(prefix.rstrip("/")).name if prefix else "plugin"
    normalized = _parse_manifest(manifest, folder_name, files)
    return _preview(normalized, files, "zip")


def parse_folder_payload(folder_name: str, raw_files: list[dict[str, Any]]) -> dict[str, Any]:
    clean_folder = str(folder_name or "").strip()
    if not clean_folder:
        raise ValueError("缺少插件文件夹名")
    entries: dict[str, bytes] = {}
    total = 0
    if len(raw_files) > MAX_FILES:
        raise ValueError("插件文件夹文件数量过多")
    for item in raw_files:
        if not isinstance(item, dict):
            continue
        path = _safe_rel(str(item.get("path") or ""))
        parts = Path(path).parts
        if parts and parts[0] == clean_folder:
            path = "/".join(parts[1:])
        if not path:
            continue
        try:
            content = base64.b64decode(str(item.get("content_base64") or ""))
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"文件内容解码失败: {path}") from exc
        total += len(content)
        if total > MAX_TOTAL_BYTES:
            raise ValueError("插件文件夹内容过大（最多 20MB）")
        entries[path] = content
    if not entries:
        raise ValueError("没有收到有效的插件文件")
    if "plugin.json" not in entries:
        raise ValueError("未找到 plugin.json（插件清单）")
    manifest = json.loads(entries["plugin.json"].decode("utf-8"))
    normalized = _parse_manifest(manifest, clean_folder, entries)
    return _preview(normalized, entries, "folder")


def _preview(manifest: dict[str, Any], files: dict[str, bytes], source: str) -> dict[str, Any]:
    return {
        "manifest": manifest,
        "source_format": source,
        "files": sorted(files.keys()),
        "file_count": len(files),
        "total_bytes": sum(len(v) for v in files.values()),
        "_files": files,
    }


def public_preview(parsed: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in parsed.items() if key != "_files"}


def install_parsed(plugins_dir: Path, parsed: dict[str, Any]) -> Path:
    manifest = parsed["manifest"]
    files: dict[str, bytes] = parsed["_files"]
    plugins_dir.mkdir(parents=True, exist_ok=True)
    target = plugins_dir / manifest["id"]
    existing_config = target / "config.json"
    preserved_config = existing_config.read_bytes() if existing_config.is_file() else None
    staging = Path(tempfile.mkdtemp(prefix="plugin_install_", dir=str(plugins_dir)))
    try:
        for rel, content in files.items():
            safe = _safe_rel(rel)
            dest = (staging / safe).resolve()
            if not dest.is_relative_to(staging.resolve()):
                raise ValueError(f"非法插件路径: {rel}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(content)
        if preserved_config is not None and not (staging / "config.json").exists():
            (staging / "config.json").write_bytes(preserved_config)
        if target.exists():
            shutil.rmtree(target)
        shutil.move(str(staging), str(target))
        return target
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
