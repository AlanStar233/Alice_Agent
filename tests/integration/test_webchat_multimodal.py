from __future__ import annotations

import base64
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from alice_agent.app import AliceApp
from alice_agent.dashboard.server import create_app


@pytest.mark.asyncio
async def test_chat_service_accepts_image_attachments(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    await app.initialize()
    try:
        incoming_dir = tmp_path / "data" / "incoming"
        incoming_dir.mkdir(parents=True, exist_ok=True)
        image_path = incoming_dir / "webchat-test.png"
        png = b"\x89PNG\r\n\x1a\n" + b"fake-png"
        image_path.write_bytes(png)
        events = []
        async for event in app.chat_service.stream_turn(
            "请看这张图",
            attachments=[
                {
                    "kind": "image",
                    "file": "data/incoming/webchat-test.png",
                    "name": "webchat-test.png",
                    "mime_type": "image/png",
                }
            ],
            is_admin=True,
        ):
            events.append(event)
        assert any(event["type"] == "done" for event in events)
        done = next(event for event in events if event["type"] == "done")
        assert "请看这张图" in done["text"]
        session = await app.store.get_session(done["session_id"])
        assert session is not None
        messages = await app.store.list_messages(done["session_id"])
        user_message = next(m for m in messages if m["role"] == "user")
        assert user_message["meta"]["images"][0]["url"] == (
            "/api/v1/media/incoming/webchat-test.png"
        )
    finally:
        await app.stop()


def test_live_chat_ws_accepts_base64_attachment(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    png = b"\x89PNG\r\n\x1a\n" + b"ws-png"
    with TestClient(create_app(app)) as client:
        client.post("/api/v1/auth/setup", json={"password": "secret123"})
        with client.websocket_connect("/api/v1/live-chat/ws") as ws:
            assert ws.receive_json()["type"] == "ready"
            ws.send_json(
                {
                    "type": "chat",
                    "message": "看看附件",
                    "attachments": [
                        {
                            "kind": "image",
                            "name": "ws.png",
                            "mime_type": "image/png",
                            "data": base64.b64encode(png).decode(),
                        }
                    ],
                }
            )
            types = []
            done = None
            for _ in range(80):
                message = ws.receive_json()
                types.append(message.get("type"))
                if message.get("type") == "error":
                    raise AssertionError(message.get("message"))
                if message.get("type") == "done":
                    done = message
                    break
            assert done is not None
            assert "看看附件" in done["text"]
        sessions = client.get("/api/v1/sessions").json()["data"]
        sessions = [item for item in sessions if item["platform"] == "webchat"]
        assert sessions
        detail = client.get(f"/api/v1/sessions/{sessions[0]['id']}/messages").json()["data"]
        user_message = next(m for m in detail["messages"] if m["role"] == "user")
        assert user_message["meta"]["images"]
        saved_url = user_message["meta"]["images"][0]["url"]
        media = client.get(saved_url)
        assert media.status_code == 200
        assert media.content == png
