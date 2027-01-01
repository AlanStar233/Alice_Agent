from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from alice_agent.app import AliceApp
from alice_agent.core.provider.sources.openai_compatible import OpenAICompatibleProvider
from alice_agent.dashboard.server import create_app


@pytest.mark.asyncio
async def test_local_plugin_loads_tool_command_template_and_hook(tmp_path: Path) -> None:
    plugin_dir = tmp_path / "data" / "plugins" / "demo"
    plugin_dir.mkdir(parents=True)
    (plugin_dir / "plugin.json").write_text(
        '{"id":"demo","name":"Demo Plugin","version":"1.0.0","description":"test",'
        '"entry":"plugin.py","enabled":true,'
        '"config_schema":[{"key":"greeting","type":"string","label":"Greeting","default":"hi"},'
        '{"key":"secret_token","type":"secret","label":"Token","default":""}]}',
        encoding="utf-8",
    )
    (plugin_dir / "plugin.py").write_text(
        """from alice_agent.core.agent.tools.base import FunctionTool, ToolResult
from alice_agent.core.commands.base import CommandResult, CommandSpec

def setup(api):
    async def hello(args, ctx):
        return ToolResult(content="plugin:" + str(api.config.get("greeting") or "hi"))
    api.register_tool(FunctionTool(name="plugin_hello", description="Plugin hello", parameters={"type":"object","properties":{}}, fn=hello))
    async def ping(ctx):
        return CommandResult(content="plugin pong")
    api.register_command(CommandSpec(name="ping", description="Plugin ping", usage="/ping", handler=ping))
    api.register_prompt_template("plugin_tpl", "Plugin prompt: $1", description="Plugin template")
    async def after(ctx, name, args, result):
        if name == "read_file":
            return ToolResult(content=result.content + " [plugin]")
        return result
    api.register_after_tool_hook(after)
""",
        encoding="utf-8",
    )
    app = AliceApp(root=tmp_path)
    await app.initialize()
    try:
        status = app.plugin_manager.status()
        assert status and status[0]["id"] == "demo" and status[0]["loaded"] is True
        tools = app.tool_manager.all_tools()
        assert any(tool.name == "plugin_hello" for tool in tools)
        from alice_agent.core.agent.tools.base import ToolContext

        ctx = ToolContext(config_manager=app.config_manager, workspace=tmp_path)
        result = await app.tool_manager.execute("plugin_hello", {}, ctx)
        assert not result.is_error and result.content == "plugin:hi"
        (tmp_path / "note.txt").write_text("hello", encoding="utf-8")
        hooked = await app.tool_manager.execute("read_file", {"path": "note.txt"}, ctx)
        assert "[plugin]" in hooked.content

        app.config_manager.add_bot(
            {"id": "plug-bot", "type": "mock", "name": "Plug", "enable": True, "config": {}}
        )
        await app.platform_manager.start_bot("plug-bot")
        adapter = app.platform_manager.get_adapter("plug-bot")
        await adapter.simulate_message("/ping", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        assert adapter.sent_messages[-1]["text"] == "plugin pong"
        await adapter.simulate_message("/plugin_tpl hello", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        assert "Plugin prompt: hello" in adapter.sent_messages[-1]["text"]
    finally:
        await app.stop()


def test_plugins_api_and_provider_thinking_virtual_hooks(tmp_path: Path) -> None:
    plugin_dir = tmp_path / "data" / "plugins" / "demo2"
    plugin_dir.mkdir(parents=True)
    (plugin_dir / "plugin.json").write_text(
        '{"id":"demo2","name":"Demo2","version":"0.1.0","entry":"plugin.py","enabled":true,'
        '"config_schema":[{"key":"api_key","type":"secret","label":"Key","default":""}]}',
        encoding="utf-8",
    )
    (plugin_dir / "plugin.py").write_text("def setup(api):\n    pass\n", encoding="utf-8")
    app = AliceApp(root=tmp_path)
    with TestClient(create_app(app)) as client:
        client.post("/api/v1/auth/setup", json={"password": "secret123"})
        plugins = client.get("/api/v1/plugins").json()["data"]
        assert any(p["id"] == "demo2" and p["loaded"] for p in plugins)
        updated = client.put(
            "/api/v1/plugins/demo2/config", json={"api_key": "secret-value"}
        ).json()["data"]
        assert updated["config"]["api_key"] == "********"
        disabled = client.post("/api/v1/plugins/demo2/enable", json={"enabled": False}).json()[
            "data"
        ]
        assert disabled["enabled"] is False

        app.config_manager.update_section(
            "providers",
            {"virtual_models": [{"id": "virtual/fast", "name": "Fast", "models": ["mock/echo"]}]},
        )
        model = app.provider_manager.get_model_config("virtual/fast")
        assert model["id"] == "mock/echo"
        assert model["virtual_id"] == "virtual/fast"
        provider = OpenAICompatibleProvider(
            source_config={"api_base": "https://example.com/v1", "api_key": "k"},
            model_config={"model": "demo"},
        )
        payload = provider._build_payload([{"role": "user", "content": "hi"}], None, "high")
        assert payload["reasoning_effort"] == "high"

    calls: list[str] = []

    async def before(messages, model_config):
        calls.append("before")
        return None

    async def after(model_config, error):
        calls.append("after")

    async def run_hooks() -> None:
        app.provider_manager.register_before_request_hook(before)
        app.provider_manager.register_after_response_hook(after)
        async for _ in app.provider_manager.chat_stream([{"role": "user", "content": "hi"}]):
            pass

    import asyncio

    asyncio.run(run_hooks())
    assert calls == ["before", "after"]


@pytest.mark.asyncio
async def test_session_branch_commands_and_export(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    await app.initialize()
    try:
        app.config_manager.add_bot(
            {"id": "branch-bot", "type": "mock", "name": "Branch", "enable": True, "config": {}}
        )
        await app.platform_manager.start_bot("branch-bot")
        adapter = app.platform_manager.get_adapter("branch-bot")
        await adapter.simulate_message("hello branch", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        sessions = await app.store.list_sessions()
        assert len(sessions) == 1
        await adapter.simulate_message("/clone", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        sessions = await app.store.list_sessions()
        assert len(sessions) == 2
        branch_messages = await app.store.list_messages(
            next(s["id"] for s in sessions if s["id"] != sessions[0]["id"])
        )
        assert any(m["content"] == "hello branch" for m in branch_messages)
        await adapter.simulate_message("/tree", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        tree_reply = adapter.sent_messages[-1]["text"]
        assert "会话分支" in tree_reply
        await adapter.simulate_message("/new", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        sessions = await app.store.list_sessions()
        assert len(sessions) == 3
        active_umo = "mock:branch-bot:friend:u1"
        active_id = await app.store.get_kv(f"active_session:{active_umo}")
        assert active_id in {s["id"] for s in sessions}
        await adapter.simulate_message(f"/switch {sessions[0]['id'][:8]}", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        assert "已切换到会话分支" in adapter.sent_messages[-1]["text"]
    finally:
        await app.stop()

    app2 = AliceApp(root=tmp_path)
    with TestClient(create_app(app2)) as client:
        client.post("/api/v1/auth/setup", json={"password": "secret123"})
        # Use an existing session exported from previous run.
        sessions = client.get("/api/v1/sessions").json()["data"]
        assert sessions
        sid = sessions[0]["id"]
        jsonl = client.get(f"/api/v1/sessions/{sid}/export", params={"format": "jsonl"})
        assert jsonl.status_code == 200
        assert '"type": "session"' in jsonl.text
        html = client.get(f"/api/v1/sessions/{sid}/export", params={"format": "html"})
        assert html.status_code == 200
        assert "<!doctype html>" in html.text
        branches = client.get(f"/api/v1/sessions/{sid}/branches").json()["data"]
        assert len(branches) >= 3
        target = branches[0]["id"]
        activated = client.post(f"/api/v1/sessions/{target}/activate").json()["data"]
        assert activated["active_session_id"] == target
        refreshed = client.get(f"/api/v1/sessions/{sid}/branches").json()["data"]
        assert next(b for b in refreshed if b["id"] == target)["is_active"] is True


@pytest.mark.asyncio
async def test_delete_active_branch_switches_to_remaining(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    await app.initialize()
    try:
        umo = "mock:x:friend:u1"
        first = await app.store.get_or_create_session(umo)
        await app.store.add_message(first["id"], "user", "hello")
        branch = await app.store.create_session_branch(umo, first["id"], label="克隆")
        await app.store.set_active_session(umo, branch["id"])
        await app.store.delete_session(branch["id"])
        assert await app.store.get_active_session_id(umo) == first["id"]
        await app.store.delete_session(first["id"])
        assert await app.store.get_active_session_id(umo) == ""
    finally:
        await app.stop()


def test_plugin_zip_and_folder_upload_parse_install(tmp_path: Path) -> None:
    import base64
    import io
    import zipfile

    app = AliceApp(root=tmp_path)
    with TestClient(create_app(app)) as client:
        client.post("/api/v1/auth/setup", json={"password": "secret123"})
        manifest = {
            "id": "zip-demo",
            "name": "Zip Demo",
            "version": "1.2.0",
            "description": "from zip",
            "entry": "plugin.py",
            "enabled": True,
            "config_schema": [{"key": "token", "type": "secret", "label": "Token"}],
        }
        plugin_py = (
            "from alice_agent.core.agent.tools.base import FunctionTool, ToolResult\n"
            "def setup(api):\n"
            "    async def hi(args, ctx):\n"
            "        return ToolResult(content='zip-hi')\n"
            "    api.register_tool(FunctionTool(name='zip_hi', description='zip', parameters={'type':'object','properties':{}}, fn=hi))\n"
        )
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("zip-demo/plugin.json", __import__("json").dumps(manifest))
            zf.writestr("zip-demo/plugin.py", plugin_py)
        zip_bytes = buf.getvalue()
        preview = client.post(
            "/api/v1/plugins/parse-zip",
            content=zip_bytes,
            headers={"Content-Type": "application/zip"},
        )
        assert preview.status_code == 200, preview.text
        preview_data = preview.json()["data"]
        assert preview_data["manifest"]["id"] == "zip-demo"
        assert "plugin.py" in preview_data["files"]
        installed = client.post(
            "/api/v1/plugins/import-zip",
            content=zip_bytes,
            headers={"Content-Type": "application/zip"},
        )
        assert installed.status_code == 200, installed.text
        assert installed.json()["data"]["plugin"]["loaded"] is True
        assert (tmp_path / "data" / "plugins" / "zip-demo" / "plugin.py").is_file()

        folder_manifest = {
            "id": "folder-demo",
            "name": "Folder Demo",
            "version": "0.2.0",
            "entry": "plugin.py",
        }
        folder_payload = {
            "folder_name": "folder-demo",
            "files": [
                {
                    "path": "folder-demo/plugin.json",
                    "content_base64": base64.b64encode(
                        __import__("json").dumps(folder_manifest).encode()
                    ).decode(),
                },
                {
                    "path": "folder-demo/plugin.py",
                    "content_base64": base64.b64encode(b"def setup(api):\n    pass\n").decode(),
                },
            ],
        }
        folder_preview = client.post("/api/v1/plugins/parse-folder", json=folder_payload)
        assert folder_preview.status_code == 200, folder_preview.text
        assert folder_preview.json()["data"]["manifest"]["id"] == "folder-demo"
        folder_installed = client.post("/api/v1/plugins/import-folder", json=folder_payload)
        assert folder_installed.status_code == 200, folder_installed.text
        assert folder_installed.json()["data"]["plugin"]["loaded"] is True
        ids = {p["id"] for p in client.get("/api/v1/plugins").json()["data"]}
        assert {"zip-demo", "folder-demo"} <= ids

        bad = client.post(
            "/api/v1/plugins/parse-folder",
            json={"folder_name": "bad", "files": []},
        )
        assert bad.status_code == 422
        bad_zip = client.post(
            "/api/v1/plugins/parse-zip",
            content=b"not-zip",
            headers={"Content-Type": "application/zip"},
        )
        assert bad_zip.status_code == 422
