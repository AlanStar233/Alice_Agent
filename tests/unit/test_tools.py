from __future__ import annotations

from pathlib import Path

import pytest

from alice_agent.core.agent.tools.base import ToolContext, ToolResult
from alice_agent.core.agent.tools.manager import ToolManager
from alice_agent.core.config.manager import ConfigManager


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "rule.md").write_text(
        "稿件规范：标题不超过 20 字\n禁止夸张表达\n", encoding="utf-8"
    )
    skill_dir = tmp_path / ".alice" / "skills" / "draft-review"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: draft-review\ndescription: 稿件研判流程\n---\n# 步骤\n1. 读取规范\n",
        encoding="utf-8",
    )
    return tmp_path


def make_ctx(workspace: Path, manager: ConfigManager) -> ToolContext:
    return ToolContext(config_manager=manager, workspace=workspace, session_id="s1")


@pytest.mark.asyncio
async def test_builtin_tools(workspace: Path) -> None:
    manager = ConfigManager(root=workspace)
    manager.ensure_initialized()
    tools = ToolManager(manager)
    ctx = make_ctx(workspace, manager)

    names = {t.name for t in tools.list_tools(ctx)}
    assert {"read_file", "list_dir", "search_text", "read_skill", "attach_image"} <= names

    result = await tools.execute("read_file", {"path": "docs/rule.md"}, ctx)
    assert not result.is_error and "稿件规范" in result.content

    result = await tools.execute("search_text", {"pattern": "夸张"}, ctx)
    assert "docs/rule.md:2" in result.content

    result = await tools.execute("list_dir", {"path": "."}, ctx)
    assert "docs/" in result.content

    result = await tools.execute("read_skill", {"name": "draft-review"}, ctx)
    assert "# 步骤" in result.content

    # Path traversal rejected
    result = await tools.execute("read_file", {"path": "../etc/passwd"}, ctx)
    assert result.is_error

    # Unknown tool rejected
    result = await tools.execute("run_command", {"cmd": "ls"}, ctx)
    assert result.is_error and "不可用" in result.content


@pytest.mark.asyncio
async def test_tool_permissions_and_truncation(workspace: Path) -> None:
    manager = ConfigManager(root=workspace)
    manager.ensure_initialized()
    manager.update_section("tools", {"allow": ["read_*"], "deny": ["read_skill"]})
    tools = ToolManager(manager)
    ctx = make_ctx(workspace, manager)
    names = {t.name for t in tools.list_tools(ctx)}
    assert "read_file" in names
    assert "read_skill" not in names
    assert "list_dir" not in names

    big = workspace / "big.txt"
    big.write_text("x" * 40_000, encoding="utf-8")
    manager.update_section("tools", {"allow": [], "deny": []})
    result = await tools.execute("read_file", {"path": "big.txt", "limit": 5000}, ctx)
    # read_file caps to 30k chars, tool manager truncates >8k and saves full text
    assert result.metadata.get("truncated") is True
    assert "truncated" in result.content
    saved = Path(result.metadata["full_output_path"])
    assert saved.exists()

    # Raising the configured limit keeps the full result for the model.
    manager.update_section("agent", {"tool_result_max_chars": 50_000})
    larger = await tools.execute("read_file", {"path": "big.txt", "limit": 5000}, ctx)
    assert not larger.metadata.get("truncated")
    assert len(larger.content) > 40_000

    # 0 disables truncation entirely, including the old 30k read_file cap.
    manager.update_section("agent", {"tool_result_max_chars": 0})
    unlimited = await tools.execute("read_file", {"path": "big.txt", "limit": 5000}, ctx)
    assert not unlimited.metadata.get("truncated")
    assert len(unlimited.content) > 40_000


