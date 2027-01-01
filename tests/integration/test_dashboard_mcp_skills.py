from __future__ import annotations

import sys
from pathlib import Path

import yaml
from fastapi.testclient import TestClient

from alice_agent.app import AliceApp
from alice_agent.dashboard.server import create_app

SERVER_SCRIPT = '''
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("calc-server")

@mcp.tool()
def add(a: int, b: int) -> int:
    """Add two integers."""
    return a + b

if __name__ == "__main__":
    mcp.run()
'''


def _login(client: TestClient) -> None:
    client.post("/api/v1/auth/setup", json={"password": "secret123"})


def test_mcp_test_tools_and_manual_yaml_reload(tmp_path: Path) -> None:
    server_file = tmp_path / "calc_server.py"
    server_file.write_text(SERVER_SCRIPT, encoding="utf-8")
    skill_dir = tmp_path / ".alice" / "skills" / "draft-review"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: draft-review\ndescription: 稿件研判\n---\n# Draft Review\n详细步骤",
        encoding="utf-8",
    )

    app = AliceApp(root=tmp_path)
    with TestClient(create_app(app)) as client:
        _login(client)

        # 1. Test a config that is not saved yet (form test path)
        server_cfg = {
            "id": "calc",
            "name": "Calc",
            "transport": "stdio",
            "command": sys.executable,
            "args": [str(server_file)],
            "env": {},
            "enabled": True,
            "timeout": 20,
        }
        tested = client.post("/api/v1/mcp/test", json={"server": server_cfg, "timeout": 10}).json()[
            "data"
        ]
        assert tested["state"] == "ready", tested
        assert any(t["name"] == "add" for t in tested["tools"])

        # 2. No MCP configured yet -> /tools only builtin
        tools_before = client.get("/api/v1/tools").json()["data"]
        names_before = {t["name"] for t in tools_before["tools"]}
        assert "read_file" in names_before
        assert "mcp__calc__add" not in names_before

        # 3. Simulate the user manually editing config.yaml while the process runs
        config_path = tmp_path / "data" / "config" / "config.yaml"
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        raw.setdefault("mcp", {})["servers"] = [server_cfg]
        config_path.write_text(
            yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8"
        )

        refreshed = client.post("/api/v1/mcp/refresh").json()["data"]
        assert len(refreshed) == 1
        assert refreshed[0]["id"] == "calc"
        assert refreshed[0]["state"] == "ready", refreshed[0]

        tools_after = client.get("/api/v1/tools").json()["data"]
        by_name = {t["name"]: t for t in tools_after["tools"]}
        assert "mcp__calc__add" in by_name
        assert by_name["mcp__calc__add"]["source"] == "mcp"
        assert by_name["mcp__calc__add"]["available"] is True
        assert by_name["mcp__calc__add"]["server_id"] == "calc"
        assert tools_after["mcp_servers"][0]["state"] == "ready"

        # 4. Test saved server by id (uses real secret/config)
        tested_saved = client.post(
            "/api/v1/mcp/test", json={"server_id": "calc", "timeout": 10}
        ).json()["data"]
        assert tested_saved["state"] == "ready"

        # 5. Skills list + detail content
        skills = client.get("/api/v1/skills").json()["data"]
        assert any(s["name"] == "draft-review" for s in skills)
        detail = client.get("/api/v1/skills/draft-review").json()["data"]
        assert "详细步骤" in detail["content"]
        assert client.get("/api/v1/skills/not-exist").status_code == 404

        # 6. Permission deny is reflected in tools listing
        client.put("/api/v1/config/tools", json={"deny": ["mcp__calc__add"]})
        denied = {t["name"]: t for t in client.get("/api/v1/tools").json()["data"]["tools"]}
        assert denied["mcp__calc__add"]["available"] is False


def test_mcp_server_crud_via_api(tmp_path: Path) -> None:
    server_file = tmp_path / "calc_server.py"
    server_file.write_text(SERVER_SCRIPT, encoding="utf-8")
    app = AliceApp(root=tmp_path)
    with TestClient(create_app(app)) as client:
        _login(client)
        assert client.get("/api/v1/mcp/servers").json()["data"] == []

        created = client.post(
            "/api/v1/mcp/servers",
            json={
                "id": "calc",
                "name": "计算服务",
                "transport": "stdio",
                "command": sys.executable,
                "args": [str(server_file)],
                "env": {},
                "enabled": True,
                "timeout": 20,
            },
        )
        assert created.status_code == 200
        data = created.json()["data"]
        assert data["server"]["id"] == "calc"
        assert data["server"]["name"] == "计算服务"
        assert data["status"]["state"] == "ready"
        assert any(t["name"] == "add" for t in data["status"]["tools"])

        listed = client.get("/api/v1/mcp/servers").json()["data"]
        assert len(listed) == 1 and listed[0]["id"] == "calc"

        # validation: stdio without command rejected
        bad = client.post("/api/v1/mcp/servers", json={"id": "bad", "transport": "stdio"})
        assert bad.status_code == 422
        assert bad.json()["error"]["code"] == "validation_error"

        # update display name
        updated = client.post(
            "/api/v1/mcp/servers",
            json={
                "id": "calc",
                "name": "Calc v2",
                "transport": "stdio",
                "command": sys.executable,
                "args": [str(server_file)],
                "enabled": True,
                "timeout": 20,
            },
        )
        assert updated.status_code == 200
        assert updated.json()["data"]["server"]["name"] == "Calc v2"

        deleted = client.delete("/api/v1/mcp/servers/calc")
        assert deleted.status_code == 200
        assert client.get("/api/v1/mcp/servers").json()["data"] == []
        assert client.get("/api/v1/mcp/status").json()["data"] == []
        assert client.delete("/api/v1/mcp/servers/calc").status_code == 404
