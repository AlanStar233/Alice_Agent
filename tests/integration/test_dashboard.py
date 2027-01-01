from __future__ import annotations

import base64
import json
from pathlib import Path

from fastapi.testclient import TestClient

from alice_agent.app import AliceApp
from alice_agent.core.platform.adapters.wecom_ai_bot.crypto import WecomCrypto
from alice_agent.dashboard.server import create_app


def _make_client(tmp_path: Path) -> TestClient:
    alice = AliceApp(root=tmp_path)
    return TestClient(create_app(alice))


def _login(client: TestClient) -> None:
    status = client.get("/api/v1/auth/status").json()["data"]
    assert status["initialized"] is False
    response = client.post("/api/v1/auth/setup", json={"password": "secret123"})
    assert response.status_code == 200
    assert response.json()["error"] is None


def test_dashboard_auth_config_bots_and_simulate(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        _login(client)
        assert client.get("/api/v1/auth/me").json()["data"]["username"] == "admin"
        # Unknown API route returns JSON 404 instead of 405 from SPA catch-all.
        assert client.post("/api/v1/not-a-real-route").status_code == 404

        schema = client.get("/api/v1/meta/config-schema").json()["data"]
        assert "agent" in schema
        adapters = client.get("/api/v1/meta/adapters").json()["data"]
        assert any(a["type"] == "wecom_ai_bot" for a in adapters)
        assert all(a["type"] != "mock" for a in adapters)

        # Config read/update with validation
        response = client.put("/api/v1/config/agent", json={"reasoning_visible": True})
        assert response.status_code == 200
        assert response.json()["data"]["values"]["reasoning_visible"] is True
        bad = client.put("/api/v1/config/streaming", json={"merge_interval_ms": 1})
        assert bad.status_code == 422
        assert bad.json()["error"]["code"] == "validation_error"

        # Providers schema/meta and test endpoint
        providers = client.get("/api/v1/config/providers").json()["data"]["values"]
        assert providers["default_model"] == "mock/echo"
        test_provider = client.post(
            "/api/v1/providers/test", json={"model_id": "mock/echo"}
        ).json()["data"]
        assert test_provider["ok"] is True

        # Create a mock bot and simulate a message through the API
        created = client.post(
            "/api/v1/bots",
            json={"id": "api-bot", "type": "mock", "name": "API Bot", "enable": True, "config": {}},
        ).json()["data"]
        assert created["started"] is True
        assert created["bot"]["status"]["state"] == "connected"

        simulated = client.post(
            "/api/v1/bots/api-bot/simulate", json={"text": "hello api", "user_id": "u9"}
        ).json()["data"]
        assert simulated["trace_id"]

        # Wait for event loop to process via stats/sessions polling
        import time

        sessions = []
        for _ in range(50):
            sessions = client.get("/api/v1/sessions").json()["data"]
            messages = []
            if sessions:
                detail = client.get(f"/api/v1/sessions/{sessions[0]['id']}/messages").json()["data"]
                messages = detail["messages"]
                if len(messages) >= 2:
                    break
            time.sleep(0.05)
        assert sessions
        assert any(m["role"] == "assistant" for m in messages)
        assert "[mock] 收到：hello api" in messages[-1]["content"]

        traces = client.get("/api/v1/traces").json()["data"]
        assert traces
        detail = client.get(f"/api/v1/traces/{simulated['trace_id']}").json()["data"]
        assert any(e["event"] == "agent_end" for e in detail)

        stats = client.get("/api/v1/stats/overview").json()["data"]
        assert stats["bots_total"] == 1
        assert stats["bots_online"] == 1
        trends = client.get("/api/v1/stats/trends?hours=24&buckets=6").json()["data"]
        assert len(trends["buckets"]) == 6
        assert sum(b["requests"] for b in trends["buckets"]) >= 1

        # Delete bot
        deleted = client.delete("/api/v1/bots/api-bot")
        assert deleted.status_code == 200


def test_config_secrets_not_echoed(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        _login(client)
        response = client.post(
            "/api/v1/bots",
            json={
                "id": "wecom1",
                "type": "wecom_ai_bot",
                "name": "WeCom",
                "enable": False,
                "config": {
                    "connection_mode": "webhook",
                    "token": "tok",
                    "encoding_aes_key": base64.b64encode(b"a" * 32).decode().rstrip("="),
                },
            },
        )
        assert response.status_code == 200
        bot = response.json()["data"]["bot"]
        assert bot["config"]["token"] == "********"
        assert bot["config"]["encoding_aes_key"] == "********"
        # Stored config still has real value
        stored = client.get("/api/v1/config/server").json()["data"]["values"]
        assert "password_hash" not in stored
        assert "secret_key" not in stored


def test_wecom_webhook_route_verify_and_message(tmp_path: Path) -> None:
    key = base64.b64encode(b"b" * 32).decode().rstrip("=")
    with _make_client(tmp_path) as client:
        _login(client)
        created = client.post(
            "/api/v1/bots",
            json={
                "id": "wecom-webhook",
                "type": "wecom_ai_bot",
                "name": "WeCom Webhook",
                "enable": True,
                "config": {
                    "connection_mode": "webhook",
                    "token": "tok",
                    "encoding_aes_key": key,
                    "wecom_ai_bot_name": "阿洛娜",
                    "initial_respond_text": "收到！",
                    "webhook_uuid": "hook-1",
                },
            },
        ).json()["data"]
        assert created["started"] is True
        crypto = WecomCrypto("tok", key)
        echostr = crypto.encrypt("hello-echo")
        sig = crypto.signature("111", "nonce", echostr)
        verify = client.get(
            "/webhooks/wecom/hook-1",
            params={"msg_signature": sig, "timestamp": "111", "nonce": "nonce", "echostr": echostr},
        )
        assert verify.status_code == 200
        assert verify.text == "hello-echo"

        plain = json.dumps(
            {
                "msgtype": "text",
                "msgid": "m1",
                "chattype": "single",
                "from": {"userid": "u1"},
                "text": {"content": "hi"},
            },
            ensure_ascii=False,
        )
        body = crypto.encrypt_http_message(plain, "n1", "222")
        payload = json.loads(body)
        resp = client.post(
            "/webhooks/wecom/hook-1",
            params={
                "msg_signature": payload["msgsignature"],
                "timestamp": "222",
                "nonce": "n1",
            },
            content=body.encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        assert resp.status_code == 200
        # Encrypted initial response contains stream content "收到！"
        resp_payload = resp.json()
        decrypted = crypto.decrypt_http_message(
            resp.text.encode("utf-8"),
            resp_payload["msgsignature"],
            resp_payload["timestamp"],
            resp_payload["nonce"],
        )
        assert decrypted["msgtype"] == "stream"
        assert decrypted["stream"]["content"] == "收到！"
        assert decrypted["stream"]["finish"] is False


def test_truncated_tool_result_expanded_for_display(tmp_path: Path) -> None:
    from alice_agent.dashboard.server import expand_truncated_tool_messages

    full_path = tmp_path / "data" / "temp" / "tool_results" / "mcp_demo.txt"
    full_path.parent.mkdir(parents=True, exist_ok=True)
    full_json = '{"ok": true, "items": [1, 2, 3]}'
    full_path.write_text(full_json, encoding="utf-8")
    messages = [
        {
            "role": "tool",
            "content": f'{{"ok": true\n...[truncated 999 chars; full output saved to {full_path}]...\n...tail',
            "meta": {},
        },
        {"role": "assistant", "content": "ok", "meta": {}},
    ]
    expanded = expand_truncated_tool_messages(messages, tmp_path / "data")
    assert expanded[0]["content"] == full_json
    assert expanded[0]["meta"]["expanded_from_truncated"] is True
    assert expanded[0]["meta"]["full_output_path"] == str(full_path.resolve())
    assert expanded[1]["content"] == "ok"
    # Paths outside the tool_results directory are never read.
    outside = tmp_path / "secret.txt"
    outside.write_text("secret", encoding="utf-8")
    bad = [
        {
            "role": "tool",
            "content": f"...[truncated 1 chars; full output saved to {outside}]...",
            "meta": {},
        }
    ]
    denied = expand_truncated_tool_messages(bad, tmp_path / "data")[0]
    assert not denied["meta"].get("expanded_from_truncated")
    assert "truncated" in denied["content"]


def test_incoming_media_endpoint(tmp_path: Path) -> None:
    media_dir = tmp_path / "data" / "incoming"
    media_dir.mkdir(parents=True, exist_ok=True)
    file_path = media_dir / "demo.jpg"
    file_path.write_bytes(b"\xff\xd8\xffdemo")
    with _make_client(tmp_path) as client:
        _login(client)
        response = client.get("/api/v1/media/incoming/demo.jpg")
        assert response.status_code == 200
        assert response.content == b"\xff\xd8\xffdemo"
        denied = client.get("/api/v1/media/incoming/not-found.jpg")
        assert denied.status_code == 404
