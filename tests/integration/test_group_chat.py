from __future__ import annotations

import copy
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from alice_agent.app import AliceApp
from alice_agent.core.config.manager import ConfigManager
from alice_agent.core.provider.base import ChatProvider, LLMChunk


def test_group_chat_override_resolution(tmp_path: Path) -> None:
    manager = ConfigManager(root=tmp_path)
    manager.ensure_initialized()
    manager.update_section(
        "group_chat",
        {
            "reply_mode": "mention",
            "reply_keywords": ["规则"],
            "wake_words": ["小助手"],
            "cooldown_seconds": 5,
        },
    )
    manager.upsert_group_chat_override(
        {
            "id": "g1-all",
            "name": "群 1",
            "priority": 10,
            "group_id": "g1",
            "reply_mode": "all",
            "system_prompt": "GROUP-1-PROMPT",
            "model_id": "mock/echo",
            "cooldown_seconds": 0,
            "proactivity_percent": 80,
            "smart_reply_prompt": "ONLY-REPORT",
        }
    )
    g1_cfg = manager.get_group_chat_config(umo="mock:bot:group:g1", group_id="g1", bot_id="bot")
    assert g1_cfg["reply_mode"] == "all"
    assert g1_cfg["system_prompt"] == "GROUP-1-PROMPT"
    assert g1_cfg["model_id"] == "mock/echo"
    assert g1_cfg["cooldown_seconds"] == 0
    assert g1_cfg["proactivity_percent"] == 80
    assert g1_cfg["smart_reply_prompt"] == "ONLY-REPORT"
    assert g1_cfg["matched_group_override"] == "g1-all"

    other_cfg = manager.get_group_chat_config(umo="mock:bot:group:g2", group_id="g2", bot_id="bot")
    assert other_cfg["reply_mode"] == "mention"
    assert other_cfg.get("system_prompt") is None
    assert "matched_group_override" not in other_cfg


class _CaptureProvider(ChatProvider):
    def __init__(self) -> None:
        self.calls: list[tuple[list[dict[str, Any]], str | None]] = []

    async def chat_stream(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
    ) -> AsyncIterator[LLMChunk]:
        self.calls.append((copy.deepcopy(messages), None))
        yield LLMChunk(type="text", text="group-ok")
        yield LLMChunk(type="done", finish_reason="stop")


