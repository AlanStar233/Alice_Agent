from __future__ import annotations

import os
from pathlib import Path

import pytest

from alice_agent.core.config.manager import (
    MASK,
    ConfigManager,
    ConfigValidationError,
    deep_merge,
    get_path,
    set_path,
)


def test_defaults_and_init(tmp_path: Path) -> None:
    manager = ConfigManager(root=tmp_path)
    manager.ensure_initialized()
    assert manager.config_path.exists()
    assert manager.get("server.port") == 6185
    assert manager.get("providers.default_model") == "mock/echo"
    assert manager.get("server.secret_key")
    assert manager.get("server.password_hash") == ""


def test_env_expansion_and_mask(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALICE_TEST_KEY", "sk-secret-value")
    config = tmp_path / "config.yaml"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(
        "providers:\n  sources:\n    - id: p1\n      type: openai_compatible\n      api_key: ${ALICE_TEST_KEY}\n",
        encoding="utf-8",
    )
    manager = ConfigManager(root=tmp_path, config_path=config)
    manager.load()
    assert manager.get_plain("providers")["sources"][0]["api_key"] == "sk-secret-value"
    masked = manager.get_masked("providers")
    assert masked["sources"][0]["api_key"] == MASK
    # Saving a masked patch back preserves the real secret.
    manager.update_section("providers", {"sources": masked["sources"]})
    assert manager.get_plain("providers")["sources"][0]["api_key"] == "sk-secret-value"


def test_validation_and_update(tmp_path: Path) -> None:
    manager = ConfigManager(root=tmp_path)
    manager.ensure_initialized()
    with pytest.raises(ConfigValidationError) as exc_info:
        manager.update_section("streaming", {"merge_interval_ms": 1})
    assert exc_info.value.errors[0]["field"] == "merge_interval_ms"
    updated = manager.update_section("agent", {"reasoning_visible": True, "max_steps": 12})
    assert updated["reasoning_visible"] is True
    assert updated["max_steps"] == 12
    assert manager.get("agent.compaction.enabled") is True


def test_bots_crud_and_secret_preservation(tmp_path: Path) -> None:
    manager = ConfigManager(root=tmp_path)
    manager.ensure_initialized()
    bot = manager.add_bot(
        {
            "id": "bot1",
            "type": "wecom_ai_bot",
            "name": "测试机器人",
            "config": {"connection_mode": "long_connection", "bot_id": "b1", "secret": "s1"},
        }
    )
    assert bot["id"] == "bot1"
    assert bot["config"]["secret"] == MASK
    assert bot["config"]["initial_respond_text"]
    with pytest.raises(ConfigValidationError):
        manager.add_bot({"id": "bot1", "type": "mock", "config": {}})
    with pytest.raises(ConfigValidationError):
        manager.add_bot({"id": "bot2", "type": "unknown_type", "config": {}})
    updated = manager.update_bot(
        "bot1",
        {"config": {**bot["config"], "wecom_ai_bot_name": "改名", "secret": MASK}},
    )
    assert updated["name"] == "测试机器人"  # update payload didn't set top-level name
    assert manager.get_bot("bot1", masked=False)["config"]["secret"] == "s1"
    manager.delete_bot("bot1")
    assert manager.list_bots() == []


def test_path_helpers() -> None:
    data = {"a": {"b": 1}}
    assert get_path(data, "a.b") == 1
    set_path(data, "a.c.d", 2)
    assert data["a"]["c"]["d"] == 2
    merged = deep_merge({"a": {"b": 1}}, {"a": {"c": 2}})
    assert merged == {"a": {"b": 1, "c": 2}}
    assert os.path.exists


def test_schema_export(tmp_path: Path) -> None:
    manager = ConfigManager(root=tmp_path)
    manager.ensure_initialized()
    schema = manager.export_schema()
    assert "agent" in schema and "providers" in schema and "mcp" in schema
    agent_keys = {field["key"] for field in schema["agent"]["fields"]}
    assert "compaction.reserve_tokens" in agent_keys
    mcp_fields = schema["mcp"]["fields"][0]["item_fields"]
    assert {f["key"] for f in mcp_fields} >= {"transport", "command", "url"}


def test_bot_agent_config_overrides_are_isolated(tmp_path: Path) -> None:
    manager = ConfigManager(root=tmp_path)
    manager.ensure_initialized()
    for bot_id in ("bot-a", "bot-b"):
        manager.add_bot(
            {"id": bot_id, "type": "mock", "name": bot_id, "enable": False, "config": {}}
        )

    global_name = manager.get("agent.name")
    manager.set_bot_agent_override(
        "bot-a",
        {
            "name": "Agent A",
            "system_prompt": "PROMPT-A",
            "model_id": "mock/echo-a",
            "reasoning_visible": True,
        },
    )

    config_a = manager.get_agent_config("bot-a")
    assert config_a["name"] == "Agent A"
    assert config_a["system_prompt"] == "PROMPT-A"
    assert config_a["model_id"] == "mock/echo-a"
    assert config_a["reasoning_visible"] is True
    # Unspecified fields still inherit the global agent config.
    assert config_a["max_steps"] == manager.get("agent.max_steps")

    config_b = manager.get_agent_config("bot-b")
    assert config_b["name"] == global_name
    assert config_b["system_prompt"] == manager.get("agent.system_prompt")
    assert manager.get_agent_config()["name"] == global_name
    assert manager.has_bot_agent_override("bot-a") is True
    assert manager.has_bot_agent_override("bot-b") is False

    manager.update_section("agent", {"max_steps": 13})
    assert manager.get_agent_config("bot-a")["max_steps"] == 13
    assert manager.get_agent_config("bot-b")["max_steps"] == 13

    manager.clear_bot_agent_override("bot-a")
    assert manager.get_agent_config("bot-a")["name"] == global_name
    assert manager.has_bot_agent_override("bot-a") is False

    with pytest.raises(KeyError):
        manager.set_bot_agent_override("missing", {"name": "Nope"})


def test_config_profile_routing_and_agent_layering(tmp_path: Path) -> None:
    manager = ConfigManager(root=tmp_path)
    manager.ensure_initialized()
    manager.add_bot({"id": "bot-a", "type": "mock", "name": "Bot A", "enable": False, "config": {}})
    manager.update_section(
        "profiles",
        {
            "enabled": True,
            "default_profile_id": "fallback",
            "profiles": [
                {
                    "id": "vip",
                    "name": "VIP",
                    "enabled": True,
                    "agent_name": "VIP Agent",
                    "system_prompt": "VIP PROMPT",
                    "reasoning_visible": "show",
                    "max_steps": 4,
                    "tool_result_max_chars": 256,
                    "thinking_level": "high",
                    "history_image_limit": 2,
                    "compaction_enabled": "off",
                },
                {
                    "id": "group-profile",
                    "name": "Group",
                    "enabled": True,
                    "system_prompt": "GROUP PROMPT",
                },
                {
                    "id": "fallback",
                    "name": "Fallback",
                    "enabled": True,
                    "system_prompt": "FALLBACK PROMPT",
                },
                {
                    "id": "disabled",
                    "name": "Disabled",
                    "enabled": False,
                    "system_prompt": "DISABLED PROMPT",
                },
            ],
            "rules": [
                {
                    "id": "r-vip",
                    "profile_id": "vip",
                    "enabled": True,
                    "priority": 10,
                    "sender_id": "vip-user",
                },
                {
                    "id": "r-group",
                    "profile_id": "group-profile",
                    "enabled": True,
                    "priority": 1,
                    "bot_id": "bot-a",
                    "chat_type": "group",
                },
                {
                    "id": "r-disabled",
                    "profile_id": "disabled",
                    "enabled": True,
                    "priority": 100,
                    "sender_id": "vip-user",
                },
            ],
        },
    )

    vip = manager.resolve_config_profile(
        bot_id="bot-a", umo="mock:bot-a:friend:vip-user", sender_id="vip-user"
    )
    assert vip and vip["profile"]["id"] == "vip"
    assert vip["rule"]["id"] == "r-vip"

    group = manager.resolve_config_profile(
        bot_id="bot-a", umo="mock:bot-a:group:g1", sender_id="someone", message_type="group"
    )
    assert group and group["profile"]["id"] == "group-profile"

    # chat_type mismatch does not match the bot/group rule; falls back to default.
    fallback = manager.resolve_config_profile(
        bot_id="bot-a", umo="mock:bot-a:friend:u2", sender_id="u2", message_type="friend"
    )
    assert fallback and fallback["profile"]["id"] == "fallback"
    assert fallback["source"] == "default"

    # Profile overrides apply below instance-level bot overrides.
    config = manager.get_agent_config("bot-a", "vip")
    assert config["name"] == "VIP Agent"
    assert config["system_prompt"] == "VIP PROMPT"
    assert config["reasoning_visible"] is True
    assert config["max_steps"] == 4
    assert config["tool_result_max_chars"] == 256
    assert config["compaction"]["enabled"] is False

    manager.set_bot_agent_override(
        "bot-a", {"name": "Bot Instance Name", "system_prompt": "BOT PROMPT"}
    )
    config = manager.get_agent_config("bot-a", "vip")
    assert config["name"] == "Bot Instance Name"
    assert config["system_prompt"] == "BOT PROMPT"
    assert config["thinking_level"] == "high"

    # Disabling routing skips profile resolution.
    manager.update_section("profiles", {"enabled": False})
    assert (
        manager.resolve_config_profile(
            bot_id="bot-a", umo="mock:bot-a:friend:vip-user", sender_id="vip-user"
        )
        is None
    )


def test_agent_section_policy_overrides_are_isolated(tmp_path: Path) -> None:
    manager = ConfigManager(root=tmp_path)
    manager.ensure_initialized()
    for bot_id in ("policy-a", "policy-b"):
        manager.add_bot(
            {"id": bot_id, "type": "mock", "name": bot_id, "enable": False, "config": {}}
        )
    manager.update_section("content_safety", {"enabled": False})
    manager.set_agent_section_override(
        "content_safety",
        "policy-a",
        {
            "enabled": True,
            "action": "block",
            "blocked_keywords": ["bad-words"],
            "blocked_regex": [],
            "max_input_chars": 0,
            "exempt_user_ids": [],
            "exempt_group_ids": [],
            "llm_enabled": False,
            "llm_model_id": "",
            "llm_fail_open": True,
        },
    )
    config_a = manager.get_section_config("content_safety", "policy-a")
    assert config_a["enabled"] is True
    assert config_a["blocked_keywords"] == ["bad-words"]
    config_b = manager.get_section_config("content_safety", "policy-b")
    assert config_b["enabled"] is False
    assert manager.get_section_config("content_safety")["enabled"] is False
    assert manager.has_agent_section_override("content_safety", "policy-a") is True
    assert manager.has_agent_section_override("content_safety", "policy-b") is False

    manager.set_agent_section_override(
        "tools",
        "policy-a",
        {
            "allow": [],
            "deny": ["read_file"],
            "mcp_exposure": "deferred",
            "protected_paths": [],
            "require_approval": [],
        },
    )
    assert manager.get_section_config("tools", "policy-a")["deny"] == ["read_file"]
    assert not manager.get_section_config("tools", "policy-b").get("deny")

    manager.clear_agent_section_override("content_safety", "policy-a")
    assert manager.get_section_config("content_safety", "policy-a")["enabled"] is False
    with pytest.raises(KeyError):
        manager.set_agent_section_override("server", "policy-a", {"port": 6185})
