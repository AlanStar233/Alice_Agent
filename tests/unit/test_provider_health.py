from __future__ import annotations

from pathlib import Path

import pytest

from alice_agent.core.config.manager import ConfigManager
from alice_agent.core.provider.base import LLMChunk, ProviderError
from alice_agent.core.provider.manager import ProviderManager, set_current_trace_id


class FakeProvider:
    def __init__(self, model: str, failures: dict[str, int]) -> None:
        self.model = model
        self.failures = failures

    def chat_stream(self, messages, **kwargs):
        async def gen():
            if self.failures.get(self.model, 0) > 0:
                self.failures[self.model] -= 1
                raise ProviderError(f"{self.model} unavailable")
            yield LLMChunk(type="text", text=f"ok:{self.model}")
            yield LLMChunk(type="done")

        return gen()


@pytest.mark.asyncio
async def test_provider_circuit_breaker_open_skip_and_recover(tmp_path: Path) -> None:
    manager = ConfigManager(root=tmp_path)
    manager.ensure_initialized()
    manager.update_section(
        "providers",
        {
            "sources": [{"id": "s", "type": "openai_compatible", "enable": True}],
            "models": [
                {
                    "id": "s/bad",
                    "provider_source_id": "s",
                    "model": "bad",
                    "model_type": "chat",
                    "enable": True,
                },
                {
                    "id": "s/good",
                    "provider_source_id": "s",
                    "model": "good",
                    "model_type": "chat",
                    "enable": True,
                },
            ],
            "default_model": "s/bad",
            "request_max_retries": 0,
            "circuit_breaker": {
                "enabled": True,
                "failure_threshold": 2,
                "cooldown_seconds": 60,
            },
        },
    )
    failures = {"bad": 10, "good": 0}
    calls: dict[str, int] = {"bad": 0, "good": 0}

    def build_provider(model_config, source_config):
        model = str(model_config.get("model"))
        provider = FakeProvider(model, failures)
        original = provider.chat_stream

        def counted(messages, **kwargs):
            calls[model] += 1
            return original(messages, **kwargs)

        provider.chat_stream = counted  # type: ignore[method-assign]
        return provider

    pm = ProviderManager(manager)
    pm.build_provider = build_provider  # type: ignore[method-assign]
    events: list[tuple[str, dict]] = []

    async def recorder(trace_id, event, data):
        events.append((event, data))

    pm.set_trace_recorder(recorder)

    async def run_once(trace_id: str) -> list[str]:
        set_current_trace_id(trace_id)
        return [
            chunk.text
            async for chunk in pm.chat_stream([{"role": "user", "content": "hi"}])
            if chunk.type == "text"
        ]

    # Two failures open the circuit, while fallback to good model still succeeds.
    assert await run_once("t1") == ["ok:good"]
    assert await run_once("t2") == ["ok:good"]
    snap = {row["model_id"]: row for row in pm.health_snapshot()}
    assert snap["s/bad"]["state"] == "open"
    assert snap["s/bad"]["consecutive_failures"] == 2

    # Third request skips the open circuit entirely.
    assert await run_once("t3") == ["ok:good"]
    assert calls["bad"] == 2
    snap = {row["model_id"]: row for row in pm.health_snapshot()}
    assert snap["s/bad"]["skipped_count"] == 1
    assert any(event == "provider_circuit_skip" for event, _ in events)
    assert any(event == "provider_circuit_open" for event, _ in events)

    # Simulate cooldown elapsed -> half-open probe succeeds and closes the circuit.
    failures["bad"] = 0
    pm._health["s/bad"]["opened_monotonic"] -= 120
    assert await run_once("t4") == ["ok:bad"]
    snap = {row["model_id"]: row for row in pm.health_snapshot()}
    assert snap["s/bad"]["state"] == "closed"
    assert any(event == "provider_circuit_close" for event, _ in events)

    pm.reset_health("s/bad")
    reset_row = next(row for row in pm.health_snapshot() if row["model_id"] == "s/bad")
    assert reset_row["state"] == "closed"
    assert reset_row["consecutive_failures"] == 0
