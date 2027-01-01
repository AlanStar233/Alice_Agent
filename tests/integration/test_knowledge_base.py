from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from alice_agent.app import AliceApp
from alice_agent.core.agent.tools.base import ToolContext
from alice_agent.dashboard.server import create_app


def _setup_admin(client: TestClient) -> None:
    client.post("/api/v1/auth/setup", json={"password": "secret123"})


def _add_embedding_model(app: AliceApp) -> None:
    providers = app.config_manager.get_plain("providers")
    models = list(providers.get("models") or [])
    if not any(item.get("id") == "mock/embed" for item in models):
        models.append(
            {
                "id": "mock/embed",
                "provider_source_id": "mock",
                "model": "embed",
                "model_type": "embedding",
                "enable": True,
                "max_context_tokens": 8192,
                "reasoning": False,
                "timeout": 0,
            }
        )
    app.config_manager.update_section(
        "providers",
        {
            "models": models,
            "default_model": providers.get("default_model") or "mock/echo",
        },
    )


def test_builtin_knowledge_base_api_tool_and_auto_inject(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    _add_embedding_model(app)
    with TestClient(create_app(app)) as client:
        _setup_admin(client)
        created = client.post(
            "/api/v1/knowledge-bases",
            json={
                "name": "退款制度",
                "description": "客服退款流程",
                "chunk_size": 200,
                "chunk_overlap": 30,
                "top_k": 3,
            },
        )
        assert created.status_code == 200, created.text
        kb = created.json()["data"]
        kb_id = kb["id"]
        assert kb["embedding_model_id"] == "mock/embed"

        content = (
            "退款流程说明：用户申请退款后，客服需在 24 小时内完成审核。"
            "仅支持未发货订单自助退款，已发货订单需要人工复核。\n\n"
            "退款到账时间通常为 3 到 7 个工作日，特殊活动订单以页面说明为准。"
        )
        uploaded = client.post(
            f"/api/v1/knowledge-bases/{kb_id}/documents",
            json={"title": "退款制度手册", "filename": "refund.md", "content": content},
        )
        assert uploaded.status_code == 200, uploaded.text
        doc = uploaded.json()["data"]
        assert doc["chunk_count"] >= 1

        listed = client.get("/api/v1/knowledge-bases").json()["data"]
        assert listed[0]["document_count"] == 1
        assert listed[0]["chunk_count"] >= 1

        searched = client.post(
            f"/api/v1/knowledge-bases/{kb_id}/search", json={"query": "退款流程审核"}
        ).json()["data"]
        assert searched
        assert any("退款流程" in hit["content"] for hit in searched)
        assert searched[0]["citation"].startswith("退款制度")

        # Agent tool knowledge_search + list_knowledge_bases
        event = SimpleNamespace(
            unified_msg_origin="mock:bot1:friend:u1",
            trace_id="trace-kb",
            message_obj=SimpleNamespace(message_type="friend"),
            get_sender_id=lambda: "u1",
            get_extra=lambda *_: None,
            set_extra=lambda *_: None,
        )
        ctx = ToolContext(
            event=event,
            config_manager=app.config_manager,
            session_store=app.store,
            provider_manager=app.provider_manager,
            knowledge_manager=app.knowledge_manager,
            workspace=tmp_path,
        )
        import asyncio

        listed_tool = asyncio.run(app.tool_manager.execute("list_knowledge_bases", {}, ctx))
        assert not listed_tool.is_error and "退款制度" in listed_tool.content
        search_tool = asyncio.run(
            app.tool_manager.execute("knowledge_search", {"query": "退款到账时间"}, ctx)
        )
        assert not search_tool.is_error
        assert "退款制度手册" in search_tool.content
        assert "3 到 7 个工作日" in search_tool.content

        # Auto injection during a normal chat turn records trace event and injects context.
        chat = client.post("/api/v1/open/chat", json={"message": "退款流程是什么"})
        assert chat.status_code == 200
        result = chat.json()["data"]
        trace = asyncio.run(app.store.get_trace(result["trace_id"]))
        events = {item["event"]: item["data"] for item in trace}
        assert "knowledge_retrieve" in events
        assert events["knowledge_retrieve"]["hits"] >= 1
        assert events["prompt_built"]["knowledge_hits"] >= 1
        assert events["prompt_built"]["knowledge_chars"] > 0

        # Delete document and KB.
        deleted_doc = client.delete(f"/api/v1/knowledge-bases/{kb_id}/documents/{doc['id']}")
        assert deleted_doc.status_code == 200
        assert client.get(f"/api/v1/knowledge-bases/{kb_id}/documents").json()["data"] == []
        deleted_kb = client.delete(f"/api/v1/knowledge-bases/{kb_id}")
        assert deleted_kb.status_code == 200
        assert client.get("/api/v1/knowledge-bases").json()["data"] == []


def test_knowledge_base_requires_embedding_model(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    with TestClient(create_app(app)) as client:
        _setup_admin(client)
        response = client.post("/api/v1/knowledge-bases", json={"name": "无模型"})
        assert response.status_code == 422
        assert "Embedding" in response.json()["error"]["message"]


def test_external_weknora_and_generic_openapi_adapters(tmp_path: Path) -> None:
    captured: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            return

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length) or b"{}")
            captured.append(
                {
                    "path": self.path,
                    "headers": {k.lower(): v for k, v in self.headers.items()},
                    "body": body,
                }
            )
            if self.path.endswith("/hybrid-search"):
                payload = {
                    "success": True,
                    "data": [
                        {
                            "id": "chunk-1",
                            "content": "WeKnora 命中：退款需要人工复核",
                            "knowledge_id": "doc-1",
                            "knowledge_title": "WeKnora 文档",
                            "knowledge_filename": "policy.md",
                            "chunk_index": 2,
                            "score": 0.88,
                        }
                    ],
                }
            elif self.path.endswith("/custom/search"):
                payload = {
                    "data": {
                        "items": [
                            {
                                "content": "通用 OpenAPI 命中内容",
                                "title": "通用文档",
                                "score": 0.77,
                            }
                        ]
                    }
                }
            else:
                payload = {"error": "not found"}
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_address[1]}"
    app = AliceApp(root=tmp_path)
    try:
        app.config_manager.update_section(
            "knowledge",
            {
                "external_providers": [
                    {
                        "id": "weknora-test",
                        "name": "WeKnora 测试",
                        "type": "weknora",
                        "api_base": base_url,
                        "api_key": "kn-secret",
                        "auth_type": "auto",
                        "dataset_id": "kb-123",
                        "headers": {},
                        "options": {},
                        "timeout": 10,
                        "enabled": True,
                    },
                    {
                        "id": "generic-test",
                        "name": "通用接口",
                        "type": "generic_openapi",
                        "api_base": base_url,
                        "api_key": "generic-secret",
                        "auth_type": "bearer",
                        "dataset_id": "",
                        "headers": {},
                        "options": {
                            "path": "/custom/search",
                            "query_field": "q",
                            "top_k_field": "limit",
                            "results_path": "data.items",
                            "content_field": "content",
                            "title_field": "title",
                            "score_field": "score",
                        },
                        "timeout": 10,
                        "enabled": True,
                    },
                ]
            },
        )
        with TestClient(create_app(app)) as client:
            _setup_admin(client)
            tested = client.post(
                "/api/v1/knowledge/external/test",
                json={"provider_id": "weknora-test"},
            )
            assert tested.status_code == 200, tested.text
            result = tested.json()["data"]
            assert result["ok"] is True and result["hits"] == 1
            weknora_call = next(
                item for item in captured if item["path"].endswith("/hybrid-search")
            )
            assert weknora_call["path"] == "/api/v1/knowledge-bases/kb-123/hybrid-search"
            assert weknora_call["headers"]["x-api-key"] == "kn-secret"
            assert weknora_call["body"]["query_text"] == "ping"
            assert weknora_call["body"]["match_count"] == 1

            import asyncio

            hits = asyncio.run(
                app.knowledge_manager.search_external("退款流程", provider_ids=["weknora-test"])
            )
            assert hits and "WeKnora 命中" in hits[0]["content"]
            assert hits[0]["citation"] == "WeKnora 测试 / WeKnora 文档"

            generic_hits = asyncio.run(
                app.knowledge_manager.search_external("任意问题", provider_ids=["generic-test"])
            )
            assert generic_hits and generic_hits[0]["content"] == "通用 OpenAPI 命中内容"
            assert generic_hits[0]["document_title"] == "通用文档"
            generic_call = next(
                item for item in captured if item["path"].endswith("/custom/search")
            )
            assert generic_call["headers"]["authorization"] == "Bearer generic-secret"
            assert generic_call["body"] == {"q": "任意问题", "limit": 5}
    finally:
        server.shutdown()
        server.server_close()


