from __future__ import annotations

from pathlib import Path

import pytest

from alice_agent.core.agent.compaction import (
    estimate_messages_tokens,
    pick_kept_messages,
    should_compact,
)
from alice_agent.core.agent.context_files import discover_context_files
from alice_agent.core.agent.prompt import build_messages, build_system_prompt
from alice_agent.core.skills.loader import (
    discover_skills,
    format_skills_prompt,
    parse_frontmatter,
)


def test_context_files_discovery_and_override(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_text("# root rules\nvalue: root", encoding="utf-8")
    sub = tmp_path / "project" / "sub"
    sub.mkdir(parents=True)
    (tmp_path / "project" / "AGENTS.md").write_text("project rules", encoding="utf-8")
    (sub / "AGENTS.override.md").write_text("override rules", encoding="utf-8")
    (sub / "AGENTS.md").write_text("ignored base", encoding="utf-8")

    files = discover_context_files(tmp_path, workspace=sub)
    contents = [f["content"] for f in files]
    assert "# root rules\nvalue: root" in contents
    assert "project rules" in contents
    assert "override rules" in contents
    assert "ignored base" not in contents


def test_skills_progressive_disclosure(tmp_path: Path) -> None:
    skill_dir = tmp_path / ".alice" / "skills" / "draft-review"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: draft-review\ndescription: Review drafts when content standards are needed.\n---\n# Full instructions\nsecret body",
        encoding="utf-8",
    )
    skills = discover_skills(tmp_path, [".alice/skills"])
    assert len(skills) == 1
    assert skills[0].name == "draft-review"
    prompt = format_skills_prompt(skills)
    assert "draft-review" in prompt
    assert "secret body" not in prompt
    assert skills[0].path.endswith("SKILL.md")


def test_frontmatter_without_header() -> None:
    meta, body = parse_frontmatter("# title\nbody")
    assert meta == {}
    assert body == "# title\nbody"


def test_prompt_sections_and_messages() -> None:
    prompt = build_system_prompt(
        agent_name="Alice",
        base_prompt="system base",
        cwd="/tmp/work",
        context_files=[{"path": "/tmp/work/AGENTS.md", "content": "rule one"}],
        skills_prompt="- s: desc (path: p)",
        model_name="mock/echo",
    )
    assert "<preamble>\nsystem base\n</preamble>" in prompt
    assert "<project_context>" in prompt
    assert "<skills>" in prompt
    assert "/tmp/work" in prompt

    messages = build_messages(
        prompt,
        [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}],
        "next",
        summary="summary text",
    )
    assert messages[0]["role"] == "system"
    assert "summary text" in messages[1]["content"]
    assert messages[-1] == {"role": "user", "content": "next"}


def test_compaction_helpers() -> None:
    messages = [{"id": i, "role": "user", "content": "x" * 400} for i in range(1, 11)]
    assert estimate_messages_tokens(messages) > 900
    assert should_compact(
        estimated_tokens=900,
        context_window=1000,
        reserve_tokens=200,
        trigger_ratio=0.85,
    )
    older, kept = pick_kept_messages(messages, keep_recent_tokens=300)
    assert older and kept
    assert kept[-1]["id"] == 10
    assert len(older) + len(kept) == len(messages)


@pytest.mark.asyncio
async def test_runtime_user_attachment_meta_and_multimodal_content(tmp_path) -> None:
    import base64
    from types import SimpleNamespace

    from alice_agent.core.agent.runtime import AgentRuntime
    from alice_agent.core.config.manager import ConfigManager
    from alice_agent.core.events.models import File, Image, Plain
    from alice_agent.core.session.store import SessionStore

    config_manager = ConfigManager(root=tmp_path)
    config_manager.ensure_initialized()
    store = SessionStore(tmp_path / "data" / "alice.db")
    await store.initialize()
    try:
        runtime = AgentRuntime(config_manager, None, store, workspace=tmp_path)
        incoming_dir = tmp_path / "data" / "incoming"
        incoming_dir.mkdir(parents=True, exist_ok=True)
        image_path = incoming_dir / "abc.jpg"
        image_path.write_bytes(b"\xff\xd8\xffjpeg")
        note_path = incoming_dir / "note.txt"
        note_path.write_text("稿件备注", encoding="utf-8")
        event = SimpleNamespace(
            message_str="请看附件",
            message_obj=SimpleNamespace(
                message=[
                    Plain(text="请看附件"),
                    Image(file="data/incoming/abc.jpg", mime_type="image/jpeg"),
                    File(file="data/incoming/note.txt", name="note.txt"),
                ]
            ),
        )
        meta = runtime._user_attachment_meta(event)
        assert meta["images"][0]["url"] == "/api/v1/media/incoming/abc.jpg"
        assert meta["files"][0]["url"] == "/api/v1/media/incoming/note.txt?download=1"
        content = await runtime._build_user_content(event)
        assert isinstance(content, list)
        assert "稿件备注" in content[0]["text"]
        assert content[1]["image_url"]["url"] == (
            "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xffjpeg").decode()
        )
    finally:
        await store.close()