@pytest.mark.asyncio
async def test_tool_timeout_and_custom_registration(workspace: Path) -> None:
    manager = ConfigManager(root=workspace)
    manager.ensure_initialized()
    manager.update_section("agent", {"tool_call_timeout": 1})
    tools = ToolManager(manager)
    ctx = make_ctx(workspace, manager)

    class SlowTool:
        name = "slow"
        description = "slow"
        parameters = {"type": "object", "properties": {}}

        def openai_schema(self):
            return {"type": "function", "function": {"name": "slow", "parameters": self.parameters}}

        async def run(self, args, ctx):
            import asyncio

            await asyncio.sleep(2)
            return ToolResult(content="done")

    tools.register_tool(SlowTool())
    result = await tools.execute("slow", {}, ctx)
    assert result.is_error and "超时" in result.content


@pytest.mark.asyncio
async def test_search_text_snippet_and_attach_image(workspace: Path) -> None:
    manager = ConfigManager(root=workspace)
    manager.ensure_initialized()
    tools = ToolManager(manager)
    ctx = make_ctx(workspace, manager)

    # Long single-line JSON: snippet must show context around the matched field
    long_json = workspace / "payload.json"
    long_json.write_text(
        '{"prefix":"'
        + "x" * 500
        + '","archiveCover":{"fullCover":"http://example.com/cover.jpg"},"tail":"y"}',
        encoding="utf-8",
    )
    result = await tools.execute(
        "search_text", {"pattern": "fullCover", "path": "payload.json"}, ctx
    )
    assert "fullCover" in result.content
    assert "http://example.com/cover.jpg" in result.content

    # attach_image accepts URL and local image file
    result = await tools.execute("attach_image", {"source": "http://example.com/cover.jpg"}, ctx)
    assert not result.is_error
    assert len(result.images) == 1
    assert result.images[0].url == "http://example.com/cover.jpg"

    img = workspace / "pic.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 20)
    result = await tools.execute("attach_image", {"source": "pic.png"}, ctx)
    assert not result.is_error and len(result.images) == 1
    assert result.images[0].base64
    assert result.images[0].mime_type == "image/png"


@pytest.mark.asyncio
async def test_attach_file_tool_returns_file_component(workspace: Path) -> None:
    manager = ConfigManager(root=workspace)
    manager.ensure_initialized()
    tools = ToolManager(manager)
    ctx = make_ctx(workspace, manager)
    report = workspace / "docs" / "report.md"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("报告内容", encoding="utf-8")

    result = await tools.execute(
        "attach_file", {"path": "docs/report.md", "name": "研判报告.md"}, ctx
    )
    assert not result.is_error
    assert len(result.files) == 1
    assert result.files[0].file == "docs/report.md"
    assert result.files[0].name == "研判报告.md"

    missing = await tools.execute("attach_file", {"path": "docs/missing.md"}, ctx)
    assert missing.is_error


@pytest.mark.asyncio
async def test_attach_card_tool_builds_template_card(workspace: Path) -> None:
    manager = ConfigManager(root=workspace)
    manager.ensure_initialized()
    tools = ToolManager(manager)
    ctx = make_ctx(workspace, manager)

    result = await tools.execute(
        "attach_card",
        {
            "card_type": "news_notice",
            "title": "稿件研判结论",
            "desc": "建议修改",
            "sub_title": "标题涉及敏感表述，建议调整。",
            "image_url": "https://example.com/cover.jpg",
            "url": "https://example.com/report",
        },
        ctx,
    )
    assert not result.is_error
    assert len(result.cards) == 1
    card = result.cards[0].card
    assert card["card_type"] == "news_notice"
    assert card["main_title"]["title"] == "稿件研判结论"
    assert card["sub_title_text"].startswith("标题涉及")
    assert card["card_image"]["url"] == "https://example.com/cover.jpg"
    assert card["card_action"] == {"type": 1, "url": "https://example.com/report"}

    bad = await tools.execute("attach_card", {"card_type": "news_notice", "title": "缺少图片"}, ctx)
    assert bad.is_error
    missing_url = await tools.execute("attach_card", {"title": "缺少链接"}, ctx)
    assert missing_url.is_error

    button_result = await tools.execute(
        "attach_card",
        {
            "card_type": "button_interaction",
            "title": "请选择处理方式",
            "sub_title": "点击按钮确认或忽略",
            "buttons": [
                {"text": "确认修改", "key": "confirm", "style": 1},
                {"text": "忽略", "key": "ignore", "style": 2},
            ],
        },
        ctx,
    )
    assert not button_result.is_error
    button_card = button_result.cards[0].card
    assert button_card["card_type"] == "button_interaction"
    assert button_card["task_id"].startswith("task_")
    assert len(button_card["button_list"]) == 2
    assert button_card["button_list"][0]["key"] == "confirm"
    assert "card_action" not in button_card