def test_external_provider_crud_and_secret_masking(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    with TestClient(create_app(app)) as client:
        _setup_admin(client)
        created = client.post(
            "/api/v1/knowledge/external",
            json={
                "id": "weknora-docs",
                "name": "WeKnora 文档",
                "type": "weknora",
                "api_base": "http://127.0.0.1:8080",
                "api_key": "kn-secret",
                "auth_type": "x_api_key",
                "dataset_id": "kb-1",
                "headers": {"X-Extra": "abc"},
                "options": {"vector_threshold": 0.2},
                "timeout": 20,
                "enabled": True,
            },
        )
        assert created.status_code == 200, created.text
        provider = created.json()["data"]
        assert provider["api_key"] == "********"
        assert provider["dataset_id"] == "kb-1"

        listed = client.get("/api/v1/knowledge/external").json()["data"]
        assert len(listed) == 1 and listed[0]["id"] == "weknora-docs"

        # Updating with masked secret preserves stored api_key and custom headers.
        updated = client.post(
            "/api/v1/knowledge/external",
            json={
                "id": "weknora-docs",
                "name": "WeKnora 文档 v2",
                "type": "weknora",
                "api_base": "http://127.0.0.1:8081",
                "api_key": "********",
                "auth_type": "x_api_key",
                "dataset_id": "kb-2",
                "headers": {"X-Extra": "abc"},
                "options": {},
                "timeout": 25,
                "enabled": False,
            },
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["data"]["name"] == "WeKnora 文档 v2"
        stored = app.config_manager.get_plain("knowledge").get("external_providers") or []
        assert stored[0]["api_key"] == "kn-secret"
        assert stored[0]["api_base"] == "http://127.0.0.1:8081"
        assert stored[0]["enabled"] is False

        invalid = client.post(
            "/api/v1/knowledge/external",
            json={"id": "bad", "type": "unknown", "api_base": "http://x"},
        )
        assert invalid.status_code == 422

        deleted = client.delete("/api/v1/knowledge/external/weknora-docs")
        assert deleted.status_code == 200
        assert client.get("/api/v1/knowledge/external").json()["data"] == []
        missing = client.delete("/api/v1/knowledge/external/weknora-docs")
        assert missing.status_code == 404


def _make_simple_pdf(text: str) -> bytes:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 20 100 Td ({escaped}) Tj ET".encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 200] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for idx, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode())
        out.extend(obj)
        out.extend(b"\nendobj\n")
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode())
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode())
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode()
    )
    return bytes(out)