def test_compaction_tracks_files_and_preserves_turn_boundary() -> None:
    from alice_agent.core.agent.compaction import extract_tracked_files

    messages = [
        {"id": 1, "role": "user", "content": "u" * 200},
        {
            "id": 2,
            "role": "assistant",
            "content": "",
            "meta": {
                "tool_calls": [
                    {
                        "id": "c1",
                        "function": {
                            "name": "read_file",
                            "arguments": '{"path": "docs/rule.md"}',
                        },
                    }
                ]
            },
        },
        {"id": 3, "role": "tool", "content": "tool result", "meta": {"tool_call_id": "c1"}},
        {"id": 4, "role": "user", "content": "next"},
        {"id": 5, "role": "assistant", "content": "answer"},
    ]
    files = extract_tracked_files(messages)
    assert "docs/rule.md" in files
    older, kept = pick_kept_messages(messages, keep_recent_tokens=10)
    # Cut point must not leave a tool result without its user/tool-call turn.
    assert kept[0]["role"] == "user"
    assert older + kept == messages


@pytest.mark.asyncio
async def test_history_images_are_reattached_for_followup_turns(tmp_path: Path) -> None:
    import base64

    from alice_agent.core.agent.compaction import (
        estimate_messages_tokens,
        serialize_messages,
    )
    from alice_agent.core.agent.runtime import AgentRuntime
    from alice_agent.core.config.manager import ConfigManager
    from alice_agent.core.session.store import SessionStore

    config_manager = ConfigManager(root=tmp_path)
    config_manager.ensure_initialized()
    incoming = tmp_path / "data" / "incoming"
    incoming.mkdir(parents=True, exist_ok=True)
    image_path = incoming / "sample.png"
    image_bytes = b"\x89PNG\r\n\x1a\nsample"
    image_path.write_bytes(image_bytes)

    store = SessionStore(tmp_path / "data" / "alice.db")
    await store.initialize()
    try:
        runtime = AgentRuntime(config_manager, None, store, workspace=tmp_path)
        session = await store.get_or_create_session(
            "mock:bot:friend:u1", platform="mock", adapter_id="bot"
        )
        sid = session["id"]
        await store.add_message(
            sid,
            "user",
            "这张图你按照规则审一下",
            meta={
                "images": [
                    {
                        "type": "image",
                        "file": "data/incoming/sample.png",
                        "mime_type": "image/png",
                    }
                ]
            },
        )
        await store.add_message(sid, "assistant", "初判结论")
        await store.add_message(sid, "user", "这个你觉得命中规则吗？")
        history = await store.list_messages(sid)
        enriched, count = await runtime._enrich_history_images(history, tmp_path)
        assert count == 1
        assert isinstance(enriched[0]["content"], list)
        parts = enriched[0]["content"]
        assert parts[0]["type"] == "text"
        assert "这张图" in parts[0]["text"]
        image_part = next(part for part in parts if part["type"] == "image_url")
        expected = base64.b64encode(image_bytes).decode()
        assert image_part["image_url"]["url"].startswith("data:image/png;base64,")
        assert expected in image_part["image_url"]["url"]
        # Latest user message has no image and remains text.
        assert isinstance(enriched[2]["content"], str)

        # Multimodal content estimation should not count base64 as text tokens.
        messages = [{"role": "user", "content": parts}]
        assert estimate_messages_tokens(messages) < 1000
        serialized = serialize_messages(messages)
        assert "[1 image(s)]" in serialized
        assert expected not in serialized

        config_manager.update_section("agent", {"history_image_limit": 0})
        limited, count0 = await runtime._enrich_history_images(history, tmp_path)
        assert count0 == 0
        assert isinstance(limited[0]["content"], str)
    finally:
        await store.close()
