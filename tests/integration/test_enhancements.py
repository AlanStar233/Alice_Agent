from __future__ import annotations

import asyncio
import time
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from alice_agent.app import AliceApp
from alice_agent.core.events.models import MessageChain
from alice_agent.core.platform.adapters.telegram import TelegramBotAdapter
from alice_agent.dashboard.server import create_app


def _client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(AliceApp(root=tmp_path)))


def _login(client: TestClient) -> None:
    client.post("/api/v1/auth/setup", json={"password": "secret123"})


def test_custom_commands_session_search_and_usage_export(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        _login(client)
        current = client.get("/api/v1/config/commands").json()["data"]["values"]
        payload = {
            **current,
            "custom_commands": [
                {
                    "name": "hello",
                    "aliases": ["hi"],
                    "description": "greeting",
                    "usage": "/hello",
                    "response": "Hello {arg1}: {args}",
                    "permission": "user",
                    "scope": "all",
                    "enabled": True,
                }
            ],
        }
        saved = client.put("/api/v1/config/commands", json=payload)
        assert saved.status_code == 200

        client.post(
            "/api/v1/bots",
            json={"id": "cmd-bot", "type": "mock", "name": "Cmd Bot", "enable": True, "config": {}},
        )
        client.post("/api/v1/bots/cmd-bot/simulate", json={"text": "/hi there", "user_id": "u1"})

        messages = []
        sessions = []
        for _ in range(60):
            sessions = client.get("/api/v1/sessions", params={"q": "hi there"}).json()["data"]
            if sessions:
                detail = client.get(f"/api/v1/sessions/{sessions[0]['id']}/messages")
                messages = detail.json()["data"]["messages"]
                if messages and messages[-1]["role"] == "assistant":
                    break
            time.sleep(0.05)
        assert sessions
        assert messages[-1]["content"] == "Hello there: there"

        export = client.get("/api/v1/stats/usage/export", params={"hours": 24, "format": "csv"})
        assert export.status_code == 200
        assert "text/csv" in export.headers["content-type"]
        assert "type,key,display_name" in export.text

        # Knowledge schema exposes Rerank controls; provider schema/UI supports image generation type.
        schema = client.get("/api/v1/meta/config-schema").json()["data"]
        knowledge_fields = {field["key"] for field in schema["knowledge"]["fields"]}
        assert {"rerank_enabled", "rerank_model_id"} <= knowledge_fields
        model_fields = next(
            field for field in schema["providers"]["fields"] if field["key"] == "models"
        )["item_fields"]
        type_field = next(field for field in model_fields if field["key"] == "model_type")
        assert {"rerank", "image"} <= {option["value"] for option in type_field["options"]}


def test_telegram_adapter_convert_and_chunked_send() -> None:
    config = SimpleNamespace(data_dir="/tmp")
    adapter = TelegramBotAdapter(
        {"id": "tg", "name": "TG", "config": {"bot_token": "token"}},
        SimpleNamespace(config_manager=config, event_sink=lambda event: None),
    )

    async def run() -> None:
        incoming = await adapter.convert_message(
            {
                "update_id": 1,
                "message": {
                    "message_id": 7,
                    "date": 1700000000,
                    "chat": {"id": 42, "type": "group"},
                    "from": {"id": 9, "username": "alice"},
                    "text": "hello tg",
                },
            }
        )
        assert incoming.message_str == "hello tg"
        assert incoming.session_id == "42"
        assert incoming.group_id == "42"
        assert incoming.sender_name == "alice"

        calls = []

        async def fake_api(method: str, payload: dict | None = None):
            calls.append((method, payload))
            return {}

        adapter._api = fake_api  # type: ignore[method-assign]
        chain = MessageChain.message("x" * 4500)
        await adapter._send_chain("42", chain)
        assert [method for method, _ in calls] == ["sendMessage", "sendMessage"]
        assert all(len(payload["text"]) <= 4000 for _, payload in calls)

    asyncio.run(run())