@pytest.mark.asyncio
async def test_download_video_tool_attaches_video(workspace: Path, monkeypatch) -> None:
    from alice_agent.core.agent.tools import builtin

    manager = ConfigManager(root=workspace)
    manager.ensure_initialized()
    tools = ToolManager(manager)
    ctx = make_ctx(workspace, manager)
    out_dir = workspace / "data" / "downloads"
    out_dir.mkdir(parents=True, exist_ok=True)
    video = out_dir / "fake_video.mp4"
    video.write_bytes(b"fake-mp4-bytes")
    calls: list[tuple[str, int, Path]] = []

    async def fake_run(url: str, quality: int, target_dir: Path) -> Path:
        calls.append((url, quality, target_dir))
        return video

    monkeypatch.setattr(builtin, "_run_ytdlp", fake_run)
    result = await tools.execute("download_video", {"source": "BV1GJ411x7h7", "quality": 480}, ctx)
    assert not result.is_error
    assert calls == [("https://www.bilibili.com/video/BV1GJ411x7h7", 480, out_dir)]
    assert len(result.files) == 1
    assert result.files[0].file == "data/downloads/fake_video.mp4"
    assert result.files[0].name == "fake_video.mp4"

    bad = await tools.execute("download_video", {"source": "https://example.com/a.mp4"}, ctx)
    assert bad.is_error


@pytest.mark.asyncio
async def test_download_video_direct_track_urls(workspace: Path, monkeypatch) -> None:
    from alice_agent.core.agent.tools import builtin

    manager = ConfigManager(root=workspace)
    manager.ensure_initialized()
    tools = ToolManager(manager)
    ctx = make_ctx(workspace, manager)
    calls = []

    async def fake_direct(video_url: str, audio_url: str, out_path: Path) -> Path:
        calls.append((video_url, audio_url, out_path))
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(b"merged-mp4")
        return out_path

    monkeypatch.setattr(builtin, "_download_direct_media", fake_direct)
    result = await tools.execute(
        "download_video",
        {
            "video_url": "https://upos-sz-estgcos.bilivideo.com/video.m4s",
            "audio_url": "https://upos-sz-estgcos.bilivideo.com/audio.m4s",
            "filename": "测试视频.mp4",
        },
        ctx,
    )
    assert not result.is_error
    assert calls and calls[0][2].name == "测试视频.mp4"
    assert result.files[0].name == "测试视频.mp4"
    assert result.files[0].file == "data/downloads/测试视频.mp4"

    with pytest.raises(ValueError, match="不支持"):
        builtin._validate_bili_media_url("https://evil.example.com/v.m4s")


@pytest.mark.asyncio
async def test_codemode_calls_tools_and_validates_script(workspace: Path) -> None:
    manager = ConfigManager(root=workspace)
    manager.ensure_initialized()
    tools = ToolManager(manager)
    ctx = make_ctx(workspace, manager)
    (workspace / "hello.txt").write_text("hello codemode", encoding="utf-8")
    result = await tools.execute(
        "codemode",
        {
            "code": (
                "value = await tools.read_file({'path': 'hello.txt'})\n"
                "print('loaded')\n"
                "text(value.splitlines()[-1] if hasattr(value, 'splitlines') else str(value))\n"
            )
        },
        ctx,
    )
    # Typo in attribute should fail cleanly, not crash.
    assert result.is_error
    ok = await tools.execute(
        "codemode",
        {
            "code": (
                "value = await tools.read_file({'path': 'hello.txt'})\n"
                "print('loaded')\n"
                "text(str(value).splitlines()[-1])\n"
            )
        },
        ctx,
    )
    assert not ok.is_error
    assert "Script completed" in ok.content
    assert "hello codemode" in ok.content
    assert "<console_output>" in ok.content

    rejected = await tools.execute("codemode", {"code": "import os\nos.system('echo bad')"}, ctx)
    assert rejected.is_error
    assert "不允许 import" in rejected.content


