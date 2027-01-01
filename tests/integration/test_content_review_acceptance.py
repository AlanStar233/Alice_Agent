from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from alice_agent.app import AliceApp
from alice_agent.core.provider.base import LLMChunk


@pytest.mark.asyncio
async def test_content_review_scenario_acceptance(tmp_path: Path) -> None:
    # Business context + progressive-disclosure skill.
    (tmp_path / "AGENTS.md").write_text(
        "# 社区内容规范\n- 标题涉及敏感表述时必须提示修改。\n- 输出结论时要给出标题与封面研判。\n",
        encoding="utf-8",
    )
    skill_dir = tmp_path / "skills" / "draft-review"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\n"
        "name: draft-review\n"
        "description: 稿件内容研判流程\n"
        "---\n"
        "# 研判步骤\n"
        "1. 读取稿件元数据。\n"
        "2. 检查标题、封面与分区。\n"
        "3. 生成研判卡片。\n",
        encoding="utf-8",
    )
    (tmp_path / "archive.json").write_text(
        json.dumps(
            {
                "bvid": "BV1TEST",
                "title": "测试稿件标题",
                "cover": "https://i0.hdslb.com/test-cover.jpg",
                "arctype": "知识/科学科普",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    app = AliceApp(root=tmp_path)
    await app.initialize()
    original_chat_stream = app.provider_manager.chat_stream
    captured_messages: list[list[dict]] = []
    captured_tools: list[list[dict]] = []
    call_no = 0

    async def fake_chat_stream(messages, *, model_id=None, tools=None):
        nonlocal call_no
        call_no += 1
        captured_messages.append(copy.deepcopy(messages))
        captured_tools.append(copy.deepcopy(tools or []))
        if call_no == 1:
            yield LLMChunk(
                type="tool_call",
                tool_call={
                    "id": "call_skill",
                    "type": "function",
                    "function": {
                        "name": "read_skill",
                        "arguments": json.dumps({"name": "draft-review"}),
                    },
                },
            )
            yield LLMChunk(type="done", finish_reason="tool_calls")
        elif call_no == 2:
            yield LLMChunk(
                type="tool_call",
                tool_call={
                    "id": "call_archive",
                    "type": "function",
                    "function": {
                        "name": "read_file",
                        "arguments": json.dumps({"path": "archive.json"}),
                    },
                },
            )
            yield LLMChunk(type="done", finish_reason="tool_calls")
        elif call_no == 3:
            yield LLMChunk(
                type="tool_call",
                tool_call={
                    "id": "call_card",
                    "type": "function",
                    "function": {
                        "name": "attach_card",
                        "arguments": json.dumps(
                            {
                                "card_type": "news_notice",
                                "title": "稿件研判：需修改标题",
                                "desc": "风险提醒",
                                "sub_title": "标题涉及敏感表述，建议修改后发布。",
                                "image_url": "https://i0.hdslb.com/test-cover.jpg",
                                "url": "https://www.bilibili.com/video/BV1TEST",
                            },
                            ensure_ascii=False,
                        ),
                    },
                },
            )
            yield LLMChunk(type="done", finish_reason="tool_calls")
        else:
            yield LLMChunk(type="text", text="研判完成：")
            yield LLMChunk(type="text", text="标题需修改，详情见卡片。")
            yield LLMChunk(type="done", finish_reason="stop")

    app.provider_manager.chat_stream = fake_chat_stream  # type: ignore[method-assign]
    try:
        app.config_manager.add_bot(
            {
                "id": "accept-bot",
                "type": "mock",
                "name": "Accept Bot",
                "enable": True,
                "config": {},
            }
        )
        await app.platform_manager.start_bot("accept-bot")
        adapter = app.platform_manager.get_adapter("accept-bot")
        event = await adapter.simulate_message("BV1TEST 帮我研判这个稿件", user_id="alan")
        await app.bus.wait_idle(timeout=8)

        # 1. Prompt includes AGENTS.md and skill index, and exposes tool schemas.
        system_prompt = captured_messages[0][0]["content"]
        assert "社区内容规范" in system_prompt
        assert "标题涉及敏感表述时必须提示修改" in system_prompt
        assert "draft-review" in system_prompt
        tool_names = {t["function"]["name"] for t in captured_tools[0]}
        assert {"read_skill", "read_file", "attach_card"} <= tool_names

        # 2. Skill + archive data flow into later model calls as tool results.
        first_tool_messages = [m for m in captured_messages[1] if m.get("role") == "tool"]
        assert any("研判步骤" in str(m.get("content")) for m in first_tool_messages)
        second_tool_messages = [m for m in captured_messages[2] if m.get("role") == "tool"]
        assert any("BV1TEST" in str(m.get("content")) for m in second_tool_messages)

        # 3. Final reply streams text and attaches a template card.
        reply = adapter.sent_messages[-1]
        assert "研判完成" in reply["text"]
        assert len(reply["cards"]) == 1
        card = reply["cards"][0]["card"]
        assert card["card_type"] == "news_notice"
        assert card["main_title"]["title"].startswith("稿件研判")
        assert card["card_action"]["url"].endswith("BV1TEST")

        # 4. Session persists the final assistant card and tool calls.
        sessions = await app.store.list_sessions()
        messages = await app.store.list_messages(sessions[0]["id"])
        assistant_msgs = [m for m in messages if m["role"] == "assistant"]
        final_assistant = assistant_msgs[-1]
        assert "研判完成" in final_assistant["content"]
        assert final_assistant["meta"]["cards"][0]["card"]["card_type"] == "news_notice"
        tool_msgs = [m for m in messages if m["role"] == "tool"]
        assert len(tool_msgs) >= 3

        # 5. Trace captures tool chain, attachment and completion timings.
        trace = await app.store.get_trace(event.trace_id)
        events = [t["event"] for t in trace]
        assert events.count("agent_tool_call") >= 3
        assert "attachment" in events
        assert "first_token" in events
        assert "agent_end" in events
        assert "response_sent" in events
        attachment = next(t for t in trace if t["event"] == "attachment")
        assert attachment["data"]["cards"] == 1
    finally:
        app.provider_manager.chat_stream = original_chat_stream  # type: ignore[method-assign]
        await app.stop()
