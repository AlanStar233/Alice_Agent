from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from alice_agent.app import AliceApp
from alice_agent.dashboard.server import create_app


def _login(client: TestClient) -> None:
    response = client.post("/api/v1/auth/setup", json={"password": "secret123"})
    assert response.status_code == 200


def test_onboarding_guides_to_minimum_usable_state(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    with TestClient(create_app(app)) as client:
        _login(client)
        app.config_manager.update_section(
            "providers",
            {"sources": [], "models": [], "default_model": ""},
        )
        status = client.get("/api/v1/onboarding/status").json()["data"]
        assert status["admin_ready"] is True
        assert status["model_ready"] is False
        assert status["minimum_ready"] is False
        checks = {item["id"]: item for item in status["checks"]}
        assert checks["admin"]["ready"] is True
        assert checks["model"]["ready"] is False
        assert checks["bot"]["optional"] is True

        async def fake_list_models(source_config):
            assert source_config["api_base"] == "https://example.com/v1"
            assert source_config["api_key"] == "sk-onboarding-secret"
            assert source_config["headers"].get("X-Title") == "Alice Onboarding"
            return [
                {"id": "demo-chat", "type": "chat", "api_base": ""},
                {"id": "demo-embedding", "type": "embedding", "api_base": ""},
            ]

        app.provider_manager.list_models_for_config = fake_list_models  # type: ignore[method-assign]
        fetched = client.post(
            "/api/v1/onboarding/provider-models",
            json={
                "source_id": "onboarding-demo",
                "api_base": "https://example.com/v1",
                "api_key": "sk-onboarding-secret",
                "headers": {"X-Title": "Alice Onboarding"},
            },
        )
        assert fetched.status_code == 200, fetched.text
        fetched_data = fetched.json()["data"]
        assert fetched_data["count"] == 2
        assert {m["id"] for m in fetched_data["models"]} == {
            "demo-chat",
            "demo-embedding",
        }

        chinese_source = client.post(
            "/api/v1/onboarding/provider-models",
            json={
                "source_id": "公司模型网关",
                "api_base": "https://example.com/v1",
                "api_key": "sk-onboarding-secret",
                "headers": {"X-Title": "Alice Onboarding"},
            },
        )
        assert chinese_source.status_code == 200, chinese_source.text
        assert chinese_source.json()["data"]["provider_source_id"] == "公司模型网关"

        configured = client.post(
            "/api/v1/onboarding/model",
            json={
                "source_id": "onboarding-demo",
                "api_base": "https://example.com/v1",
                "api_key": "sk-onboarding-secret",
                "headers": {"X-Title": "Alice Onboarding", "HTTP-Referer": "https://alice.local"},
                "model": "demo-chat",
                "context_tokens": 64000,
            },
        )
        assert configured.status_code == 200, configured.text
        data = configured.json()["data"]
        assert data["model_id"] == "onboarding-demo/demo-chat"
        assert data["model_ready"] is True
        assert data["minimum_ready"] is True
        assert data["providers"]["default_model"] == "onboarding-demo/demo-chat"

        providers = app.config_manager.get_plain("providers")
        source = next(s for s in providers["sources"] if s["id"] == "onboarding-demo")
        model = next(m for m in providers["models"] if m["id"] == "onboarding-demo/demo-chat")
        assert source["api_base"] == "https://example.com/v1"
        assert source["api_key"] == "sk-onboarding-secret"
        assert source["headers"] == {
            "X-Title": "Alice Onboarding",
            "HTTP-Referer": "https://alice.local",
        }
        assert model["max_context_tokens"] == 64000
        assert providers["default_model"] == "onboarding-demo/demo-chat"

        chinese_configured = client.post(
            "/api/v1/onboarding/model",
            json={
                "source_id": "公司模型网关",
                "api_base": "https://gateway.example.com/v1",
                "api_key": "sk-gateway",
                "model": "chat-model",
            },
        )
        assert chinese_configured.status_code == 200, chinese_configured.text
        assert (
            chinese_configured.json()["data"]["providers"]["default_model"]
            == "公司模型网关/chat-model"
        )
        # Restore original default for subsequent assertions.
        client.post(
            "/api/v1/onboarding/default-model",
            json={"model_id": "onboarding-demo/demo-chat"},
        )
        app.provider_manager.list_models_for_config = fake_list_models  # type: ignore[method-assign]

        selected = client.post(
            "/api/v1/onboarding/default-model",
            json={"model_id": "onboarding-demo/demo-chat"},
        )
        assert selected.status_code == 200
        assert selected.json()["data"]["model_ready"] is True

        bot = client.post(
            "/api/v1/onboarding/bot",
            json={
                "id": "onboarding-bot",
                "name": "初始化机器人",
                "bot_id": "wecom-bot-id",
                "secret": "wecom-secret",
                "enable": False,
            },
        )
        assert bot.status_code == 200, bot.text
        bot_data = bot.json()["data"]
        assert bot_data["started"] is False
        assert bot_data["bots"]["total"] == 1
        saved_bot = app.config_manager.get_bot("onboarding-bot", masked=False)
        assert saved_bot is not None
        assert saved_bot["config"]["bot_id"] == "wecom-bot-id"
        assert saved_bot["config"]["secret"] == "wecom-secret"

        chinese_bot = client.post(
            "/api/v1/onboarding/bot",
            json={
                "id": "普拉娜测试机器人",
                "name": "中文实例",
                "bot_id": "wecom-bot-id-2",
                "secret": "wecom-secret-2",
                "enable": False,
            },
        )
        assert chinese_bot.status_code == 200, chinese_bot.text
        assert app.config_manager.get_bot("普拉娜测试机器人", masked=False) is not None

        invalid_bot = client.post(
            "/api/v1/onboarding/bot",
            json={
                "id": "bad:bot",
                "name": "非法",
                "bot_id": "x",
                "secret": "y",
                "enable": False,
            },
        )
        assert invalid_bot.status_code == 422

        repeated = client.post(
            "/api/v1/onboarding/bot",
            json={
                "id": "onboarding-bot",
                "name": "重复",
                "bot_id": "x",
                "secret": "y",
                "enable": False,
            },
        )
        assert repeated.status_code == 422

        # Invalid model selection is rejected.
        bad = client.post("/api/v1/onboarding/default-model", json={"model_id": "missing/model"})
        assert bad.status_code == 422
