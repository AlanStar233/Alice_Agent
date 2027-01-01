from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from alice_agent.app import AliceApp
from alice_agent.dashboard.server import create_app


def _client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(AliceApp(root=tmp_path)))


def test_provider_source_templates_import_and_test_flow(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        client.post("/api/v1/auth/setup", json={"password": "secret123"})

        templates = client.get("/api/v1/meta/provider-templates").json()["data"]
        assert any(
            t["id"] == "openai" and t["api_base"].startswith("https://api.openai.com")
            for t in templates
        )
        assert any(t["id"] == "custom" for t in templates)

        # Create a provider source (secret masked in response)
        created = client.post(
            "/api/v1/provider-sources",
            json={
                "id": "my-mock",
                "type": "mock",
                "api_base": "",
                "api_key": "plain-secret",
                "headers": {"Authorization": "Bearer abc"},
                "enable": True,
            },
        )
        assert created.status_code == 200
        source = created.json()["data"]
        assert source["id"] == "my-mock"
        assert source["api_key"] == "********"
        assert source["headers"]["Authorization"] == "********"

        # Editing with masked secrets preserves real values
        edited = client.post(
            "/api/v1/provider-sources",
            json={**source, "timeout": 90},
        )
        assert edited.status_code == 200
        stored = client.get("/api/v1/config/providers").json()["data"]["values"]["sources"]
        stored_mock = next(s for s in stored if s["id"] == "my-mock")
        assert stored_mock["api_key"]
        assert stored_mock["headers"]["Authorization"]

        # Fetch model list from provider source
        fetched = client.get("/api/v1/provider-sources/my-mock/models").json()["data"]
        assert (
            fetched[
                "providers_source_id" if "providers_source_id" in fetched else "provider_source_id"
            ]
            == "my-mock"
        )
        assert {"echo", "reasoning"} <= set(fetched["models"])

        # Import selected models
        imported = client.post(
            "/api/v1/provider-sources/my-mock/import-models",
            json={"models": ["echo", "reasoning"]},
        ).json()["data"]
        assert sorted(imported["added"]) == ["my-mock/echo", "my-mock/reasoning"]
        assert imported["skipped"] == []
        # Import again -> skipped
        reimported = client.post(
            "/api/v1/provider-sources/my-mock/import-models",
            json={"models": ["echo"]},
        ).json()["data"]
        assert reimported["added"] == [] and reimported["skipped"] == ["my-mock/echo"]

        # Manual model add via provider upsert endpoint
        manual = client.post(
            "/api/v1/providers",
            json={"id": "my-mock/manual", "provider_source_id": "my-mock", "model": "manual"},
        )
        assert manual.status_code == 200
        assert manual.json()["data"]["id"] == "my-mock/manual"

        # Provider list
        listed = client.get("/api/v1/providers").json()["data"]
        ids = {m["id"] for m in listed["models"]}
        assert {"my-mock/echo", "my-mock/reasoning", "my-mock/manual"} <= ids

        # Connectivity test (AstrBot-style shape)
        tested = client.post("/api/v1/providers/my-mock/echo/test")
        assert tested.status_code == 200
        result = tested.json()["data"]
        assert result["id"] == "my-mock/echo"
        assert result["status"] == "available"
        assert result["error"] is None
        assert result["latency_ms"] is not None
        assert "model" in result and "type" in result and "name" in result

        # Test non-existent model
        missing = client.post("/api/v1/providers/not/exist/test")
        assert missing.status_code == 404

        # Set default model via existing config endpoint
        updated = client.put("/api/v1/config/providers", json={"default_model": "my-mock/echo"})
        assert updated.status_code == 200
        assert client.get("/api/v1/providers").json()["data"]["default_model"] == "my-mock/echo"

        # Delete model
        deleted_model = client.delete("/api/v1/providers/my-mock/echo")
        assert deleted_model.status_code == 200
        after_delete = client.get("/api/v1/providers").json()["data"]
        assert after_delete["default_model"] != "my-mock/echo"

        # Delete source removes remaining models
        deleted_source = client.delete("/api/v1/provider-sources/my-mock")
        assert deleted_source.status_code == 200
        remaining = client.get("/api/v1/providers").json()["data"]["models"]
        assert all(m["provider_source_id"] != "my-mock" for m in remaining)
        assert all(
            s["id"] != "my-mock" for s in client.get("/api/v1/provider-sources").json()["data"]
        )


def test_import_models_auto_probes_types_via_interfaces(tmp_path: Path) -> None:
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    calls: list[tuple[str, str]] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            return

        def _send(self, status: int, payload: dict) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length else b""
            body_text = raw.decode("utf-8", errors="ignore")
            if self.path.endswith("/embeddings"):
                try:
                    model = json.loads(body_text).get("model", "")
                except Exception:
                    model = ""
                calls.append(("embedding", model))
                if model == "embed-model":
                    self._send(200, {"data": [{"index": 0, "embedding": [0.1, 0.2]}]})
                else:
                    self._send(404, {"error": "no embeddings"})
            elif self.path.endswith("/audio/transcriptions"):
                is_asr = "asr-model" in body_text
                calls.append(("asr", "asr-model" if is_asr else "other"))
                if is_asr:
                    self._send(200, {"text": "ok"})
                else:
                    self._send(404, {"error": "no asr"})
            elif self.path.endswith("/chat/completions"):
                try:
                    model = json.loads(body_text).get("model", "")
                except Exception:
                    model = ""
                calls.append(("chat", model))
                if model == "chat-model":
                    self._send(
                        200,
                        {"choices": [{"message": {"content": "pong"}}]},
                    )
                else:
                    self._send(404, {"error": "no chat"})
            else:
                self._send(404, {"error": "unknown"})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        with _client(tmp_path) as client:
            client.post("/api/v1/auth/setup", json={"password": "secret123"})
            source = client.post(
                "/api/v1/provider-sources",
                json={
                    "id": "probe-src",
                    "type": "openai_compatible",
                    "api_base": base_url,
                    "api_key": "test-key",
                    "enable": True,
                },
            )
            assert source.status_code == 200
            imported = client.post(
                "/api/v1/provider-sources/probe-src/import-models",
                json={
                    "models": ["embed-model", "asr-model", "chat-model"],
                    "model_type": "auto",
                },
            )
            assert imported.status_code == 200, imported.text
            data = imported.json()["data"]
            types = data["model_types"]
            assert types["probe-src/embed-model"] == "embedding"
            assert types["probe-src/asr-model"] == "asr"
            assert types["probe-src/chat-model"] == "chat"
            assert data["failed"] == []
            models = {
                item["id"]: item["model_type"]
                for item in client.get("/api/v1/providers").json()["data"]["models"]
            }
            assert models["probe-src/embed-model"] == "embedding"
            assert models["probe-src/asr-model"] == "asr"
            assert models["probe-src/chat-model"] == "chat"
            # Default chat model should not be replaced by embedding/asr imports.
            assert client.get("/api/v1/providers").json()["data"]["default_model"] == "mock/echo"

            # Manual probe endpoint validates an existing model via real endpoints.
            probed = client.post("/api/v1/providers/probe-src/embed-model/probe")
            assert probed.status_code == 200, probed.text
            assert probed.json()["data"]["type"] == "embedding"

            # Per-model manual type mapping skips probing for those models.
            calls_before = list(calls)
            manual = client.post(
                "/api/v1/provider-sources/probe-src/import-models",
                json={
                    "models": ["manual-chat", "manual-embed"],
                    "model_type": "auto",
                    "model_types": {"manual-chat": "chat", "manual-embed": "embedding"},
                },
            )
            assert manual.status_code == 200, manual.text
            manual_data = manual.json()["data"]
            assert manual_data["model_types"]["probe-src/manual-chat"] == "chat"
            assert manual_data["model_types"]["probe-src/manual-embed"] == "embedding"
            assert calls == calls_before

            # A model whose endpoints all fail cannot be auto-imported.
            failed = client.post(
                "/api/v1/provider-sources/probe-src/import-models",
                json={"models": ["bad-model"], "model_type": "auto"},
            )
            assert failed.status_code == 422
            assert failed.json()["error"]["code"] == "probe_failed"
            assert any(kind == "chat" for kind, _ in calls)
    finally:
        server.shutdown()
        server.server_close()


def test_import_uses_models_metadata_and_model_specific_embedding_base(tmp_path: Path) -> None:
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    paths: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            return

        def _json(self, status: int, payload: dict) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            paths.append(f"GET {self.path}")
            if self.path.endswith("/models"):
                host = f"http://127.0.0.1:{self.server.server_port}"
                self._json(
                    200,
                    {
                        "data": [
                            {
                                "id": "meta-embed",
                                "type": "embedding",
                                "modalities": {"output": ["embedding"]},
                                "api": {"embeddings": {"base_url": f"{host}/embed/v1"}},
                            },
                            {
                                "id": "meta-chat",
                                "type": "chat",
                                "api": {"chat-completions": {"base_url": f"{host}/bad-chat/v1"}},
                            },
                        ]
                    },
                )
            else:
                self._json(404, {})

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            if length:
                self.rfile.read(length)
            paths.append(f"POST {self.path}")
            if self.path == "/embed/v1/embeddings":
                self._json(200, {"data": [{"index": 0, "embedding": [0.1, 0.2]}]})
            else:
                self._json(404, {"error": "wrong endpoint"})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        with _client(tmp_path) as client:
            client.post("/api/v1/auth/setup", json={"password": "secret123"})
            client.post(
                "/api/v1/provider-sources",
                json={
                    "id": "meta-src",
                    "type": "openai_compatible",
                    "api_base": f"{base_url}/api/v1",
                    "api_key": "k",
                    "enable": True,
                },
            )
            imported = client.post(
                "/api/v1/provider-sources/meta-src/import-models",
                json={"models": ["meta-embed", "meta-chat"], "model_type": "auto"},
            )
            assert imported.status_code == 200, imported.text
            data = imported.json()["data"]
            types = data["model_types"]
            assert types["meta-src/meta-embed"] == "embedding"
            assert types["meta-src/meta-chat"] == "chat"
            models = {item["id"]: item for item in data["models"]}
            assert models["meta-src/meta-embed"]["api_base"] == f"{base_url}/embed/v1"
            # Chat should keep source api_base (metadata chat endpoint may need special headers).
            assert not models["meta-src/meta-chat"].get("api_base")
            # Embedding connectivity test / health check must use the model-specific base.
            tested = client.post("/api/v1/providers/meta-src/meta-embed/test")
            assert tested.status_code == 200, tested.text
            assert tested.json()["data"]["status"] == "available"
            assert "POST /embed/v1/embeddings" in paths
            assert "POST /api/v1/embeddings" not in paths
    finally:
        server.shutdown()
        server.server_close()
