from __future__ import annotations

from pathlib import Path

import pytest

from alice_agent.core.config.manager import ConfigManager
from alice_agent.core.provider.base import LLMChunk
from alice_agent.core.provider.manager import ProviderManager


@pytest.mark.asyncio
async def test_asr_embedding_and_chat_model_type_resolution(tmp_path: Path, monkeypatch) -> None:
    manager = ConfigManager(root=tmp_path)
    manager.ensure_initialized()
    manager.update_section(
        "providers",
        {
            "sources": [
                {
                    "id": "sys",
                    "type": "openai_compatible",
                    "api_base": "https://example.com/v1",
                    "enable": True,
                }
            ],
            "models": [
                {
                    "id": "sys/chat",
                    "provider_source_id": "sys",
                    "model": "chat-model",
                    "model_type": "chat",
                    "enable": True,
                },
                {
                    "id": "sys/embed-bad",
                    "provider_source_id": "sys",
                    "model": "embed-bad",
                    "model_type": "embedding",
                    "enable": True,
                },
                {
                    "id": "sys/embed-good",
                    "provider_source_id": "sys",
                    "model": "embed-good",
                    "model_type": "embedding",
                    "enable": True,
                },
                {
                    "id": "sys/asr",
                    "provider_source_id": "sys",
                    "model": "asr-model",
                    "model_type": "asr",
                    "enable": True,
                },
            ],
            "default_model": "sys/chat",
            "fallback_models": ["sys/embed-good"],
        },
    )
    pm = ProviderManager(manager)

    class FakeProvider:
        def __init__(self, model: str) -> None:
            self.model = model

        async def embed(self, texts):
            if self.model == "embed-bad":
                raise RuntimeError("embedding unavailable")
            return [[1.0, 0.0] for _ in texts]

        async def transcribe(self, data, filename, *, language=None):
            return f"transcript:{self.model}:{filename}:{language}"

    monkeypatch.setattr(
        pm,
        "build_provider",
        lambda model_config, source_config: FakeProvider(str(model_config.get("model"))),
    )
    assert pm.get_model_config()["id"] == "sys/chat"
    assert pm.has_model_type("embedding") is True
    vectors = await pm.embed_texts(["hello"])
    assert vectors == [[1.0, 0.0]]
    text = await pm.transcribe_audio(b"audio", "voice.mp3", language="zh")
    assert text == "transcript:asr-model:voice.mp3:zh"


@pytest.mark.asyncio
async def test_probe_model_type_by_real_interfaces(tmp_path: Path, monkeypatch) -> None:
    manager = ConfigManager(root=tmp_path)
    manager.ensure_initialized()
    manager.update_section(
        "providers",
        {
            "sources": [{"id": "s", "type": "openai_compatible", "enable": True}],
            "models": [
                {
                    "id": "s/m",
                    "provider_source_id": "s",
                    "model": "m",
                    "model_type": "chat",
                    "enable": True,
                }
            ],
        },
    )
    pm = ProviderManager(manager)

    class ProbeProvider:
        def __init__(self, supported: str) -> None:
            self.supported = supported

        async def embed(self, texts):
            if self.supported != "embedding":
                raise RuntimeError("embeddings not supported")
            return [[0.1, 0.2] for _ in texts]

        async def transcribe(self, data, filename, *, language=None):
            if self.supported != "asr":
                raise RuntimeError("transcribe not supported")
            return "ok"

        async def rerank(self, query, documents, *, top_n=None):
            if self.supported != "rerank":
                raise RuntimeError("rerank not supported")
            return [{"index": 0, "relevance_score": 0.9}]

        async def generate_image(self, prompt, *, size="1024x1024", n=1):
            if self.supported != "image":
                raise RuntimeError("image generation not supported")
            return [b"png"]

        def chat_stream(self, messages, **kwargs):
            async def gen():
                if self.supported != "chat":
                    raise RuntimeError("chat not supported")
                yield LLMChunk(type="text", text="pong")
                yield LLMChunk(type="done")

            return gen()

    for expected in ("embedding", "asr", "chat", "rerank", "image"):
        monkeypatch.setattr(
            pm, "build_provider", lambda model_config, source_config, e=expected: ProbeProvider(e)
        )
        result = await pm.probe_model_type("s/m", timeout=5)
        assert result["type"] == expected, result
        assert result["available"] is True

    monkeypatch.setattr(
        pm, "build_provider", lambda model_config, source_config: ProbeProvider("none")
    )
    failed = await pm.probe_model_type("s/m", timeout=5)
    assert failed["type"] == ""
    assert failed["available"] is False
    assert set(failed["attempts"]) == {"embedding", "asr", "chat", "rerank", "image"}


@pytest.mark.asyncio
async def test_asr_connectivity_test_uses_transcribe_endpoint(tmp_path: Path, monkeypatch) -> None:
    manager = ConfigManager(root=tmp_path)
    manager.ensure_initialized()
    manager.update_section(
        "providers",
        {
            "sources": [{"id": "s", "type": "openai_compatible", "enable": True}],
            "models": [
                {
                    "id": "s/asr",
                    "provider_source_id": "s",
                    "model": "qwen3-asr-flash",
                    "model_type": "asr",
                    "enable": True,
                }
            ],
        },
    )
    pm = ProviderManager(manager)
    calls: list[tuple[bytes, str]] = []

    class FakeAsrProvider:
        async def transcribe(self, data, filename, *, language=None):
            calls.append((data, filename))
            return "ok"

    monkeypatch.setattr(pm, "build_provider", lambda model_config, source_config: FakeAsrProvider())
    result = await pm.test_model("s/asr", timeout=5)
    assert result["status"] == "available", result
    assert calls and calls[0][1].endswith(".wav")
    assert calls[0][0].startswith(b"RIFF")
