from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from alice_agent.app import AliceApp
from alice_agent.core.agent.context_store import ContextFileStore
from alice_agent.core.provider.base import ChatProvider, LLMChunk
from alice_agent.dashboard.server import create_app


def _login(client: TestClient) -> None:
    client.post("/api/v1/auth/setup", json={"password": "secret123"})


def test_context_files_api_crud(tmp_path: Path) -> None:
    with TestClient(create_app(AliceApp(root=tmp_path))) as client:
        _login(client)
        types = client.get("/api/v1/meta/context-file-types").json()["data"]
        names = {t["name"] for t in types}
        assert {"AGENTS.md", "SOUL.md"} <= names

        saved = client.put(
            "/api/v1/context-files/SOUL.md",
            json={"content": "# 角色\n\n你是社区内容审核副手。\n\n- 严谨\n- 友好"},
        ).json()["data"]
        assert saved["name"] == "SOUL.md"
        assert "社区内容审核副手" in saved["content"]

        listed = client.get("/api/v1/context-files").json()["data"]
        assert len(listed) == 1
        assert listed[0]["name"] == "SOUL.md"
        assert "角色" in listed[0]["preview"]

        detail = client.get("/api/v1/context-files/SOUL.md").json()["data"]
        assert detail["content"].startswith("# 角色")

        updated = client.put(
            "/api/v1/context-files/SOUL.md", json={"content": "更新后的 SOUL"}
        ).json()["data"]
        assert updated["content"] == "更新后的 SOUL"

        # invalid name validation
        bad = client.put("/api/v1/context-files/bad.txt", json={"content": "x"})
        assert bad.status_code == 422
        assert bad.json()["error"]["code"] == "validation_error"

        deleted = client.delete("/api/v1/context-files/SOUL.md")
        assert deleted.status_code == 200
        assert client.get("/api/v1/context-files/SOUL.md").status_code == 404


class CaptureProvider(ChatProvider):
    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = []

    async def chat_stream(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
    ) -> AsyncIterator[LLMChunk]:
        self.messages = messages
        yield LLMChunk(type="text", text="好的")
        yield LLMChunk(type="done", finish_reason="stop")