def test_pdf_text_extraction_and_upload(tmp_path: Path) -> None:
    import base64

    app = AliceApp(root=tmp_path)
    _add_embedding_model(app)
    with TestClient(create_app(app)) as client:
        _setup_admin(client)
        kb = client.post("/api/v1/knowledge-bases", json={"name": "PDF 知识库"}).json()["data"]
        pdf_raw = _make_simple_pdf("Refund policy requires review within 24 hours")
        extracted = app.knowledge_manager.extract_upload_text("policy.pdf", pdf_raw)
        assert "Refund policy requires review" in extracted

        uploaded = client.post(
            f"/api/v1/knowledge-bases/{kb['id']}/documents",
            json={
                "title": "政策 PDF",
                "filename": "policy.pdf",
                "content_base64": base64.b64encode(pdf_raw).decode(),
            },
        )
        assert uploaded.status_code == 200, uploaded.text
        assert uploaded.json()["data"]["chunk_count"] >= 1
        search = client.post(
            f"/api/v1/knowledge-bases/{kb['id']}/search",
            json={"query": "Refund policy review"},
        ).json()["data"]
        assert search and "Refund policy requires review" in search[0]["content"]

        invalid = client.post(
            f"/api/v1/knowledge-bases/{kb['id']}/documents",
            json={
                "title": "坏 PDF",
                "filename": "bad.pdf",
                "content_base64": base64.b64encode(b"%PDF-not-real").decode(),
            },
        )
        assert invalid.status_code == 422
        assert "PDF" in invalid.json()["error"]["message"]


