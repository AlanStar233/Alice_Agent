from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from alice_agent.app import AliceApp
from alice_agent.cli import main as cli_main
from alice_agent.core.agent.tools.base import ToolContext
from alice_agent.core.agent.tools.manager import ToolManager
from alice_agent.core.config.manager import ConfigManager
from alice_agent.core.session.store import _SCHEMA, SCHEMA_VERSION, SessionStore
from alice_agent.dashboard.server import create_app


def test_audit_logs_rpc_and_provider_health_api(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    with TestClient(create_app(app)) as client:
        client.post("/api/v1/auth/setup", json={"password": "secret123"})
        updated = client.put("/api/v1/config/agent", json={"reasoning_visible": True})
        assert updated.status_code == 200

        logs = client.get("/api/v1/audit").json()["data"]
        actions = [row["action"] for row in logs["items"]]
        assert "PUT /api/v1/config/agent" in actions
        row = next(row for row in logs["items"] if row["action"] == "PUT /api/v1/config/agent")
        assert row["actor"] == "admin"
        assert row["detail"]["status"] == 200

        audit = client.get("/api/v1/audit", params={"q": "config/agent"}).json()["data"]
        assert audit["total"] >= 1

        health = client.get("/api/v1/providers/health").json()["data"]
        assert any(item["model_id"] == "mock/echo" for item in health)
        checked = client.post("/api/v1/providers/health/check").json()["data"]
        assert checked["results"][0]["status"] == "available"
        reset = client.post(
            "/api/v1/providers/health/reset", json={"model_id": "mock/echo"}
        ).json()["data"]
        assert reset["health"][0]["state"] == "closed"

        describe = client.post(
            "/api/v1/rpc",
            json={"jsonrpc": "2.0", "id": "1", "method": "system.describe", "params": {}},
        ).json()
        assert describe["result"]["name"] == "Alice_Agent"
        assert "bots.list" in describe["result"]["methods"]

        rpc_health = client.post(
            "/api/v1/rpc",
            json={"jsonrpc": "2.0", "id": "2", "method": "health", "params": {}},
        ).json()
        assert rpc_health["result"]["status"] == "ok"

        bots = client.post(
            "/api/v1/rpc",
            json={"jsonrpc": "2.0", "id": "3", "method": "bots.list", "params": {}},
        ).json()
        assert "result" in bots

        unknown = client.post(
            "/api/v1/rpc",
            json={"jsonrpc": "2.0", "id": "4", "method": "not.real", "params": {}},
        ).json()
        assert unknown["error"]["code"] == -32601


def test_skills_companion_files_and_explicit_invocation(tmp_path: Path) -> None:
    skill_dir = tmp_path / ".alice" / "skills" / "draft-review"
    (skill_dir / "references").mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: draft-review\ndescription: 稿件研判\n---\n# 步骤\n先读 references/guide.md",
        encoding="utf-8",
    )
    (skill_dir / "references" / "guide.md").write_text("指南正文：先看标题", encoding="utf-8")

    app = AliceApp(root=tmp_path)
    with TestClient(create_app(app)) as client:
        client.post("/api/v1/auth/setup", json={"password": "secret123"})
        detail = client.get("/api/v1/skills/draft-review").json()["data"]
        assert any(item["path"] == "references/guide.md" for item in detail["files"])
        guide = client.get(
            "/api/v1/skills/draft-review/file", params={"path": "references/guide.md"}
        ).json()["data"]
        assert "指南正文" in guide["content"]
        traversal = client.get(
            "/api/v1/skills/draft-review/file", params={"path": "../other/SKILL.md"}
        )
        assert traversal.status_code == 422

        # read_skill supports the file parameter.
        manager = ConfigManager(root=tmp_path)
        tools = ToolManager(manager)
        ctx = ToolContext(config_manager=manager, workspace=tmp_path)
        import asyncio

        result = asyncio.run(
            tools.execute(
                "read_skill", {"name": "draft-review", "file": "references/guide.md"}, ctx
            )
        )
        assert not result.is_error
        assert "指南正文" in result.content


