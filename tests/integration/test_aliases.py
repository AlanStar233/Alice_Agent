from __future__ import annotations

import logging
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from alice_agent.app import AliceApp
from alice_agent.dashboard.server import create_app


def test_alias_api_enriches_sessions(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    with TestClient(create_app(app)) as client:
        client.post("/api/v1/auth/setup", json={"password": "secret123"})
        umo = "mock:alias-bot:friend:u1"

        saved = client.put("/api/v1/aliases", json={"umo": umo, "alias": "社区运营群"}).json()[
            "data"
        ]
        assert saved[umo] == "社区运营群"
        assert client.get("/api/v1/aliases").json()["data"][umo] == "社区运营群"

        client.post(
            "/api/v1/bots",
            json={
                "id": "alias-bot",
                "type": "mock",
                "name": "Alias Bot",
                "enable": True,
                "config": {},
            },
        )
        client.post(
            "/api/v1/bots/alias-bot/simulate",
            json={"text": "你好", "user_id": "u1"},
        )
        sessions = []
        for _ in range(50):
            sessions = client.get("/api/v1/sessions").json()["data"]
            if sessions:
                break
            time.sleep(0.05)
        assert sessions
        session = sessions[0]
        assert session["alias"] == "社区运营群"
        assert session["display_name"] == "社区运营群"

        detail = client.get(f"/api/v1/sessions/{session['id']}/messages").json()["data"]
        assert detail["session"]["alias"] == "社区运营群"

        # clear alias via DELETE
        cleared = client.delete("/api/v1/aliases", params={"umo": umo}).json()["data"]
        assert umo not in cleared
        sessions = client.get("/api/v1/sessions").json()["data"]
        assert sessions[0]["alias"] == ""
        assert sessions[0]["display_name"] == umo


@pytest.mark.asyncio
async def test_alias_appears_in_conversation_logs(tmp_path: Path, caplog) -> None:
    app = AliceApp(root=tmp_path)
    await app.initialize()
    try:
        umo = "mock:log-bot:friend:u1"
        app.config_manager.set_umo_alias(umo, "普拉娜测试会话")
        app.config_manager.add_bot(
            {"id": "log-bot", "type": "mock", "name": "Log Bot", "enable": True, "config": {}}
        )
        await app.platform_manager.start_bot("log-bot")
        adapter = app.platform_manager.get_adapter("log-bot")
        with caplog.at_level(logging.INFO):
            await adapter.simulate_message("你好", user_id="u1")
            await app.bus.wait_idle(timeout=5)
        messages = [r.getMessage() for r in caplog.records]
        assert any("收到消息" in m and "普拉娜测试会话" in m and "你好" in m for m in messages)
        assert any("回复消息" in m and "普拉娜测试会话" in m for m in messages)
    finally:
        await app.stop()


def test_group_sender_alias_from_friend_umo(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    with TestClient(create_app(app)) as client:
        client.post("/api/v1/auth/setup", json={"password": "secret123"})
        friend_umo = "mock:group-bot:friend:u1"
        group_umo = "mock:group-bot:group:g1"
        client.put("/api/v1/aliases", json={"umo": friend_umo, "alias": "Alan"})
        client.put("/api/v1/aliases", json={"umo": group_umo, "alias": "小群"})
        client.post(
            "/api/v1/bots",
            json={
                "id": "group-bot",
                "type": "mock",
                "name": "Group Bot",
                "enable": True,
                "config": {},
            },
        )
        client.post(
            "/api/v1/bots/group-bot/simulate",
            json={"text": "群里你好", "user_id": "u1", "group_id": "g1"},
        )
        sessions = []
        for _ in range(50):
            sessions = client.get("/api/v1/sessions").json()["data"]
            if any(s["umo"] == group_umo for s in sessions):
                break
            time.sleep(0.05)
        session = next(s for s in sessions if s["umo"] == group_umo)
        assert session["alias"] == "小群"
        detail = client.get(f"/api/v1/sessions/{session['id']}/messages").json()["data"]
        user_messages = [m for m in detail["messages"] if m["role"] == "user"]
        assert user_messages
        meta = user_messages[0]["meta"]
        assert meta["sender_id"] == "u1"
        assert meta["sender_umo"] == friend_umo
        assert meta["sender_alias"] == "Alan"
        assert meta["sender_label"] == "Alan"