@pytest.mark.asyncio
async def test_tool_policy_protected_paths_hooks_and_approval(workspace: Path) -> None:
    manager = ConfigManager(root=workspace)
    manager.ensure_initialized()
    (workspace / ".env").write_text("SECRET=1", encoding="utf-8")
    (workspace / "docs" / "ok.md").write_text("ok content", encoding="utf-8")
    tools = ToolManager(manager)
    ctx = make_ctx(workspace, manager)

    blocked = await tools.execute("read_file", {"path": ".env"}, ctx)
    assert blocked.is_error and "路径受保护" in blocked.content
    ok = await tools.execute("read_file", {"path": "docs/ok.md"}, ctx)
    assert not ok.is_error and "ok content" in ok.content

    # Custom before/after hooks can modify args and results.
    async def before_hook(ctx, name, args):
        if name == "read_file":
            return {"path": "docs/ok.md"}
        return None

    async def after_hook(ctx, name, args, result):
        return ToolResult(content=result.content + "\n[hooked]")

    tools.register_before_hook(before_hook)
    tools.register_after_hook(after_hook)
    hooked = await tools.execute("read_file", {"path": "docs/rule.md"}, ctx)
    assert not hooked.is_error and "[hooked]" in hooked.content and "ok content" in hooked.content

    # Approval-required tools are blocked until allowed for this session.
    manager.update_section("tools", {"require_approval": ["read_file"], "protected_paths": []})
    ctx2 = make_ctx(workspace, manager)
    from types import SimpleNamespace

    from alice_agent.core.session.store import SessionStore

    store = SessionStore(workspace / "data" / "test.db")
    await store.initialize()
    try:
        ctx2.session_store = store
        ctx2.event = SimpleNamespace(
            unified_msg_origin="mock:b:friend:u1",
            trace_id="t1",
            get_extra=lambda key, default=None: default,
            set_extra=lambda key, value: None,
        )
        denied = await tools.execute("read_file", {"path": "docs/ok.md"}, ctx2)
        assert denied.is_error and "需要管理员审批" in denied.content
        await store.set_kv("tool_approvals:mock:b:friend:u1", ["read_file"])
        allowed = await tools.execute("read_file", {"path": "docs/ok.md"}, ctx2)
        assert not allowed.is_error and "[hooked]" in allowed.content
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_tool_permissions_can_be_overridden_per_bot(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from alice_agent.core.agent.tools.base import ToolContext
    from alice_agent.core.config.manager import ConfigManager

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "note.txt").write_text("hello", encoding="utf-8")
    manager = ConfigManager(root=tmp_path)
    manager.ensure_initialized()
    for bot_id in ("tools-a", "tools-b"):
        manager.add_bot(
            {"id": bot_id, "type": "mock", "name": bot_id, "enable": False, "config": {}}
        )
    manager.set_agent_section_override(
        "tools",
        "tools-a",
        {
            "allow": [],
            "deny": ["read_file"],
            "mcp_exposure": "deferred",
            "protected_paths": [],
            "require_approval": [],
        },
    )
    tool_manager = ToolManager(manager)

    def make_ctx(bot_id: str) -> ToolContext:
        event = SimpleNamespace(
            unified_msg_origin=f"mock:{bot_id}:friend:u1",
            trace_id=f"trace-{bot_id}",
            get_platform_id=lambda: bot_id,
            get_sender_id=lambda: "u1",
        )
        return ToolContext(
            event=event,
            session_id="s1",
            config_manager=manager,
            workspace=workspace,
        )

    denied = await tool_manager.execute("read_file", {"path": "note.txt"}, make_ctx("tools-a"))
    assert denied.is_error
    allowed = await tool_manager.execute("read_file", {"path": "note.txt"}, make_ctx("tools-b"))
    assert not allowed.is_error
    assert "hello" in allowed.content
