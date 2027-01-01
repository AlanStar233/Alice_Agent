"""Built-in safe tools (no local command execution in MVP)."""

from __future__ import annotations

import asyncio
import base64
import mimetypes
import re
import shutil
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import aiohttp

from alice_agent.core.agent.tools.base import FunctionTool, ToolContext, ToolResult
from alice_agent.core.events.models import File, Image, TemplateCard
from alice_agent.core.skills.loader import discover_skills, list_skill_files, read_skill_file
from alice_agent.core.utils.trust import filter_trusted_skills

_SKIP_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "__pycache__",
    "dist",
    ".pytest_cache",
    ".ruff_cache",
}


def _workspace_path(ctx: ToolContext, raw_path: str | None = None) -> Path:
    workspace = Path(ctx.workspace).resolve()
    raw = (raw_path or ".").strip() or "."
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = workspace / path
    resolved = path.resolve()
    if not resolved.is_relative_to(workspace):
        raise PermissionError(f"路径超出工作目录范围: {raw}")
    return resolved


async def read_file(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    path = _workspace_path(ctx, str(args.get("path") or ""))
    if not path.is_file():
        return ToolResult(content=f"文件不存在: {args.get('path')}", is_error=True)
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return ToolResult(content=f"读取失败: {exc}", is_error=True)
    lines = text.splitlines()
    start = max(1, int(args.get("offset") or 1))
    limit = max(1, min(int(args.get("limit") or 400), 2000))
    chunk = lines[start - 1 : start - 1 + limit]
    header = f"[{path.relative_to(ctx.workspace.resolve())}] lines {start}-{start + len(chunk) - 1} / {len(lines)}"
    body = "\n".join(chunk)
    return ToolResult(content=f"{header}\n{body}")


async def list_dir(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    path = _workspace_path(ctx, str(args.get("path") or "."))
    if not path.is_dir():
        return ToolResult(content=f"目录不存在: {args.get('path')}", is_error=True)
    entries = []
    for child in sorted(path.iterdir(), key=lambda p: p.name.lower()):
        if child.name in _SKIP_DIRS:
            continue
        entries.append(child.name + ("/" if child.is_dir() else ""))
    rel = path.relative_to(ctx.workspace.resolve())
    return ToolResult(content=f"[{rel}]\n" + "\n".join(entries))


async def search_text(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    pattern = str(args.get("pattern") or "")
    if not pattern:
        return ToolResult(content="pattern 必填", is_error=True)
    try:
        regex = re.compile(pattern)
    except re.error as exc:
        return ToolResult(content=f"正则表达式无效: {exc}", is_error=True)
    base = _workspace_path(ctx, str(args.get("path") or "."))
    max_results = max(1, min(int(args.get("max_results") or 20), 1000))
    results: list[str] = []
    has_more = False
    files = [base] if base.is_file() else sorted(base.rglob("*"))
    for file_path in files:
        if not file_path.is_file():
            continue
        if any(part in _SKIP_DIRS for part in file_path.parts):
            continue
        try:
            if file_path.stat().st_size > 1_000_000:
                continue
            text = file_path.read_text(encoding="utf-8", errors="strict")
        except (OSError, UnicodeDecodeError):
            continue
        for line_no, line in enumerate(text.splitlines(), start=1):
            match = regex.search(line)
            if not match:
                continue
            rel = file_path.relative_to(ctx.workspace.resolve())
            # Show context around the actual match instead of truncating long lines
            # (single-line JSON payloads would otherwise hide the matched field).
            start = max(0, match.start() - 100)
            end = min(len(line), match.end() + 180)
            snippet = line[start:end].strip()
            if start > 0:
                snippet = "…" + snippet
            if end < len(line):
                snippet = snippet + "…"
            if len(results) >= max_results:
                has_more = True
                break
            results.append(f"{rel}:{line_no}: {snippet}")
        if has_more:
            break
    if not results and not has_more:
        return ToolResult(content="未找到匹配内容")
    content = "\n".join(results)
    if has_more:
        content += f"\n...[more results truncated; max_results={max_results}]"
    return ToolResult(content=content)


async def attach_image(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    """Attach an image URL or workspace file to the final reply (text + image)."""
    source = str(args.get("source") or args.get("url") or args.get("path") or "").strip()
    if not source:
        return ToolResult(content="缺少 source（图片 URL、data:image 或工作区路径）", is_error=True)
    if source.startswith(("http://", "https://")):
        return ToolResult(
            content=f"已将图片加入回复附件：{source[:200]}",
            images=[Image(url=source, mime_type=str(args.get("mime_type") or "image/png"))],
        )
    if source.startswith("data:image/"):
        return ToolResult(
            content="已将 data URL 图片加入回复附件",
            images=[Image(base64=source, mime_type="image/png")],
        )
    try:
        path = _workspace_path(ctx, source)
    except PermissionError as exc:
        return ToolResult(content=str(exc), is_error=True)
    if not path.is_file():
        return ToolResult(content=f"图片文件不存在: {source}", is_error=True)
    mime = mimetypes.guess_type(path.name)[0] or ""
    if not mime.startswith("image/"):
        return ToolResult(content=f"不是图片文件: {source}", is_error=True)
    if path.stat().st_size > 10_000_000:
        return ToolResult(content="图片过大（最多 10MB）", is_error=True)
    data = base64.b64encode(path.read_bytes()).decode()
    rel = path.relative_to(ctx.workspace.resolve())
    return ToolResult(
        content=f"已将本地图片加入回复附件：{rel}",
        images=[Image(base64=data, mime_type=mime)],
    )


async def generate_image(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    """Generate images from a text prompt using the configured image model."""
    prompt = str(args.get("prompt") or "").strip()
    if not prompt:
        return ToolResult(content="缺少 prompt（图像描述）", is_error=True)
    pm = getattr(ctx, "provider_manager", None)
    if pm is None or not hasattr(pm, "generate_images"):
        return ToolResult(content="Provider 管理器不可用", is_error=True)
    size = str(args.get("size") or "1024x1024")
    try:
        images = await pm.generate_images(
            prompt,
            size=size,
            n=1,
            model_id=str(args.get("model_id") or "").strip() or None,
        )
    except Exception as exc:  # noqa: BLE001
        return ToolResult(content=f"图像生成失败: {exc}", is_error=True)
    if not images:
        return ToolResult(content="图像生成接口未返回图片", is_error=True)
    return ToolResult(
        content=f"已生成 {len(images)} 张图片并加入回复附件",
        images=[Image(base64=data_url, mime_type="image/png") for data_url in images],
    )


async def transcribe_audio(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    """Transcribe a workspace audio file using the configured ASR model."""
    raw = str(args.get("path") or args.get("source") or "").strip()
    if not raw:
        return ToolResult(content="缺少 path（工作区音频文件路径）", is_error=True)
    try:
        path = _workspace_path(ctx, raw)
    except PermissionError as exc:
        return ToolResult(content=str(exc), is_error=True)
    if not path.is_file():
        return ToolResult(content=f"音频文件不存在: {raw}", is_error=True)
    if path.stat().st_size > 25 * 1024 * 1024:
        return ToolResult(content="音频文件过大（最多 25MB）", is_error=True)
    pm = getattr(ctx, "provider_manager", None)
    if pm is None:
        return ToolResult(content="Provider 管理器不可用", is_error=True)
    try:
        text = await pm.transcribe_audio(
            path.read_bytes(),
            path.name,
            language=str(args.get("language") or "").strip() or None,
        )
    except Exception as exc:  # noqa: BLE001
        return ToolResult(content=f"语音转写失败: {exc}", is_error=True)
    return ToolResult(content=str(text or "（无识别结果）"))


async def attach_card(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    """Attach a WeCom template card to the final reply (text_notice / news_notice)."""
    title = str(args.get("title") or "").strip()
    if not title:
        return ToolResult(content="缺少 title（卡片主标题）", is_error=True)
    card_type = str(args.get("card_type") or "text_notice").strip()
    if card_type not in {"text_notice", "news_notice", "button_interaction"}:
        return ToolResult(
            content="card_type 仅支持 text_notice、news_notice 或 button_interaction",
            is_error=True,
        )
    image_url = str(args.get("image_url") or args.get("image") or "").strip()
    if card_type == "news_notice" and not image_url:
        return ToolResult(content="news_notice 卡片需要 image_url", is_error=True)
    if image_url and not image_url.startswith(("http://", "https://")):
        return ToolResult(content="image_url 必须是 http(s) 地址", is_error=True)
    card: dict[str, Any] = {
        "card_type": card_type,
        "main_title": {"title": title},
    }
    desc = str(args.get("desc") or "").strip()
    if desc:
        card["main_title"]["desc"] = desc
    sub_title = str(args.get("sub_title") or args.get("sub_title_text") or "").strip()
    if sub_title:
        card["sub_title_text"] = sub_title
    emphasis = args.get("emphasis_content")
    if isinstance(emphasis, dict) and emphasis:
        card["emphasis_content"] = emphasis
    if card_type == "news_notice":
        aspect = float(args.get("aspect_ratio") or 1.777)
        card["card_image"] = {"url": image_url, "aspect_ratio": aspect}
    if card_type == "button_interaction":
        raw_buttons = args.get("buttons")
        if not isinstance(raw_buttons, list) or not raw_buttons:
            return ToolResult(
                content="button_interaction 卡片需要 buttons 列表（1~6 个按钮）",
                is_error=True,
            )
        buttons: list[dict[str, Any]] = []
        for raw in raw_buttons[:6]:
            if not isinstance(raw, dict):
                continue
            text = str(raw.get("text") or "").strip()
            key = str(raw.get("key") or "").strip()
            if not text or not key:
                return ToolResult(
                    content="每个按钮需要 text 和 key；key 最长 1024 字节", is_error=True
                )
            buttons.append(
                {
                    "text": text[:40],
                    "key": key[:256],
                    "style": int(raw.get("style") or 1),
                }
            )
        if not buttons:
            return ToolResult(content="buttons 中没有有效按钮", is_error=True)
        task_id = str(args.get("task_id") or f"task_{uuid.uuid4().hex[:16]}")
        if not re.fullmatch(r"[A-Za-z0-9_\-@]{1,128}", task_id):
            return ToolResult(
                content="task_id 只能包含字母、数字和 _-@，最长 128 字节", is_error=True
            )
        card["task_id"] = task_id
        card["button_list"] = buttons
        return ToolResult(
            content=f"已创建企业微信按钮交互卡片：{title}（task_id={task_id}）",
            cards=[TemplateCard(card=card)],
        )
    url = str(args.get("url") or args.get("link") or "").strip()
    if not url:
        return ToolResult(
            content="企业微信模板卡片需要 url（卡片点击跳转链接，必须为 http(s) 地址）",
            is_error=True,
        )
    if not url.startswith(("http://", "https://")):
        return ToolResult(content="url 必须是 http(s) 地址", is_error=True)
    card["card_action"] = {"type": 1, "url": url}
    return ToolResult(
        content=f"已创建企业微信模板卡片：{card_type} / {title}",
        cards=[TemplateCard(card=card)],
    )


_YT_DLP_BIN = shutil.which("yt-dlp") or "yt-dlp"
_BVID_RE = re.compile(r"BV[0-9A-Za-z]{10}")


async def _run_ytdlp(url: str, quality: int, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    template = str(out_dir / "%(id)s_%(title).80s.%(ext)s")
    fmt = (
        f"bv*[height<={quality}][ext=mp4][vcodec^=avc1]+ba[ext=m4a]/"
        f"bv*[height<={quality}][ext=mp4]+ba[ext=m4a]/"
        f"b[height<={quality}][ext=mp4]/b[height<={quality}]/b"
    )
    cmd = [
        _YT_DLP_BIN,
        "--no-playlist",
        "--no-progress",
        "--no-warnings",
        "--merge-output-format",
        "mp4",
        "-f",
        fmt,
        "--print",
        "after_move:filepath",
        "-o",
        template,
        url,
    ]
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=180)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        raise RuntimeError("视频下载超时（180s）") from None
    out = stdout.decode("utf-8", errors="replace").strip().splitlines()
    err = stderr.decode("utf-8", errors="replace").strip()
    if proc.returncode != 0:
        raise RuntimeError(f"yt-dlp 下载失败: {err[-500:] or 'unknown error'}")
    candidate = Path(out[-1].strip()) if out else None
    if candidate and candidate.is_file():
        return candidate
    files = sorted(out_dir.glob("*"), key=lambda p: p.stat().st_mtime, reverse=True)
    if files:
        return files[0]
    raise RuntimeError("下载完成但未找到视频文件")


_FFMPEG_BIN = shutil.which("ffmpeg") or "ffmpeg"
_WECOM_MEDIA_MAX_BYTES = 29_000_000


def _validate_bili_media_url(url: str) -> None:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("媒体 URL 必须是 http(s)")
    allowed = ("bilivideo.com", "hdslb.com", "bilibili.com")
    if not any(host == item or host.endswith(f".{item}") for item in allowed):
        raise ValueError(f"不支持的媒体域名: {host}")


async def _fetch_url_to_file(url: str, path: Path, max_bytes: int = 60 * 1024 * 1024) -> None:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
        ),
        "Referer": "https://www.bilibili.com/",
    }
    timeout = aiohttp.ClientTimeout(total=120)
    written = 0
    async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
        async with session.get(url) as response:
            if response.status != 200:
                raise RuntimeError(f"HTTP {response.status}")
            with path.open("wb") as fh:
                async for chunk in response.content.iter_chunked(256 * 1024):
                    written += len(chunk)
                    if written > max_bytes:
                        raise RuntimeError("媒体文件超过 60MB 上限")
                    fh.write(chunk)


async def _download_direct_media(video_url: str, audio_url: str, out_path: Path) -> Path:
    _validate_bili_media_url(video_url)
    if audio_url:
        _validate_bili_media_url(audio_url)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex[:8]
    video_part = out_path.parent / f".{out_path.stem}_{token}_v.m4s"
    audio_part = out_path.parent / f".{out_path.stem}_{token}_a.m4s"
    try:
        await _fetch_url_to_file(video_url, video_part)
        if audio_url:
            await _fetch_url_to_file(audio_url, audio_part)
            cmd = [
                _FFMPEG_BIN,
                "-y",
                "-loglevel",
                "error",
                "-i",
                str(video_part),
                "-i",
                str(audio_part),
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                str(out_path),
            ]
        else:
            cmd = [
                _FFMPEG_BIN,
                "-y",
                "-loglevel",
                "error",
                "-i",
                str(video_part),
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                str(out_path),
            ]
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            _, stderr = await asyncio.wait_for(proc.communicate(), timeout=120)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            raise RuntimeError("ffmpeg 合并超时") from None
        if proc.returncode != 0:
            raise RuntimeError(
                f"ffmpeg 合并失败: {stderr.decode('utf-8', errors='replace')[-400:]}"
            )
        return out_path
    finally:
        for part in (video_part, audio_part):
            try:
                part.unlink(missing_ok=True)
            except OSError:
                pass


async def _shrink_video(path: Path, max_bytes: int) -> Path | None:
    """Transcode a video to fit under WeCom's media size limit."""
    attempts = [
        ("-2:360", "28", "80k"),
        ("-2:240", "32", "64k"),
    ]
    token = uuid.uuid4().hex[:6]
    target = path.with_name(f".{path.stem}_{token}_small.mp4")
    for scale, crf, audio_bitrate in attempts:
        cmd = [
            _FFMPEG_BIN,
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(path),
            "-vf",
            f"scale={scale}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            crf,
            "-c:a",
            "aac",
            "-b:a",
            audio_bitrate,
            "-movflags",
            "+faststart",
            str(target),
        ]
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            _, stderr = await asyncio.wait_for(proc.communicate(), timeout=240)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            continue
        if proc.returncode != 0:
            continue
        if target.is_file() and target.stat().st_size <= max_bytes:
            path.unlink(missing_ok=True)
            target.replace(path)
            return path
        target.unlink(missing_ok=True)
    return None


async def download_video(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    """Download a Bilibili video (yt-dlp or direct track URLs) and attach to reply."""
    video_url = str(args.get("video_url") or "").strip()
    audio_url = str(args.get("audio_url") or "").strip()
    source = str(args.get("source") or args.get("bvid") or args.get("url") or "").strip()
    if not video_url and not source:
        return ToolResult(
            content="缺少 source（BV 号/视频链接）或 video_url/audio_url",
            is_error=True,
        )
    match = _BVID_RE.search(source) if source else None
    if video_url:
        url = video_url
    elif match:
        url = f"https://www.bilibili.com/video/{match.group(0)}"
    elif source.startswith(("http://", "https://")) and any(
        host in source for host in ("bilibili.com", "b23.tv", "bilibili.tv")
    ):
        url = source
    else:
        return ToolResult(
            content="仅支持 Bilibili BV 号或 bilibili.com / b23.tv 视频链接", is_error=True
        )
    try:
        quality = int(args.get("quality") or 480)
    except (TypeError, ValueError):
        quality = 480
    if quality not in {360, 480, 720}:
        quality = 480
    try:
        max_mb = float(args.get("max_size_mb") or 27)
    except (TypeError, ValueError):
        max_mb = 27.0
    max_mb = max(1.0, min(max_mb, 27.65))
    max_bytes = min(int(max_mb * 1024 * 1024), _WECOM_MEDIA_MAX_BYTES)
    root = Path(ctx.workspace).resolve()
    out_dir = root / "data" / "downloads"
    try:
        if video_url:
            raw_name = str(args.get("filename") or "").strip()
            clean_name = Path(raw_name).name if raw_name else ""
            if not clean_name:
                clean_name = f"{match.group(0) if match else 'bilibili_video'}.mp4"
            if not Path(clean_name).suffix:
                clean_name += ".mp4"
            target = out_dir / clean_name
            if target.exists():
                target = out_dir / f"{target.stem}_{uuid.uuid4().hex[:6]}{target.suffix}"
            path = await _download_direct_media(video_url, audio_url, target)
        else:
            path = await _run_ytdlp(url, quality, out_dir)
    except Exception as exc:  # noqa: BLE001
        return ToolResult(content=f"视频下载失败: {exc}", is_error=True)
    resolved = path.resolve()
    if not resolved.is_relative_to(root):
        return ToolResult(content="下载文件路径超出工作区范围", is_error=True)
    size_bytes = resolved.stat().st_size
    if size_bytes > max_bytes:
        shrunk = await _shrink_video(resolved, max_bytes)
        if shrunk is None:
            return ToolResult(
                content=(
                    f"视频文件过大（{size_bytes / 1024 / 1024:.1f} MB，"
                    f"企业微信上限 {_WECOM_MEDIA_MAX_BYTES} 字节），"
                    "自动压缩也未能压到限制内，请换更短的视频或更低清晰度"
                ),
                is_error=True,
            )
        resolved = shrunk
        size_bytes = resolved.stat().st_size
    size_mb = size_bytes / (1024 * 1024)
    rel = resolved.relative_to(root).as_posix()
    display_name = resolved.name
    return ToolResult(
        content=(f"视频已下载并加入回复附件：{display_name}（{size_mb:.1f} MB，来源 {url}）"),
        files=[File(file=rel, name=display_name)],
    )


async def attach_file(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    """Attach a workspace file to the final reply as a downloadable file message."""
    raw = str(args.get("path") or args.get("source") or "").strip()
    if not raw:
        return ToolResult(content="缺少 path（工作区文件路径）", is_error=True)
    try:
        path = _workspace_path(ctx, raw)
    except PermissionError as exc:
        return ToolResult(content=str(exc), is_error=True)
    if not path.is_file():
        return ToolResult(content=f"文件不存在: {raw}", is_error=True)
    size = path.stat().st_size
    if size > 50 * 1024 * 1024:
        return ToolResult(content="文件过大（最多 50MB）", is_error=True)
    name = Path(str(args.get("name") or path.name)).name or path.name
    rel = path.relative_to(ctx.workspace.resolve()).as_posix()
    return ToolResult(
        content=f"已将文件加入回复附件：{rel}",
        files=[File(file=rel, name=name)],
    )


async def read_skill(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    name = str(args.get("name") or "").strip()
    if not name:
        return ToolResult(content="name 必填", is_error=True)
    skills_cfg = (ctx.config_manager.get("skills", {}) if ctx.config_manager else {}) or {}
    root = ctx.config_manager.root if ctx.config_manager else ctx.workspace
    skills = discover_skills(root, skills_cfg.get("directories") or [])
    skills = (
        filter_trusted_skills(ctx.config_manager, skills, ctx.workspace)
        if ctx.config_manager
        else skills
    )
    skill = next((s for s in skills if s.name == name), None)
    if skill is None:
        available = ", ".join(s.name for s in skills) or "（无）"
        return ToolResult(content=f"未找到 Skill: {name}。可用 Skills: {available}", is_error=True)
    file_arg = str(args.get("file") or "").strip()
    try:
        text = read_skill_file(skill, file_arg or "SKILL.md")
    except FileNotFoundError:
        files = list_skill_files(skill)
        listing = "\n".join(f"- {item['path']} ({item['size']} bytes)" for item in files[:100])
        return ToolResult(
            content=f"Skill 中未找到文件: {file_arg}\n可用文件：\n{listing}",
            is_error=True,
        )
    except (OSError, ValueError) as exc:
        return ToolResult(content=f"读取 Skill 失败: {exc}", is_error=True)
    if file_arg:
        return ToolResult(content=f"[{skill.name}/{file_arg}]\n{text}")
    files = [item for item in list_skill_files(skill) if not item["is_entry"]]
    if files:
        listing = "\n".join(f"- {item['path']}" for item in files[:100])
        text = f"{text}\n\n[Skill companion files — call read_skill with file=<path>]\n{listing}"
    return ToolResult(content=text)


async def set_chat_alias(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    alias = str(args.get("alias") or "").strip()
    if not alias:
        return ToolResult(content="alias 必填（用户昵称或群聊名称）", is_error=True)
    if len(alias) > 80:
        return ToolResult(content="alias 过长（最多 80 字符）", is_error=True)
    event = ctx.event
    config_manager = ctx.config_manager
    if event is None or config_manager is None or not hasattr(config_manager, "set_umo_alias"):
        return ToolResult(content="当前上下文无法设置别名", is_error=True)
    target = str(args.get("target") or "conversation").strip().lower()
    if target not in {"conversation", "sender", "group"}:
        return ToolResult(content="target 只能是 conversation / sender / group", is_error=True)
    message_type = getattr(getattr(event, "message_obj", None), "message_type", "friend")
    sender_id = str(event.get_sender_id() or "")
    try:
        platform = str(event.get_platform_name() or "")
        bot_id = str(event.get_platform_id() or "")
    except Exception:
        platform, bot_id = "", ""
    if target == "group":
        if message_type != "group":
            return ToolResult(content="当前不是群聊，无法设置群聊别名", is_error=True)
        target_umo = event.unified_msg_origin
    elif target == "sender":
        if message_type == "group" and sender_id:
            target_umo = f"{platform}:{bot_id}:friend:{sender_id}"
        else:
            target_umo = event.unified_msg_origin
    else:
        target_umo = event.unified_msg_origin
    try:
        config_manager.set_umo_alias(target_umo, alias)
    except Exception as exc:  # noqa: BLE001
        return ToolResult(content=f"保存别名失败: {exc}", is_error=True)
    trace_id = str(getattr(event, "trace_id", "") or "")
    if ctx.session_store is not None:
        try:
            if trace_id:
                await ctx.session_store.record_trace(
                    trace_id,
                    "chat_alias_set",
                    {
                        "target": target,
                        "umo": target_umo,
                        "alias": alias,
                        "sender_id": sender_id,
                    },
                )
            if hasattr(ctx.session_store, "record_audit"):
                await ctx.session_store.record_audit(
                    "chat_alias_set",
                    target=target_umo,
                    detail={
                        "alias": alias,
                        "target": target,
                        "umo": event.unified_msg_origin,
                        "sender_id": sender_id,
                        "trace_id": trace_id,
                    },
                    actor="agent",
                )
        except Exception:
            pass
    label = {"conversation": "当前会话", "sender": "当前发送者", "group": "当前群聊"}[target]
    return ToolResult(content=f"已保存{label}别名：{alias}（{target_umo}）")


def build_builtin_tools() -> list[FunctionTool]:
    return [
        FunctionTool(
            name="read_file",
            description="Read a text file inside the workspace with optional line offset/limit.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Workspace-relative file path"},
                    "offset": {
                        "type": "integer",
                        "description": "1-based start line",
                        "minimum": 1,
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Number of lines to read",
                        "minimum": 1,
                    },
                },
                "required": ["path"],
            },
            fn=read_file,
        ),
        FunctionTool(
            name="list_dir",
            description="List files and directories inside the workspace.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Workspace-relative directory path",
                        "default": ".",
                    }
                },
            },
            fn=list_dir,
        ),
        FunctionTool(
            name="search_text",
            description="Search workspace text files by regular expression and return path:line matches.",
            parameters={
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Python regular expression"},
                    "path": {
                        "type": "string",
                        "description": "Workspace-relative base path",
                        "default": ".",
                    },
                    "max_results": {"type": "integer", "description": "Max matches", "default": 20},
                },
                "required": ["pattern"],
            },
            fn=search_text,
        ),
        FunctionTool(
            name="read_skill",
            description=(
                "Load the full SKILL.md instructions for a named skill when the task requires it. "
                "If the skill references companion files, pass file=<relative path> to read one."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "Skill name from the Available skills list",
                    },
                    "file": {
                        "type": "string",
                        "description": "Optional companion file path inside the skill directory",
                    },
                },
                "required": ["name"],
            },
            fn=read_skill,
        ),
        FunctionTool(
            name="attach_image",
            description=(
                "Attach an image to your final reply so the user sees it together with your text. "
                "Use this whenever asked to show/display an image, cover, picture, chart or screenshot. "
                "Pass an http(s) image URL, data:image URL, or workspace-relative file path."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "source": {
                        "type": "string",
                        "description": "http(s) image URL, data:image URL, or workspace-relative file path",
                    }
                },
                "required": ["source"],
            },
            fn=attach_image,
        ),
        FunctionTool(
            name="attach_file",
            description=(
                "Attach a local workspace file to your final reply so the user can download it. "
                "Use this when asked to send/export a document, report, spreadsheet, archive or other file. "
                "Pass a workspace-relative file path and an optional display filename."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Workspace-relative file path"},
                    "name": {
                        "type": "string",
                        "description": "Optional display filename shown to the user",
                    },
                },
                "required": ["path"],
            },
            fn=attach_file,
        ),
        FunctionTool(
            name="attach_card",
            description=(
                "Attach a WeCom template card to your final reply for a polished structured message. "
                "Supports text_notice (title + desc + sub_title + link), news_notice "
                "(adds a cover image_url), and button_interaction (adds 1-6 buttons for user actions). "
                "Use this for review conclusions, alerts or report summaries."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "card_type": {
                        "type": "string",
                        "enum": ["text_notice", "news_notice", "button_interaction"],
                        "default": "text_notice",
                    },
                    "title": {"type": "string", "description": "Card main title"},
                    "desc": {"type": "string", "description": "Optional subtitle next to title"},
                    "sub_title": {"type": "string", "description": "Body text below title"},
                    "image_url": {
                        "type": "string",
                        "description": "Cover image URL (required for news_notice)",
                    },
                    "aspect_ratio": {
                        "type": "number",
                        "description": "Cover image aspect ratio, default 1.777",
                    },
                    "url": {
                        "type": "string",
                        "description": "Card click-through URL (required for text_notice/news_notice)",
                    },
                    "buttons": {
                        "type": "array",
                        "description": "Buttons for button_interaction cards (1-6)",
                        "items": {
                            "type": "object",
                            "properties": {
                                "text": {"type": "string"},
                                "key": {"type": "string"},
                                "style": {"type": "integer", "enum": [1, 2]},
                            },
                            "required": ["text", "key"],
                        },
                    },
                    "task_id": {
                        "type": "string",
                        "description": "Optional task_id for button_interaction cards",
                    },
                },
                "required": ["title"],
            },
            fn=attach_card,
        ),
        FunctionTool(
            name="download_video",
            description=(
                "Download a Bilibili video and attach it to your final reply. Normally pass a BV "
                "number/URL via source (uses yt-dlp). If the video is not publicly visible, first "
                "call MCP get_video_and_audio_track, then pass the chosen stream URLs as "
                "video_url and audio_url to download and merge them with ffmpeg. Videos are sent "
                "as WeCom video messages (fallback to file); WeCom caps upload at 29,000,000 bytes, "
                "and oversized videos are automatically compressed with ffmpeg."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "source": {
                        "type": "string",
                        "description": "BV number (e.g. BV1GJ411x7h7) or Bilibili video URL",
                    },
                    "quality": {
                        "type": "integer",
                        "enum": [360, 480, 720],
                        "default": 480,
                        "description": "Max resolution; default 480p to keep file small",
                    },
                    "max_size_mb": {
                        "type": "number",
                        "default": 27,
                        "description": "Maximum output size in MB; WeCom caps media upload at 29,000,000 bytes",
                    },
                    "video_url": {
                        "type": "string",
                        "description": "Direct Bilibili video stream URL from MCP get_video_and_audio_track",
                    },
                    "audio_url": {
                        "type": "string",
                        "description": "Direct Bilibili audio stream URL (optional for direct mode)",
                    },
                    "filename": {
                        "type": "string",
                        "description": "Optional output filename for direct URL mode",
                    },
                },
                "required": [],
            },
            fn=download_video,
        ),
        FunctionTool(
            name="set_chat_alias",
            description=(
                "Set a readable alias for the current conversation/user/group after the user tells "
                "you their nickname or group name. target: conversation=current chat (friend=user, "
                "group=group), sender=current sender's personal alias, group=current group alias. "
                "Use when the user answers your identity question or asks you to remember their "
                "nickname/group name; this alias is used for logs, sessions and audit traceability."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "alias": {
                        "type": "string",
                        "description": "User nickname or group chat name",
                    },
                    "target": {
                        "type": "string",
                        "enum": ["conversation", "sender", "group"],
                        "default": "conversation",
                    },
                },
                "required": ["alias"],
            },
            fn=set_chat_alias,
        ),
        FunctionTool(
            name="generate_image",
            description=(
                "Generate an image from a text prompt using the configured image generation model "
                "(model_type=image). The generated image is attached to the final reply."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "prompt": {"type": "string", "description": "Detailed image description"},
                    "size": {
                        "type": "string",
                        "default": "1024x1024",
                        "description": "Image size, e.g. 1024x1024, 512x512, 1024x1792",
                    },
                    "model_id": {
                        "type": "string",
                        "description": "Optional image model ID",
                    },
                },
                "required": ["prompt"],
            },
            fn=generate_image,
        ),
        FunctionTool(
            name="transcribe_audio",
            description=(
                "Transcribe an audio file inside the workspace to text using the configured "
                "ASR model (model_type=asr). Supports mp3/m4a/wav/mp4 audio etc."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Workspace-relative audio file path"},
                    "language": {
                        "type": "string",
                        "description": "Optional language hint, e.g. zh, en",
                    },
                },
                "required": ["path"],
            },
            fn=transcribe_audio,
        ),
    ]
