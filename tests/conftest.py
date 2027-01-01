from __future__ import annotations

from pathlib import Path

import pytest

from alice_agent.app import AliceApp
from alice_agent.core.config.schema import ADAPTER_FIELDS, ADAPTER_META, DEFAULT_CONFIG

# Tests use an internal deterministic mock provider; production defaults contain no mock source/model.
ADAPTER_META["mock"] = {
    "type": "mock",
    "name": "Mock 调试 Adapter（仅测试）",
    "description": "测试用",
    "supported_components": ["plain"],
    "supports_streaming": True,
    "supports_proactive": False,
}
ADAPTER_FIELDS["mock"] = []

DEFAULT_CONFIG["providers"] = {
    "sources": [{"id": "mock", "type": "mock", "enable": True}],
    "models": [
        {
            "id": "mock/echo",
            "provider_source_id": "mock",
            "model": "echo",
            "model_type": "chat",
            "enable": True,
            "max_context_tokens": 128000,
            "reasoning": False,
            "timeout": 0,
        }
    ],
    "default_model": "mock/echo",
    "fallback_models": [],
    "request_max_retries": 1,
    "virtual_models": [],
}


@pytest.fixture
def app_root(tmp_path: Path) -> Path:
    return tmp_path


@pytest.fixture
async def alice_app(app_root: Path):
    app = AliceApp(root=app_root)
    await app.initialize()
    yield app
    await app.stop()
