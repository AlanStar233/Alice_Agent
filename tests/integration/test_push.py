from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from alice_agent.app import AliceApp
from alice_agent.dashboard.server import create_app


def test_proactive_push_api_text_markdown_and_card(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    with TestClient(create_app(app)) as client:
        client.post("/api/v1/auth/setup", json={"password": "secret123"})
        client.post(
            "/api/v1/bots",
            json={
                "id": "push-bot",
                "type": "mock",
                "name": "Push Bot",
                "enable": True,
                "config": {},
            },
        )
        target = "mock:push-bot:friend:u1"
        client.put("/api/v1/aliases", json={"umo": target, "alias": "推送测试用户"})
        targets = client.get("/api/v1/push/targets").json()["data"]
        assert any(t["value"] == target for t in targets)

        text_res = client.post(
            "/api/v1/push",
            json={"target_umo": target, "msg_type": "text", "content": "主动推送文本"},
        ).json()["data"]
        assert text_res["ok"] is True
        adapter = app.platform_manager.get_adapter("push-bot")
        assert adapter is not None
        assert adapter.sent_messages[-1]["text"] == "主动推送文本"

        md_res = client.post(
            "/api/v1/push",
            json={
                "target_umo": target,
                "msg_type": "markdown",
                "content": "**富文本**\n\n- 列表项",
                "image_url": "https://example.com/cover.jpg",
            },
        ).json()["data"]
        assert md_res["msg_type"] == "markdown"
        assert len(adapter.sent_messages[-1]["images"]) == 1

        card_res = client.post(
            "/api/v1/push",
            json={
                "target_umo": target,
                "msg_type": "card",
                "card_type": "news_notice",
                "title": "推送卡片",
                "desc": "副标题",
                "sub_title": "正文说明",
                "image_url": "https://example.com/cover.jpg",
                "url": "https://example.com/detail",
            },
        ).json()["data"]
        assert card_res["msg_type"] == "card"
        card = adapter.sent_messages[-1]["cards"][0]["card"]
        assert card["card_type"] == "news_notice"
        assert card["card_image"]["url"] == "https://example.com/cover.jpg"
        assert card["card_action"] == {"type": 1, "url": "https://example.com/detail"}

        # Local image upload works for text/markdown attachments and card cover.
        import base64

        png_b64 = base64.b64encode(b"\x89PNG\r\n\x1a\nfake-png").decode()
        data_url = f"data:image/png;base64,{png_b64}"
        upload_text = client.post(
            "/api/v1/push",
            json={
                "target_umo": target,
                "msg_type": "markdown",
                "content": "带本地配图",
                "image_data": data_url,
                "image_name": "local.png",
            },
        ).json()["data"]
        assert upload_text["ok"] is True
        assert adapter.sent_messages[-1]["images"][0]["base64"] == png_b64

        upload_card = client.post(
            "/api/v1/push",
            json={
                "target_umo": target,
                "msg_type": "card",
                "card_type": "news_notice",
                "title": "本地上传封面",
                "url": "https://example.com/detail",
                "image_data": data_url,
                "image_name": "cover.png",
            },
        ).json()["data"]
        assert upload_card["ok"] is True
        uploaded_card = adapter.sent_messages[-1]["cards"][0]["card"]
        cover_url = uploaded_card["card_image"]["url"]
        assert "/api/v1/media/public/" in cover_url
        public_path = "/api/v1/media/public/" + cover_url.split("/api/v1/media/public/", 1)[1]
        public_res = client.get(public_path)
        assert public_res.status_code == 200
        assert public_res.content == b"\x89PNG\r\n\x1a\nfake-png"

        # Pushed message is persisted in session history for Web display.
        sessions = client.get("/api/v1/sessions").json()["data"]
        session = next(s for s in sessions if s["umo"] == target)
        messages = client.get(f"/api/v1/sessions/{session['id']}/messages").json()["data"][
            "messages"
        ]
        assistant = [m for m in messages if m["role"] == "assistant"][-1]
        assert assistant["meta"]["proactive"] is True
        assert assistant["meta"]["exclude_from_context"] is True
        assert assistant["meta"]["cards"][0]["card"]["card_type"] == "news_notice"

        # Validation errors.
        missing_url = client.post(
            "/api/v1/push",
            json={"target_umo": target, "msg_type": "card", "title": "缺少链接"},
        )
        assert missing_url.status_code == 422
        missing_image = client.post(
            "/api/v1/push",
            json={
                "target_umo": target,
                "msg_type": "card",
                "card_type": "news_notice",
                "title": "缺少图片",
                "url": "https://example.com",
            },
        )
        assert missing_image.status_code == 422
        missing_bot = client.post(
            "/api/v1/push",
            json={"target_umo": "mock:no-bot:friend:u1", "msg_type": "text", "content": "hi"},
        )
        assert missing_bot.status_code == 404