@pytest.mark.asyncio
async def test_skill_command_expands_skill_into_prompt(tmp_path: Path) -> None:
    skill_dir = tmp_path / ".alice" / "skills" / "draft-review"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: draft-review\ndescription: 稿件研判\n---\n# 步骤\n检查标题",
        encoding="utf-8",
    )
    app = AliceApp(root=tmp_path)
    await app.initialize()
    try:
        app.config_manager.add_bot(
            {"id": "mock-cmd", "type": "mock", "name": "Mock", "enable": True, "config": {}}
        )
        await app.platform_manager.start_bot("mock-cmd")
        adapter = app.platform_manager.get_adapter("mock-cmd")
        event = await adapter.simulate_message("/skill:draft-review 看看这篇", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        assert adapter.sent_messages
        sessions = await app.store.list_sessions()
        messages = await app.store.list_messages(sessions[0]["id"])
        assert '<invoked_skill name="draft-review">' in messages[0]["content"]
        assert "检查标题" in messages[0]["content"]
        assert "看看这篇" in messages[0]["content"]
        trace = await app.store.get_trace(event.trace_id)
        assert any(item["event"] == "skill_invoked" for item in trace)
    finally:
        await app.stop()


def test_data_dir_migration_backup_and_cli_json(tmp_path: Path, capsys) -> None:
    # Custom data dir is isolated from workspace root.
    custom = tmp_path / "custom-data"
    manager = ConfigManager(root=tmp_path / "workspace", data_dir=custom)
    manager.ensure_initialized()
    assert manager.config_path == custom / "config" / "config.yaml"
    assert manager.data_dir == custom.resolve()

    env_root = tmp_path / "env-workspace"
    env_data = tmp_path / "env-data"
    old_env = os.environ.get("ALICE_AGENT_DATA_DIR")
    os.environ["ALICE_AGENT_DATA_DIR"] = str(env_data)
    try:
        env_manager = ConfigManager(root=env_root)
        assert env_manager.data_dir == env_data.resolve()
    finally:
        if old_env is None:
            os.environ.pop("ALICE_AGENT_DATA_DIR", None)
        else:
            os.environ["ALICE_AGENT_DATA_DIR"] = old_env

    # Old database without user_version gets backed up and migrated.
    db_path = tmp_path / "legacy" / "alice.db"
    db_path.parent.mkdir(parents=True)
    conn = sqlite3.connect(db_path)
    conn.executescript(_SCHEMA)
    conn.commit()
    conn.close()

    import asyncio

    store = SessionStore(db_path, backup_dir=tmp_path / "backups")
    asyncio.run(store.initialize())
    assert store.migrations_applied == [2, 3, 4, 5, 6]
    assert Path(store.last_migration_backup).is_file()
    assert SCHEMA_VERSION == 6
    asyncio.run(store.record_audit("test_action", target="x", detail={"ok": True}))
    rows = asyncio.run(store.list_audit_logs(action="test_action"))
    assert rows and rows[0]["detail"]["ok"] is True
    asyncio.run(store.close())

    # CLI JSON output for config check.
    code = cli_main(["check", "--root", str(tmp_path / "workspace"), "--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True


def test_sdk_login_rpc_and_trust_cli(tmp_path: Path, capsys) -> None:
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from alice_agent.sdk import AliceClient, AliceSDKError

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            return

        def _reply(self, status: int, payload: dict, cookie: bool = False) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            if cookie:
                self.send_header("Set-Cookie", "alice_session=test-token; Path=/")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length) or b"{}")
            if self.path == "/api/v1/auth/login":
                if body.get("password") == "secret":
                    self._reply(200, {"data": {"username": "admin"}, "error": None}, cookie=True)
                else:
                    self._reply(
                        401,
                        {"data": None, "error": {"code": "invalid_credentials", "message": "bad"}},
                    )
                return
            if self.path == "/api/v1/rpc":
                if "alice_session=test-token" not in self.headers.get("Cookie", ""):
                    self._reply(
                        401,
                        {
                            "data": None,
                            "error": {"code": "unauthorized", "message": "login required"},
                        },
                    )
                    return
                self._reply(
                    200,
                    {
                        "jsonrpc": "2.0",
                        "id": body.get("id"),
                        "result": {"pong": body.get("method")},
                    },
                )
                return
            self._reply(404, {"data": None, "error": {"code": "not_found", "message": "no"}})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_address[1]}"
        with AliceClient(base_url, password="secret") as client:
            assert client.rpc("health") == {"pong": "health"}
        try:
            AliceClient(base_url, password="wrong")
        except AliceSDKError as exc:
            assert exc.status == 401
        else:
            raise AssertionError("expected login failure")
    finally:
        server.shutdown()
        server.server_close()

    workspace = tmp_path / "trusted-workspace"
    workspace.mkdir()
    code = cli_main(["trust", "--root", str(workspace), "--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert str(workspace.resolve()) in payload["trusted_projects"]

    from alice_agent.core.utils.trust import workspace_trust_status

    manager = ConfigManager(root=workspace)
    manager.load()
    manager.update_section("security", {"require_workspace_trust": True})
    assert workspace_trust_status(manager, workspace)["trusted"] is True
    assert workspace_trust_status(manager, tmp_path / "unknown")["trusted"] is False
