from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from alice_agent.app import AliceApp
from alice_agent.core.provider.base import ChatProvider, LLMChunk


class CaptureProvider(ChatProvider):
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


async def _install_capture(app: AliceApp) -> CaptureProvider:
    provider = CaptureProvider()

    async def fake_chat_stream(messages, *, model_id=None, tools=None, **_kwargs):
        async for chunk in provider.chat_stream(messages, tools=tools):
            yield chunk

    app.provider_manager.chat_stream = fake_chat_stream  # type: ignore[method-assign]
    return provider


@pytest.mark.asyncio
async def test_content_safety_blocks_and_alerts(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    await app.initialize()
    try:
        app.config_manager.add_bot(
            {"id": "safety-bot", "type": "mock", "name": "Safety", "enable": True, "config": {}}
        )
        await app.platform_manager.start_bot("safety-bot")
        adapter = app.platform_manager.get_adapter("safety-bot")
        assert adapter is not None
        provider = await _install_capture(app)
        app.config_manager.update_section(
            "content_safety",
            {
                "enabled": True,
                "action": "block",
                "reply_text": "BLOCKED-BY-SAFETY",
                "blocked_keywords": ["违禁词"],
                "blocked_regex": [r"bad-\d+"],
                "exempt_user_ids": ["vip"],
            },
        )

        blocked_event = await adapter.simulate_message("这里包含违禁词", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        assert adapter.sent_messages[-1]["text"] == "BLOCKED-BY-SAFETY"
        assert not provider.calls
        trace = await app.store.get_trace(blocked_event.trace_id)
        events = [item["event"] for item in trace]
        assert "content_safety_blocked" in events
        assert "agent_start" not in events
        audits = await app.store.list_audit_logs(limit=20, action="content_safety_blocked")
        assert any(row["target"] == "u1" for row in audits)

        regex_event = await adapter.simulate_message("try bad-123 here", user_id="u2")
        await app.bus.wait_idle(timeout=5)
        assert adapter.sent_messages[-1]["text"] == "BLOCKED-BY-SAFETY"
        assert not provider.calls
        trace = await app.store.get_trace(regex_event.trace_id)
        assert "content_safety_blocked" in [item["event"] for item in trace]

        # Exempt users bypass moderation entirely.
        await adapter.simulate_message("这里包含违禁词", user_id="vip")
        await app.bus.wait_idle(timeout=5)
        assert provider.calls
        assert adapter.sent_messages[-1]["text"] == "ok"

        # Alert mode records the event but lets the message through.
        app.config_manager.update_section("content_safety", {"action": "alert"})
        alert_event = await adapter.simulate_message("这里包含违禁词", user_id="u3")
        await app.bus.wait_idle(timeout=5)
        assert len(provider.calls) == 2
        assert adapter.sent_messages[-1]["text"] == "ok"
        trace = await app.store.get_trace(alert_event.trace_id)
        events = [item["event"] for item in trace]
        assert "content_safety_flagged" in events
        assert "agent_start" in events
    finally:
        await app.stop()


@pytest.mark.asyncio
async def test_profile_routing_switches_agent_prompt_and_traces_route(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    await app.initialize()
    try:
        app.config_manager.add_bot(
            {"id": "profile-bot", "type": "mock", "name": "Profile", "enable": True, "config": {}}
        )
        await app.platform_manager.start_bot("profile-bot")
        adapter = app.platform_manager.get_adapter("profile-bot")
        assert adapter is not None
        provider = await _install_capture(app)
        app.config_manager.update_section(
            "profiles",
            {
                "enabled": True,
                "profiles": [
                    {
                        "id": "vip-profile",
                        "name": "VIP Profile",
                        "enabled": True,
                        "agent_name": "VIP Agent",
                        "system_prompt": "PROFILE-VIP-PROMPT",
                    }
                ],
                "rules": [
                    {
                        "id": "vip-rule",
                        "profile_id": "vip-profile",
                        "enabled": True,
                        "priority": 10,
                        "bot_id": "profile-bot",
                        "sender_id": "vip-user",
                    }
                ],
            },
        )

        vip_event = await adapter.simulate_message("hello vip", user_id="vip-user")
        await app.bus.wait_idle(timeout=5)
        normal_event = await adapter.simulate_message("hello normal", user_id="normal-user")
        await app.bus.wait_idle(timeout=5)

        assert len(provider.calls) == 2
        by_message: dict[str, str] = {}
        for messages in provider.calls:
            user_text = next(
                str(item.get("content") or "") for item in messages if item.get("role") == "user"
            )
            system_text = next(item["content"] for item in messages if item.get("role") == "system")
            if "hello vip" in user_text:
                by_message["vip"] = system_text
            elif "hello normal" in user_text:
                by_message["normal"] = system_text
        assert "PROFILE-VIP-PROMPT" in by_message["vip"]
        assert "PROFILE-VIP-PROMPT" not in by_message["normal"]

        vip_trace = await app.store.get_trace(vip_event.trace_id)
        routed = next(item for item in vip_trace if item["event"] == "profile_routed")
        assert routed["data"]["matched"] is True
        assert routed["data"]["profile_id"] == "vip-profile"
        assert routed["data"]["rule_id"] == "vip-rule"
        start = next(item for item in vip_trace if item["event"] == "agent_start")
        assert start["data"]["profile_id"] == "vip-profile"
        assert start["data"]["agent_name"] == ""

        normal_trace = await app.store.get_trace(normal_event.trace_id)
        normal_routed = next(item for item in normal_trace if item["event"] == "profile_routed")
        assert normal_routed["data"]["matched"] is False
    finally:
        await app.stop()


@pytest.mark.asyncio
async def test_content_safety_policy_can_be_overridden_per_bot(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    await app.initialize()
    try:
        for bot_id in ("safe-a", "safe-b"):
            app.config_manager.add_bot(
                {"id": bot_id, "type": "mock", "name": bot_id, "enable": True, "config": {}}
            )
            await app.platform_manager.start_bot(bot_id)
        app.config_manager.update_section("content_safety", {"enabled": False})
        app.config_manager.set_agent_section_override(
            "content_safety",
            "safe-a",
            {
                "enabled": True,
                "action": "block",
                "reply_text": "BOT-A-BLOCKED",
                "blocked_keywords": ["危险词"],
                "blocked_regex": [],
                "max_input_chars": 0,
                "exempt_user_ids": [],
                "exempt_group_ids": [],
                "llm_enabled": False,
                "llm_model_id": "",
                "llm_fail_open": True,
            },
        )
        provider = await _install_capture(app)
        adapter_a = app.platform_manager.get_adapter("safe-a")
        adapter_b = app.platform_manager.get_adapter("safe-b")
        assert adapter_a is not None and adapter_b is not None

        event_a = await adapter_a.simulate_message("这里有危险词", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        assert adapter_a.sent_messages[-1]["text"] == "BOT-A-BLOCKED"
        assert not provider.calls
        trace_a = await app.store.get_trace(event_a.trace_id)
        assert "content_safety_blocked" in [item["event"] for item in trace_a]

        # Bot B inherits global disabled policy and is not blocked.
        await adapter_b.simulate_message("这里有危险词", user_id="u1")
        await app.bus.wait_idle(timeout=5)
        assert adapter_b.sent_messages[-1]["text"] == "ok"
        assert provider.calls
    finally:
        await app.stop()


def test_generic_agent_section_policy_api(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from alice_agent.dashboard.server import create_app

    app = AliceApp(root=tmp_path)
    with TestClient(create_app(app)) as client:
        client.post("/api/v1/auth/setup", json={"password": "secret123"})
        client.post(
            "/api/v1/bots",
            json={
                "id": "policy-api-bot",
                "type": "mock",
                "name": "Policy API Bot",
                "enable": False,
                "config": {},
            },
        )
        listed = client.get("/api/v1/bot-section-policies/rate_limit").json()["data"]["bots"]
        assert listed and listed[0]["has_override"] is False
        values = client.get("/api/v1/config/rate_limit").json()["data"]["values"]
        payload = {**values, "max_events": 7, "window_seconds": 15.0}
        saved = client.put("/api/v1/bot-section-policies/rate_limit/policy-api-bot", json=payload)
        assert saved.status_code == 200, saved.text
        assert saved.json()["data"]["has_override"] is True
        assert saved.json()["data"]["values"]["max_events"] == 7
        assert client.get("/api/v1/config/rate_limit").json()["data"]["values"]["max_events"] != 7
        reset = client.delete("/api/v1/bot-section-policies/rate_limit/policy-api-bot")
        assert reset.status_code == 200
        assert reset.json()["data"]["has_override"] is False
        assert client.get("/api/v1/bot-section-policies/not_a_section").status_code == 404