@pytest.mark.asyncio
async def test_group_chat_reply_policy_and_level_override(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    await app.initialize()
    original = app.provider_manager.chat_stream
    provider = _CaptureProvider()
    seen_models: list[str | None] = []

    async def fake_chat_stream(messages, *, model_id=None, tools=None, **kwargs):
        seen_models.append(model_id)
        async for chunk in provider.chat_stream(messages, tools=tools):
            yield chunk

    app.provider_manager.chat_stream = fake_chat_stream  # type: ignore[method-assign]
    try:
        app.config_manager.add_bot(
            {
                "id": "group-bot",
                "type": "mock",
                "name": "群助手",
                "enable": True,
                "config": {},
            }
        )
        await app.platform_manager.start_bot("group-bot")
        adapter = app.platform_manager.get_adapter("group-bot")
        assert adapter is not None
        app.config_manager.update_section(
            "group_chat",
            {"reply_mode": "mention", "wake_words": ["小助手"], "cooldown_seconds": 0},
        )

        skipped_event = await adapter.simulate_message("普通群聊消息", user_id="u1", group_id="g1")
        await app.bus.wait_idle(timeout=5)
        assert not adapter.sent_messages
        skipped_trace = await app.store.get_trace(skipped_event.trace_id)
        skipped = next(item for item in skipped_trace if item["event"] == "group_reply_skipped")
        assert skipped["data"]["reason"] == "not_mentioned"
        assert not provider.calls

        # Mention wake word: replies and injects skipped group context.
        await adapter.simulate_message("小助手 帮我看下", user_id="u2", group_id="g1")
        await app.bus.wait_idle(timeout=5)
        assert adapter.sent_messages[-1]["text"] == "group-ok"
        assert provider.calls
        system_prompt = provider.calls[-1][0][0]["content"]
        assert "普通群聊消息" in system_prompt

        # Group-level override forces reply_mode=all and injects group prompt/model.
        app.config_manager.upsert_group_chat_override(
            {
                "id": "g2-all",
                "name": "重点群",
                "priority": 10,
                "group_id": "g2",
                "reply_mode": "all",
                "system_prompt": "GROUP-2-PROMPT",
                "model_id": "mock/echo",
            }
        )
        override_event = await adapter.simulate_message("无需 @", user_id="u3", group_id="g2")
        await app.bus.wait_idle(timeout=5)
        assert adapter.sent_messages[-1]["text"] == "group-ok"
        override_prompt = provider.calls[-1][0][0]["content"]
        assert "GROUP-2-PROMPT" in override_prompt
        assert seen_models[-1] == "mock/echo"
        trace = await app.store.get_trace(override_event.trace_id)
        allowed = next(item for item in trace if item["event"] == "group_reply_allowed")
        assert allowed["data"]["matched_group_override"] == "g2-all"
        start = next(item for item in trace if item["event"] == "agent_start")
        assert start["data"]["group_override_id"] == "g2-all"

        # Keyword mode only replies when keyword matches.
        app.config_manager.update_section(
            "group_chat", {"reply_mode": "keyword", "reply_keywords": ["告警"]}
        )
        await adapter.simulate_message("今天天气不错", user_id="u4", group_id="g3")
        await app.bus.wait_idle(timeout=5)
        sent_before = len(adapter.sent_messages)
        await adapter.simulate_message("有告警需要处理", user_id="u4", group_id="g3")
        await app.bus.wait_idle(timeout=5)
        assert len(adapter.sent_messages) == sent_before + 1
    finally:
        app.provider_manager.chat_stream = original  # type: ignore[method-assign]
        await app.stop()


@pytest.mark.asyncio
async def test_group_chat_smart_reply_strategy_and_proactivity(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    await app.initialize()
    original = app.provider_manager.chat_stream
    classifier_prompts: list[str] = []
    should_reply = {"value": True}

    async def fake_chat_stream(messages, *, model_id=None, tools=None, **kwargs):
        system_text = str(messages[0].get("content") or "")
        if "群聊消息筛选器" in system_text:
            classifier_prompts.append(system_text)
            import json as _json

            text = _json.dumps(
                {
                    "should_reply": should_reply["value"],
                    "reason": "需要帮助" if should_reply["value"] else "闲聊",
                },
                ensure_ascii=False,
            )
            yield LLMChunk(type="text", text=text)
            yield LLMChunk(type="done", finish_reason="stop")
            return
        yield LLMChunk(type="text", text="smart-agent-reply")
        yield LLMChunk(type="done", finish_reason="stop")

    app.provider_manager.chat_stream = fake_chat_stream  # type: ignore[method-assign]
    try:
        app.config_manager.add_bot(
            {
                "id": "smart-group-bot",
                "type": "mock",
                "name": "群助手",
                "enable": True,
                "config": {},
            }
        )
        await app.platform_manager.start_bot("smart-group-bot")
        adapter = app.platform_manager.get_adapter("smart-group-bot")
        assert adapter is not None
        app.config_manager.update_section(
            "group_chat",
            {
                "reply_mode": "smart",
                "proactivity_percent": 100,
                "smart_reply_prompt": "只在需要帮助时回复-MARKER",
            },
        )

        allowed_event = await adapter.simulate_message(
            "请问这个怎么处理", user_id="u1", group_id="g1"
        )
        await app.bus.wait_idle(timeout=5)
        assert adapter.sent_messages[-1]["text"] == "smart-agent-reply"
        assert classifier_prompts
        assert "只在需要帮助时回复-MARKER" in classifier_prompts[-1]
        assert "100%" in classifier_prompts[-1]
        trace = await app.store.get_trace(allowed_event.trace_id)
        allowed = next(item for item in trace if item["event"] == "group_reply_allowed")
        assert allowed["data"]["reply_mode"] == "smart"
        assert allowed["data"]["reason"] == "smart_model_reply"
        assert allowed["data"]["proactivity_percent"] == 100

        # Model says skip.
        should_reply["value"] = False
        skipped_event = await adapter.simulate_message("今天天气不错", user_id="u1", group_id="g1")
        await app.bus.wait_idle(timeout=5)
        sent_before = len(adapter.sent_messages)
        trace = await app.store.get_trace(skipped_event.trace_id)
        skipped = next(item for item in trace if item["event"] == "group_reply_skipped")
        assert skipped["data"]["reason"] == "smart_model_skip"
        assert len(adapter.sent_messages) == sent_before

        # Proactivity 0 skips without calling the classifier unless explicitly woken.
        app.config_manager.update_section("group_chat", {"proactivity_percent": 0})
        calls_before = len(classifier_prompts)
        zero_event = await adapter.simulate_message("随便聊聊", user_id="u1", group_id="g1")
        await app.bus.wait_idle(timeout=5)
        assert len(classifier_prompts) == calls_before
        trace = await app.store.get_trace(zero_event.trace_id)
        zero_skipped = next(item for item in trace if item["event"] == "group_reply_skipped")
        assert zero_skipped["data"]["reason"] == "smart_proactivity_zero"

        woken_event = await adapter.simulate_message(
            "@群助手 帮我看看", user_id="u1", group_id="g1"
        )
        await app.bus.wait_idle(timeout=5)
        assert adapter.sent_messages[-1]["text"] == "smart-agent-reply"
        trace = await app.store.get_trace(woken_event.trace_id)
        woken = next(item for item in trace if item["event"] == "group_reply_allowed")
        assert woken["data"]["reason"] == "smart_woken"
    finally:
        app.provider_manager.chat_stream = original  # type: ignore[method-assign]
        await app.stop()


def test_group_chat_policy_layers_global_agent_group(tmp_path: Path) -> None:
    manager = ConfigManager(root=tmp_path)
    manager.ensure_initialized()
    for bot_id in ("bot-a", "bot-b"):
        manager.add_bot(
            {"id": bot_id, "type": "mock", "name": bot_id, "enable": False, "config": {}}
        )
    manager.update_section(
        "group_chat",
        {
            "reply_mode": "all",
            "proactivity_percent": 50,
            "smart_reply_prompt": "",
        },
    )
    manager.set_group_chat_agent_override(
        "bot-a",
        {
            "enabled": True,
            "max_messages": 100,
            "inject_max_chars": 6000,
            "reply_mode": "smart",
            "reply_keywords": [],
            "wake_words": [],
            "cooldown_seconds": 0,
            "proactivity_percent": 80,
            "smart_reply_prompt": "BOT-A-SMART",
        },
    )
    manager.upsert_group_chat_override(
        {
            "id": "g1-keyword",
            "group_id": "g1",
            "reply_mode": "keyword",
            "reply_keywords": ["告警"],
        }
    )
    bot_a_other_group = manager.get_group_chat_config(
        umo="mock:bot-a:group:g2", group_id="g2", bot_id="bot-a"
    )
    assert bot_a_other_group["reply_mode"] == "smart"
    assert bot_a_other_group["proactivity_percent"] == 80
    assert bot_a_other_group["smart_reply_prompt"] == "BOT-A-SMART"

    bot_b_other_group = manager.get_group_chat_config(
        umo="mock:bot-b:group:g2", group_id="g2", bot_id="bot-b"
    )
    assert bot_b_other_group["reply_mode"] == "all"
    assert bot_b_other_group["proactivity_percent"] == 50
    assert bot_b_other_group.get("smart_reply_prompt") == ""

    # Group-level override sits above both global and Agent-level policy.
    bot_a_g1 = manager.get_group_chat_config(
        umo="mock:bot-a:group:g1", group_id="g1", bot_id="bot-a"
    )
    assert bot_a_g1["reply_mode"] == "keyword"
    assert bot_a_g1["reply_keywords"] == ["告警"]
    assert bot_a_g1["proactivity_percent"] == 80

    manager.clear_group_chat_agent_override("bot-a")
    assert manager.has_group_chat_agent_override("bot-a") is False
    assert (
        manager.get_group_chat_config(umo="mock:bot-a:group:g2", group_id="g2", bot_id="bot-a")[
            "reply_mode"
        ]
        == "all"
    )


def test_bot_group_chat_policy_dashboard_api(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from alice_agent.app import AliceApp
    from alice_agent.dashboard.server import create_app

    app = AliceApp(root=tmp_path)
    with TestClient(create_app(app)) as client:
        client.post("/api/v1/auth/setup", json={"password": "secret123"})
        client.post(
            "/api/v1/bots",
            json={
                "id": "group-policy-bot",
                "type": "mock",
                "name": "Group Policy Bot",
                "enable": False,
                "config": {},
            },
        )
        listed = client.get("/api/v1/bot-group-chat-policies").json()["data"]["bots"]
        assert listed and listed[0]["id"] == "group-policy-bot"
        assert listed[0]["has_override"] is False

        global_values = client.get("/api/v1/config/group_chat").json()["data"]["values"]
        payload = {
            "enabled": True,
            "max_messages": 50,
            "inject_max_chars": 6000,
            "reply_mode": "smart",
            "reply_keywords": [],
            "wake_words": ["助手"],
            "cooldown_seconds": 0,
            "proactivity_percent": 70,
            "smart_reply_prompt": "ONLY-BUSINESS",
        }
        saved = client.put("/api/v1/bot-group-chat-policies/group-policy-bot", json=payload)
        assert saved.status_code == 200, saved.text
        assert saved.json()["data"]["has_override"] is True
        assert saved.json()["data"]["values"]["reply_mode"] == "smart"
        assert saved.json()["data"]["values"]["proactivity_percent"] == 70
        assert saved.json()["data"]["values"]["smart_reply_prompt"] == "ONLY-BUSINESS"

        # Global config stays untouched.
        assert (
            client.get("/api/v1/config/group_chat").json()["data"]["values"]["reply_mode"]
            == global_values["reply_mode"]
        )
        detail = client.get("/api/v1/bot-group-chat-policies/group-policy-bot").json()["data"]
        assert detail["has_override"] is True
        reset = client.delete("/api/v1/bot-group-chat-policies/group-policy-bot")
        assert reset.status_code == 200
        assert reset.json()["data"]["has_override"] is False
        assert reset.json()["data"]["values"]["reply_mode"] == global_values["reply_mode"]
