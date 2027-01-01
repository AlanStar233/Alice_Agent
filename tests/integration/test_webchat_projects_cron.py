from __future__ import annotations

import asyncio
import time
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from alice_agent.app import AliceApp
from alice_agent.core.cron.manager import next_cron_time, next_run_timestamp, validate_cron_expr
from alice_agent.dashboard.server import create_app


def _setup_admin(client: TestClient) -> None:
    client.post("/api/v1/auth/setup", json={"password": "secret123"})


def test_open_api_keys_scopes_chat_and_push(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    with TestClient(create_app(app)) as client:
        _setup_admin(client)
        created_bot = client.post(
            "/api/v1/bots",
            json={
                "id": "openbot",
                "type": "mock",
                "name": "Open Bot",
                "enable": True,
                "config": {},
            },
        )
        assert created_bot.status_code == 200

        created = client.post(
            "/api/v1/api-keys", json={"name": "外部系统", "scopes": ["chat", "im"]}
        ).json()["data"]
        raw_key = created["key"]
        assert raw_key.startswith("ak_")
        assert created["key_prefix"] == raw_key[:14]
        assert created["scopes"] == ["chat", "im"]
        # List never returns plaintext or hash.
        listed = client.get("/api/v1/api-keys").json()["data"]["keys"]
        assert listed and "key" not in listed[0] and "key_hash" not in listed[0]

        saved_cookie = client.cookies.get("alice_session")
        assert saved_cookie
        client.cookies.clear()
        client.headers.update({"Authorization": f"Bearer {raw_key}"})

        me = client.get("/api/v1/open/me").json()["data"]
        assert me["via"] == "api_key"
        assert set(me["scopes"]) == {"chat", "im"}

        chat = client.post("/api/v1/open/chat", json={"message": "你好 API"})
        assert chat.status_code == 200
        result = chat.json()["data"]
        assert "[mock] 收到：你好 API" in result["reply"]
        assert result["session_id"]
        assert result["error"] == ""

        # Missing scope -> 403 with details.
        denied = client.get("/api/v1/open/sessions")
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "insufficient_scope"

        # SSE streaming.
        streamed = client.post("/api/v1/open/chat", json={"message": "流式", "stream": True})
        assert streamed.status_code == 200
        assert "text/event-stream" in streamed.headers["content-type"]
        assert '"type": "done"' in streamed.text

        # Proactive push via scope im.
        pushed = client.post(
            "/api/v1/open/push",
            json={
                "target_umo": "mock:openbot:friend:u1",
                "msg_type": "text",
                "content": "API 推送",
            },
        )
        assert pushed.status_code == 200
        assert pushed.json()["data"]["ok"] is True
        adapter = app.platform_manager.get_adapter("openbot")
        assert any(item.get("text") == "API 推送" for item in adapter.sent_messages)

        # Invalid key -> 401; revoked key -> 401.
        client.headers.update({"Authorization": "Bearer ak_invalid"})
        assert client.get("/api/v1/open/me").status_code == 401
        client.cookies.set("alice_session", saved_cookie)
        client.headers.pop("Authorization", None)
        revoked = client.post(f"/api/v1/api-keys/{created['id']}/revoke")
        assert revoked.status_code == 200
        client.cookies.clear()
        client.headers.update({"Authorization": f"Bearer {raw_key}"})
        assert client.get("/api/v1/open/me").status_code == 401
        assert "已吊销" in client.get("/api/v1/open/me").json()["error"]["message"]


def test_chat_projects_and_live_chat_websocket(tmp_path: Path) -> None:
    workspace_dir = tmp_path / "workspace" / "review"
    (workspace_dir / "docs").mkdir(parents=True)
    (workspace_dir / "docs" / "readme.md").write_text("项目手册内容", encoding="utf-8")

    app = AliceApp(root=tmp_path)
    with TestClient(create_app(app)) as client:
        _setup_admin(client)
        client.put(
            "/api/v1/config/agents",
            json={
                "profiles": [
                    {
                        "id": "review-agent",
                        "name": "研判助手",
                        "description": "专注社区研判",
                        "system_prompt": "你是社区研判助手",
                        "enabled": True,
                    }
                ]
            },
        )
        agents = client.get("/api/v1/chat/agents").json()["data"]
        assert any(item["id"] == "default" for item in agents)
        assert any(item["id"] == "review-agent" and item["name"] == "研判助手" for item in agents)
        created = client.post(
            "/api/v1/chat-projects",
            json={
                "name": "社区研判",
                "description": "B站社区内容研判项目",
                "workspace_dir": "workspace/review",
                "system_prompt": "回答时聚焦社区风险",
            },
        )
        assert created.status_code == 200
        project = created.json()["data"]
        project_id = project["id"]
        assert project["workspace_path"].endswith("workspace/review")

        files = client.get(f"/api/v1/chat-projects/{project_id}/files").json()["data"]
        assert any(entry["name"] == "docs" and entry["is_dir"] for entry in files["entries"])
        sub = client.get(
            f"/api/v1/chat-projects/{project_id}/files", params={"path": "docs"}
        ).json()["data"]
        assert any(entry["path"] == "docs/readme.md" for entry in sub["entries"])
        preview = client.get(
            f"/api/v1/chat-projects/{project_id}/file", params={"path": "docs/readme.md"}
        ).json()["data"]
        assert preview["kind"] == "text" and "项目手册内容" in preview["content"]
        download = client.get(
            f"/api/v1/chat-projects/{project_id}/download", params={"path": "docs/readme.md"}
        )
        assert download.status_code == 200
        traversal = client.get(
            f"/api/v1/chat-projects/{project_id}/file", params={"path": "../../etc/passwd"}
        )
        assert traversal.status_code == 422

        with client.websocket_connect("/api/v1/live-chat/ws") as ws:
            ready = ws.receive_json()
            assert ready["type"] == "ready"
            ws.send_json(
                {
                    "type": "chat",
                    "message": "你好 Web",
                    "project_id": project_id,
                    "agent_id": "review-agent",
                }
            )
            events = []
            for _ in range(100):
                event = ws.receive_json()
                events.append(event)
                if event["type"] == "done":
                    break
            done = events[-1]
            assert done["type"] == "done"
            assert "[mock] 收到：你好 Web" in done["text"]
            session_id = done["session_id"]
            assert session_id
            assert any(item["type"] == "start" for item in events)
            assert any(item["type"] == "delta" for item in events)

        detail = client.get(f"/api/v1/sessions/{session_id}/messages").json()["data"]
        assert detail["session"]["project_id"] == project_id
        assert any(
            msg["role"] == "user" and "你好 Web" in msg["content"] for msg in detail["messages"]
        )
        trace = app.store.get_trace(done["trace_id"])
        trace_items = asyncio.run(trace)
        start_event = next(item for item in trace_items if item["event"] == "agent_start")
        assert start_event["data"]["agent_id"] == "review-agent"
        assert start_event["data"]["agent_name"] == "研判助手"
        prompt_event = next(item for item in trace_items if item["event"] == "prompt_built")
        assert prompt_event["data"]["workspace"] == str(workspace_dir.resolve())

        sessions = client.get(f"/api/v1/chat-projects/{project_id}/sessions").json()["data"]
        assert any(item["id"] == session_id for item in sessions)
        project_after = client.get("/api/v1/chat-projects").json()["data"][0]
        assert project_after["session_count"] == 1

        # Creating a project session from API.
        new_session = client.post(f"/api/v1/chat-projects/{project_id}/sessions").json()["data"]
        assert new_session["project_id"] == project_id

        deleted = client.delete(f"/api/v1/chat-projects/{project_id}")
        assert deleted.status_code == 200
        assert client.get("/api/v1/chat-projects").json()["data"] == []
        # Sessions survive deletion but are detached.
        detached = client.get(f"/api/v1/sessions/{session_id}/messages").json()["data"]
        assert detached["session"]["project_id"] == ""


def test_cron_job_validation_manual_run_and_parser(tmp_path: Path) -> None:
    validate_cron_expr("*/5 * * * 1-5")
    base = datetime(2026, 1, 5, 8, 58).astimezone()  # Monday
    nxt = next_cron_time("*/5 9 * * 1-5", base)
    assert nxt.hour == 9 and nxt.minute == 0 and nxt.day == 5
    nxt2 = next_cron_time("0 9 * * *", datetime(2026, 1, 5, 9, 0).astimezone())
    assert nxt2.day == 6 and nxt2.hour == 9 and nxt2.minute == 0
    with pytest.raises(ValueError):
        validate_cron_expr("bad cron")
    assert (
        next_run_timestamp({"schedule_type": "interval", "interval_seconds": 30}, after=100) == 130
    )

    app = AliceApp(root=tmp_path)
    with TestClient(create_app(app)) as client:
        _setup_admin(client)
        client.post(
            "/api/v1/bots",
            json={
                "id": "cronbot",
                "type": "mock",
                "name": "Cron Bot",
                "enable": True,
                "config": {},
            },
        )
        user_umo = "mock:cronbot:friend:u1"
        created = client.post(
            "/api/v1/cron/jobs",
            json={
                "name": "每日研判",
                "schedule_type": "cron",
                "cron_expr": "0 9 * * *",
                "target_umo": user_umo,
                "prompt": "请汇总今日社区热点",
                "enabled": True,
            },
        )
        assert created.status_code == 200
        job = created.json()["data"]
        assert job["next_run_at"] > time.time()

        bad = client.post(
            "/api/v1/cron/jobs",
            json={
                "name": "bad",
                "schedule_type": "cron",
                "cron_expr": "bad",
                "target_umo": user_umo,
                "prompt": "x",
            },
        )
        assert bad.status_code == 422

        listed = client.get("/api/v1/cron/jobs").json()["data"]
        assert any(item["id"] == job["id"] for item in listed)

        run = client.post(f"/api/v1/cron/jobs/{job['id']}/run").json()["data"]
        assert run["ok"] is True, run
        assert "[mock] 收到：请汇总今日社区热点" in run["reply"]
        adapter = app.platform_manager.get_adapter("cronbot")
        assert any(
            "[mock] 收到：请汇总今日社区热点" in str(item.get("text") or "")
            for item in adapter.sent_messages
        )
        after = client.get("/api/v1/cron/jobs").json()["data"][0]
        assert after["last_status"] == "ok"
        assert after["last_run_at"] > 0

        toggled = client.patch(f"/api/v1/cron/jobs/{job['id']}", json={"enabled": False}).json()[
            "data"
        ]
        assert toggled["enabled"] is False and toggled["next_run_at"] is None
        deleted = client.delete(f"/api/v1/cron/jobs/{job['id']}")
        assert deleted.status_code == 200
        assert client.get("/api/v1/cron/jobs").json()["data"] == []


def test_live_chat_auto_generates_session_title(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    with TestClient(create_app(app)) as client:
        _setup_admin(client)

        async def fake_title(message: str, reply: str, *, model_id: str | None = None) -> str:
            return "自动生成的标题"

        app.chat_service._generate_title = fake_title  # type: ignore[method-assign]
        with client.websocket_connect("/api/v1/live-chat/ws") as ws:
            assert ws.receive_json()["type"] == "ready"
            ws.send_json({"type": "chat", "message": "帮我看看这个账号最近发了什么"})
            done: dict = {}
            title_event: dict = {}
            for _ in range(50):
                event = ws.receive_json()
                if event.get("type") == "done":
                    done = event
                elif event.get("type") == "session_title":
                    title_event = event
                if done and title_event:
                    break
            assert done["session_id"]
            assert title_event["title"] == "自动生成的标题"
            assert title_event["session_id"] == done["session_id"]
        sessions = client.get("/api/v1/sessions").json()["data"]
        session = next(item for item in sessions if item["id"] == done["session_id"])
        assert session["title"] == "自动生成的标题"