@pytest.mark.asyncio
async def test_managed_context_files_injected_into_prompt(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    await app.initialize()
    try:
        store = ContextFileStore(app.config_manager.data_dir)
        store.write("SOUL.md", "# 人格\n\nMARKER-SOUL-12345")
        store.write("AGENTS.md", "# 规范\n\nMARKER-AGENTS-67890")

        app.config_manager.add_bot(
            {"id": "ctx-bot", "type": "mock", "name": "Ctx", "enable": True, "config": {}}
        )
        await app.platform_manager.start_bot("ctx-bot")
        adapter = app.platform_manager.get_adapter("ctx-bot")

        provider = CaptureProvider()
        original = app.provider_manager.chat_stream

        async def fake_chat_stream(messages, *, model_id=None, tools=None):
            async for chunk in provider.chat_stream(messages, tools=tools):
                yield chunk

        app.provider_manager.chat_stream = fake_chat_stream  # type: ignore[method-assign]
        try:
            event = await adapter.simulate_message("测试上下文注入", user_id="u1")
            await app.bus.wait_idle(timeout=5)
        finally:
            app.provider_manager.chat_stream = original  # type: ignore[method-assign]

        system = next(m["content"] for m in provider.messages if m["role"] == "system")
        assert "MARKER-SOUL-12345" in system
        assert "MARKER-AGENTS-67890" in system
        assert "SOUL.md" in system and "AGENTS.md" in system
        # SOUL.md should appear before AGENTS.md in project context
        assert system.index("MARKER-SOUL-12345") < system.index("MARKER-AGENTS-67890")

        trace = await app.store.get_trace(event.trace_id)
        prompt_event = next(e for e in trace if e["event"] == "prompt_built")
        paths = " ".join(prompt_event["data"]["context_files"])
        assert "SOUL.md" in paths and "AGENTS.md" in paths
    finally:
        await app.stop()


def test_import_skill_folder_from_browser(tmp_path: Path) -> None:
    import base64

    with TestClient(create_app(AliceApp(root=tmp_path))) as client:
        _login(client)
        skill_md = (
            "---\nname: imported-skill\ndescription: 浏览器导入的 Skill\n---\n# 步骤\n1. 检查\n"
        )
        files = [
            {
                "path": "SKILL.md",
                "content_base64": base64.b64encode(skill_md.encode()).decode(),
            },
            {
                "path": "scripts/run.py",
                "content_base64": base64.b64encode(b"print('ok')\n").decode(),
            },
        ]
        res = client.post(
            "/api/v1/skills/import-folder",
            json={"folder_name": "my-skill", "files": files},
        )
        assert res.status_code == 200, res.text
        data = res.json()["data"]
        assert data["path"] == "data/skills/my-skill"
        assert data["files"] == 2
        assert data["path"] in data["directories"]
        assert (tmp_path / "data" / "skills" / "my-skill" / "SKILL.md").is_file()
        assert (tmp_path / "data" / "skills" / "my-skill" / "scripts" / "run.py").is_file()

        skills = client.get("/api/v1/skills").json()["data"]
        assert any(s["name"] == "imported-skill" for s in skills)
        detail = client.get("/api/v1/skills/imported-skill").json()["data"]
        assert "检查" in detail["content"]

        # path traversal in file names is rejected
        bad_file = client.post(
            "/api/v1/skills/import-folder",
            json={
                "folder_name": "evil",
                "files": [
                    {
                        "path": "../escape.txt",
                        "content_base64": base64.b64encode(b"x").decode(),
                    }
                ],
            },
        )
        assert bad_file.status_code == 422
        bad_folder = client.post(
            "/api/v1/skills/import-folder",
            json={"folder_name": "bad/name", "files": files},
        )
        assert bad_folder.status_code == 422
        empty = client.post(
            "/api/v1/skills/import-folder",
            json={"folder_name": "empty", "files": []},
        )
        assert empty.status_code == 422


def test_bot_agent_config_and_context_files_api_isolated(tmp_path: Path) -> None:
    with TestClient(create_app(AliceApp(root=tmp_path))) as client:
        _login(client)
        global_name = client.get("/api/v1/config/agent").json()["data"]["values"]["name"]
        for bot_id, name in (("bot-a", "Bot A"), ("bot-b", "Bot B")):
            response = client.post(
                "/api/v1/bots",
                json={
                    "id": bot_id,
                    "type": "mock",
                    "name": name,
                    "enable": False,
                    "config": {},
                },
            )
            assert response.status_code == 200

        # Bot-specific agent config only applies to that bot.
        saved = client.put(
            "/api/v1/bot-agents/bot-a/config",
            json={
                "name": "Agent A",
                "system_prompt": "BOT-A-SYSTEM",
                "model_id": "mock/echo-a",
                "reasoning_visible": True,
            },
        )
        assert saved.status_code == 200
        assert saved.json()["data"]["has_override"] is True
        assert saved.json()["data"]["values"]["name"] == "Agent A"

        got_a = client.get("/api/v1/bot-agents/bot-a/config").json()["data"]
        assert got_a["has_override"] is True
        assert got_a["values"]["system_prompt"] == "BOT-A-SYSTEM"
        got_b = client.get("/api/v1/bot-agents/bot-b/config").json()["data"]
        assert got_b["has_override"] is False
        assert got_b["values"]["name"] == global_name
        assert got_b["values"]["system_prompt"] != "BOT-A-SYSTEM"
        # Global agent config remains unchanged.
        assert client.get("/api/v1/config/agent").json()["data"]["values"]["name"] == global_name

        listed = client.get("/api/v1/bot-agents").json()["data"]
        summaries = {bot["id"]: bot for bot in listed["bots"]}
        assert summaries["bot-a"]["has_override"] is True
        assert summaries["bot-b"]["has_override"] is False

        # Context files are isolated per bot; global defaults seed new bots once.
        assert (
            client.put("/api/v1/context-files/SOUL.md", json={"content": "GLOBAL-SOUL"}).status_code
            == 200
        )
        assert (
            client.put(
                "/api/v1/context-files/SOUL.md?bot_id=bot-a", json={"content": "BOT-A-SOUL"}
            ).status_code
            == 200
        )
        assert (
            client.put(
                "/api/v1/context-files/SOUL.md?bot_id=bot-b", json={"content": "BOT-B-SOUL"}
            ).status_code
            == 200
        )

        files_a = client.get("/api/v1/context-files?bot_id=bot-a").json()["data"]
        files_b = client.get("/api/v1/context-files?bot_id=bot-b").json()["data"]
        assert [f["name"] for f in files_a] == ["SOUL.md"]
        assert [f["name"] for f in files_b] == ["SOUL.md"]
        assert (
            client.get("/api/v1/context-files/SOUL.md?bot_id=bot-a").json()["data"]["content"]
            == "BOT-A-SOUL"
        )
        assert (
            client.get("/api/v1/context-files/SOUL.md?bot_id=bot-b").json()["data"]["content"]
            == "BOT-B-SOUL"
        )
        assert (
            client.get("/api/v1/context-files/SOUL.md").json()["data"]["content"] == "GLOBAL-SOUL"
        )

        # A newly created bot copies the current global context template, then diverges.
        client.post(
            "/api/v1/bots",
            json={
                "id": "bot-c",
                "type": "mock",
                "name": "Bot C",
                "enable": False,
                "config": {},
            },
        )
        assert (
            client.get("/api/v1/context-files/SOUL.md?bot_id=bot-c").json()["data"]["content"]
            == "GLOBAL-SOUL"
        )
        client.put("/api/v1/context-files/SOUL.md?bot_id=bot-c", json={"content": "BOT-C-SOUL"})
        assert (
            client.get("/api/v1/context-files/SOUL.md").json()["data"]["content"] == "GLOBAL-SOUL"
        )
        assert (
            client.get("/api/v1/context-files/SOUL.md?bot_id=bot-c").json()["data"]["content"]
            == "BOT-C-SOUL"
        )

        # Resetting the bot config falls back to global defaults.
        reset = client.delete("/api/v1/bot-agents/bot-a/config")
        assert reset.status_code == 200
        assert reset.json()["data"]["has_override"] is False
        assert reset.json()["data"]["values"]["name"] == global_name


class _CaptureProvider(ChatProvider):
    def __init__(self) -> None:
        self.calls: list[list[dict[str, Any]]] = []

    async def chat_stream(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
    ) -> AsyncIterator[LLMChunk]:
        self.calls.append(messages)
        yield LLMChunk(type="text", text="ok")
        yield LLMChunk(type="done", finish_reason="stop")


@pytest.mark.asyncio
async def test_runtime_uses_per_bot_agent_prompt_and_context_files(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    await app.initialize()
    try:
        for bot_id in ("runtime-a", "runtime-b"):
            app.config_manager.add_bot(
                {
                    "id": bot_id,
                    "type": "mock",
                    "name": bot_id,
                    "enable": True,
                    "config": {},
                }
            )
            await app.platform_manager.start_bot(bot_id)

        app.config_manager.set_bot_agent_override(
            "runtime-a", {"system_prompt": "RUNTIME-A-SYSTEM"}
        )
        app.config_manager.set_bot_agent_override(
            "runtime-b", {"system_prompt": "RUNTIME-B-SYSTEM"}
        )
        ContextFileStore(app.config_manager.data_dir, bot_id="runtime-a").write(
            "SOUL.md", "RUNTIME-A-SOUL"
        )
        ContextFileStore(app.config_manager.data_dir, bot_id="runtime-b").write(
            "SOUL.md", "RUNTIME-B-SOUL"
        )

        provider = _CaptureProvider()

        async def fake_chat_stream(messages, *, model_id=None, tools=None):
            async for chunk in provider.chat_stream(messages, tools=tools):
                yield chunk

        app.provider_manager.chat_stream = fake_chat_stream  # type: ignore[method-assign]
        for bot_id in ("runtime-a", "runtime-b"):
            adapter = app.platform_manager.get_adapter(bot_id)
            assert adapter is not None
            await adapter.simulate_message(f"hello {bot_id}", user_id="u1")
            await app.bus.wait_idle(timeout=5)

        assert len(provider.calls) == 2
        by_prompt = {}
        for messages in provider.calls:
            user_text = next(
                str(m.get("content") or "") for m in messages if m.get("role") == "user"
            )
            system_text = next(m["content"] for m in messages if m["role"] == "system")
            if "hello runtime-a" in user_text:
                by_prompt["a"] = system_text
            elif "hello runtime-b" in user_text:
                by_prompt["b"] = system_text
        system_a = by_prompt["a"]
        system_b = by_prompt["b"]
        assert "RUNTIME-A-SYSTEM" in system_a and "RUNTIME-A-SOUL" in system_a
        assert "RUNTIME-B-SYSTEM" not in system_a and "RUNTIME-B-SOUL" not in system_a
        assert "RUNTIME-B-SYSTEM" in system_b and "RUNTIME-B-SOUL" in system_b
        assert "RUNTIME-A-SYSTEM" not in system_b and "RUNTIME-A-SOUL" not in system_b
    finally:
        await app.stop()