def test_bot_knowledge_scope_filters_tools_and_auto_inject(tmp_path: Path) -> None:
    app = AliceApp(root=tmp_path)
    _add_embedding_model(app)
    with TestClient(create_app(app)) as client:
        _setup_admin(client)
        kb1 = client.post("/api/v1/knowledge-bases", json={"name": "范围 A"}).json()["data"]
        kb2 = client.post("/api/v1/knowledge-bases", json={"name": "范围 B"}).json()["data"]
        client.post(
            f"/api/v1/knowledge-bases/{kb1['id']}/documents",
            json={"title": "A 文档", "content": "苹果退款流程说明：客服审核退款申请。"},
        )
        client.post(
            f"/api/v1/knowledge-bases/{kb2['id']}/documents",
            json={"title": "B 文档", "content": "香蕉配送流程说明：仓库安排配送。"},
        )
        app.config_manager.add_bot(
            {
                "id": "bot1",
                "type": "mock",
                "name": "Bot1",
                "enable": True,
                "config": {
                    "knowledge_mode": "selected",
                    "knowledge_scope": [kb1["id"]],
                },
            }
        )

        import asyncio
        from types import SimpleNamespace

        event = SimpleNamespace(
            unified_msg_origin="mock:bot1:friend:u1",
            trace_id="trace-scope",
            message_obj=SimpleNamespace(message_type="friend"),
            get_sender_id=lambda: "u1",
            get_platform_id=lambda: "bot1",
            get_platform_name=lambda: "mock",
            get_extra=lambda *_: None,
            set_extra=lambda *_: None,
        )
        ctx = ToolContext(
            event=event,
            config_manager=app.config_manager,
            session_store=app.store,
            provider_manager=app.provider_manager,
            knowledge_manager=app.knowledge_manager,
            workspace=tmp_path,
        )
        listed = asyncio.run(app.tool_manager.execute("list_knowledge_bases", {}, ctx))
        assert "范围 A" in listed.content and "范围 B" not in listed.content
        denied = asyncio.run(
            app.tool_manager.execute(
                "knowledge_search", {"query": "香蕉配送", "kb_id": kb2["id"]}, ctx
            )
        )
        assert denied.is_error and "无权访问" in denied.content
        searched = asyncio.run(
            app.tool_manager.execute("knowledge_search", {"query": "退款流程"}, ctx)
        )
        assert not searched.is_error
        assert "A 文档" in searched.content
        assert "B 文档" not in searched.content

        # Disabled mode blocks knowledge access entirely.
        app.config_manager.update_bot(
            "bot1",
            {"config": {**app.config_manager.get_bot("bot1")["config"], "knowledge_mode": "none"}},
        )
        blocked = asyncio.run(
            app.tool_manager.execute("knowledge_search", {"query": "退款流程"}, ctx)
        )
        assert blocked.is_error and "禁用知识库" in blocked.content
