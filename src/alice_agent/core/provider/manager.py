"""Provider manager: model resolution, retries, fallback and health."""

from __future__ import annotations

import asyncio
import base64
import copy
import logging
import time
from collections.abc import AsyncIterator
from contextvars import ContextVar
from typing import Any

from alice_agent.core.provider.base import ChatProvider, LLMChunk, ProviderError

from .sources.mock import MockProvider
from .sources.openai_compatible import OpenAICompatibleProvider

logger = logging.getLogger(__name__)


def _make_test_wav(seconds: float = 0.25, sample_rate: int = 16000) -> bytes:
    """Generate a small valid mono WAV for ASR connectivity/probe checks."""
    import io
    import math
    import wave

    frames = bytearray()
    total = int(seconds * sample_rate)
    for idx in range(total):
        sample = int(180 * math.sin(2 * math.pi * 440 * idx / sample_rate))
        frames.extend(sample.to_bytes(2, byteorder="little", signed=True))
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(bytes(frames))
    return buffer.getvalue()


_current_trace_id: ContextVar[str | None] = ContextVar("provider_trace_id", default=None)


def set_current_trace_id(trace_id: str | None) -> None:
    _current_trace_id.set(trace_id)


def get_current_trace_id() -> str | None:
    return _current_trace_id.get()


class ProviderManager:
    def __init__(self, config_manager: Any) -> None:
        self.config_manager = config_manager
        self._before_request_hooks: list[Any] = []
        self._after_response_hooks: list[Any] = []
        self._external_before_hooks: list[Any] = []
        self._external_after_hooks: list[Any] = []
        self._trace_recorder: Any = None
        self._health: dict[str, dict[str, Any]] = {}
        self._health_task: asyncio.Task[Any] | None = None

    def set_trace_recorder(self, recorder: Any) -> None:
        self._trace_recorder = recorder

    async def _emit_trace(self, trace_id: str | None, event: str, data: dict[str, Any]) -> None:
        if not trace_id or self._trace_recorder is None:
            return
        try:
            await self._trace_recorder(trace_id, event, data)
        except Exception:  # noqa: BLE001
            logger.debug("Failed to record provider trace", exc_info=True)

    def _circuit_config(self) -> tuple[bool, int, float]:
        raw = self._providers_config().get("circuit_breaker") or {}
        enabled = bool(raw.get("enabled", True))
        threshold = max(1, int(raw.get("failure_threshold") or 3))
        cooldown = max(1.0, float(raw.get("cooldown_seconds") or 60))
        return enabled, threshold, cooldown

    def _health_entry(self, model_id: str) -> dict[str, Any]:
        entry = self._health.get(model_id)
        if entry is None:
            entry = {
                "model_id": model_id,
                "state": "closed",
                "consecutive_failures": 0,
                "opened_at": 0.0,
                "opened_monotonic": 0.0,
                "half_open_in_flight": False,
                "last_error": "",
                "last_success_at": 0.0,
                "last_failure_at": 0.0,
                "skipped_count": 0,
                "last_latency_ms": None,
                "last_test_at": 0.0,
                "last_test_ok": None,
                "last_test_error": "",
                "last_test_latency_ms": None,
            }
            self._health[model_id] = entry
        return entry

    def _circuit_allows(self, model_id: str) -> tuple[bool, dict[str, Any]]:
        enabled, _, cooldown = self._circuit_config()
        entry = self._health_entry(model_id)
        if not enabled:
            return True, entry
        now = time.monotonic()
        if entry["state"] == "open":
            if now - float(entry["opened_monotonic"] or 0) >= cooldown:
                entry["state"] = "half_open"
                entry["half_open_in_flight"] = True
                return True, entry
            entry["skipped_count"] += 1
            return False, entry
        if entry["state"] == "half_open":
            if entry["half_open_in_flight"]:
                entry["skipped_count"] += 1
                return False, entry
            entry["half_open_in_flight"] = True
        return True, entry

    async def _mark_success(
        self, model_id: str, *, latency_ms: float | None = None, trace_id: str | None = None
    ) -> None:
        entry = self._health_entry(model_id)
        previous = entry["state"]
        entry["state"] = "closed"
        entry["consecutive_failures"] = 0
        entry["opened_at"] = 0.0
        entry["opened_monotonic"] = 0.0
        entry["half_open_in_flight"] = False
        entry["last_error"] = ""
        entry["last_success_at"] = time.time()
        if latency_ms is not None:
            entry["last_latency_ms"] = round(latency_ms, 2)
        if previous != "closed":
            logger.info("Provider circuit closed for %s", model_id)
            await self._emit_trace(trace_id, "provider_circuit_close", {"model_id": model_id})

    async def _mark_failure(
        self, model_id: str, error: str, *, trace_id: str | None = None
    ) -> None:
        enabled, threshold, _ = self._circuit_config()
        entry = self._health_entry(model_id)
        entry["consecutive_failures"] += 1
        entry["last_failure_at"] = time.time()
        entry["last_error"] = error
        entry["half_open_in_flight"] = False
        if not enabled:
            return
        was_open = entry["state"] == "open"
        if entry["state"] == "half_open" or entry["consecutive_failures"] >= threshold:
            entry["state"] = "open"
            entry["opened_at"] = time.time()
            entry["opened_monotonic"] = time.monotonic()
            logger.warning(
                "Provider circuit opened for %s after %d failures: %s",
                model_id,
                entry["consecutive_failures"],
                error,
            )
            await self._emit_trace(
                trace_id,
                "provider_circuit_open",
                {
                    "model_id": model_id,
                    "failures": entry["consecutive_failures"],
                    "error": error,
                    "reopened": was_open,
                },
            )

    def health_snapshot(self) -> list[dict[str, Any]]:
        enabled, threshold, cooldown = self._circuit_config()
        models = self._providers_config().get("models") or []
        now_mono = time.monotonic()
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        for model in models:
            model_id = str(model.get("id") or "")
            if not model_id or model_id in seen:
                continue
            seen.add(model_id)
            entry = self._health_entry(model_id)
            state = entry["state"]
            remaining = 0.0
            if state == "open":
                remaining = max(0.0, cooldown - (now_mono - float(entry["opened_monotonic"] or 0)))
            rows.append(
                {
                    **entry,
                    "model": str(model.get("model") or model_id),
                    "model_type": str(model.get("model_type") or "chat"),
                    "provider_source_id": str(model.get("provider_source_id") or ""),
                    "enable": bool(model.get("enable", True)),
                    "circuit_enabled": enabled,
                    "failure_threshold": threshold,
                    "cooldown_seconds": cooldown,
                    "cooldown_remaining": round(remaining, 1),
                }
            )
        return rows

    def reset_health(self, model_id: str | None = None) -> None:
        if model_id is None:
            self._health.clear()
            return
        self._health.pop(model_id, None)

    async def start_health_monitor(self) -> None:
        if self._health_task is not None and not self._health_task.done():
            return
        self._health_task = asyncio.create_task(self._health_monitor_loop())

    async def stop_health_monitor(self) -> None:
        task, self._health_task = self._health_task, None
        if task is None:
            return
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):  # noqa: BLE001
            pass

    async def _health_monitor_loop(self) -> None:
        while True:
            cfg = self._providers_config().get("health_check") or {}
            interval = max(30, int(cfg.get("interval_seconds") or 300))
            if not bool(cfg.get("enabled", False)):
                await asyncio.sleep(30)
                continue
            try:
                await self.run_health_checks()
            except Exception:  # noqa: BLE001
                logger.exception("Provider health check round failed")
            await asyncio.sleep(interval)

    async def run_health_checks(self) -> list[dict[str, Any]]:
        rows = await asyncio.gather(
            *[
                self.test_model(str(model.get("id")), timeout=30.0, apply_health=True)
                for model in self._providers_config().get("models") or []
                if model.get("id") and model.get("enable", True)
            ]
        )
        return list(rows)

    def register_before_request_hook(self, hook: Any) -> None:
        self._before_request_hooks.append(hook)

    def register_after_response_hook(self, hook: Any) -> None:
        self._after_response_hooks.append(hook)

    def set_external_hooks(self, before: list[Any], after: list[Any]) -> None:
        self._external_before_hooks = list(before)
        self._external_after_hooks = list(after)

    def _providers_config(self) -> dict[str, Any]:
        return self.config_manager.get("providers", {}) or {}

    def list_models(self) -> list[dict[str, Any]]:
        return copy.deepcopy(self._providers_config().get("models") or [])

    def list_sources(self) -> list[dict[str, Any]]:
        return copy.deepcopy(self._providers_config().get("sources") or [])

    def get_model_config(
        self, model_id: str | None = None, *, any_type: bool = False
    ) -> dict[str, Any]:
        providers = self._providers_config()
        target = model_id or providers.get("default_model") or ""
        models = providers.get("models") or []
        if any_type and target:
            for model in models:
                if model.get("id") == target and model.get("enable", True):
                    return copy.deepcopy(model)
        virtual = providers.get("virtual_models") or []
        if isinstance(virtual, dict):
            virtual = [{"id": key, "models": value} for key, value in virtual.items()]
        for item in virtual:
            if isinstance(item, dict) and str(item.get("id") or "") == target:
                targets = item.get("models") or []
                for target_id in targets:
                    for model in models:
                        if (
                            model.get("id") == target_id
                            and model.get("enable", True)
                            and str(model.get("model_type") or "chat") == "chat"
                        ):
                            resolved = copy.deepcopy(model)
                            resolved["virtual_id"] = target
                            return resolved
        for model in models:
            if (
                model.get("id") == target
                and model.get("enable", True)
                and str(model.get("model_type") or "chat") == "chat"
            ):
                return copy.deepcopy(model)
        for model in models:
            if model.get("enable", True) and str(model.get("model_type") or "chat") == "chat":
                if target:
                    logger.warning(
                        "Model %s not found/disabled; falling back to %s", target, model.get("id")
                    )
                return copy.deepcopy(model)
        raise ProviderError("No enabled chat model configured")

    def get_source_config(self, source_id: str) -> dict[str, Any]:
        for source in self._providers_config().get("sources") or []:
            if source.get("id") == source_id:
                return copy.deepcopy(source)
        raise ProviderError(f"Provider source not found: {source_id}")

    def build_provider(
        self, model_config: dict[str, Any], source_config: dict[str, Any]
    ) -> ChatProvider:
        source_type = source_config.get("type", "openai_compatible")
        if source_type == "mock":
            return MockProvider(source_config=source_config, model_config=model_config)
        if source_type == "openai_compatible":
            return OpenAICompatibleProvider(source_config=source_config, model_config=model_config)
        raise ProviderError(f"Unsupported provider source type: {source_type}")

    def resolve_provider(
        self, model_id: str | None = None, *, any_type: bool = False
    ) -> tuple[ChatProvider, dict[str, Any]]:
        model_config = self.get_model_config(model_id, any_type=any_type)
        source_config = self.get_source_config(str(model_config.get("provider_source_id") or ""))
        if not source_config.get("enable", True):
            raise ProviderError(f"Provider source disabled: {source_config.get('id')}")
        return self.build_provider(model_config, source_config), model_config

    def models_of_type(self, model_type: str) -> list[dict[str, Any]]:
        providers = self._providers_config()
        return [
            copy.deepcopy(model)
            for model in (providers.get("models") or [])
            if model.get("enable", True) and str(model.get("model_type") or "chat") == model_type
        ]

    def has_model_type(self, model_type: str) -> bool:
        return bool(self.models_of_type(model_type))

    def _model_candidates_by_type(
        self, model_type: str, preferred_id: str | None = None
    ) -> list[str]:
        ordered = [str(m.get("id")) for m in self.models_of_type(model_type)]
        ids: list[str] = []
        if preferred_id and preferred_id in ordered:
            ids.append(preferred_id)
        for mid in ordered:
            if mid not in ids:
                ids.append(mid)
        return ids

    async def embed_texts(
        self,
        texts: list[str],
        *,
        model_id: str | None = None,
        trace_id: str | None = None,
    ) -> list[list[float]]:
        trace_id = trace_id or get_current_trace_id()
        errors: list[str] = []
        for candidate in self._model_candidates_by_type("embedding", model_id):
            allowed, entry = self._circuit_allows(candidate)
            if not allowed:
                errors.append(f"{candidate}: circuit open")
                await self._emit_trace(
                    trace_id,
                    "provider_circuit_skip",
                    {
                        "model_id": candidate,
                        "model_type": "embedding",
                        "state": entry["state"],
                        "skipped_count": entry["skipped_count"],
                    },
                )
                continue
            started = time.monotonic()
            try:
                provider, _ = self.resolve_provider(candidate, any_type=True)
                embed = getattr(provider, "embed", None)
                if embed is None:
                    raise ProviderError("当前 Provider 不支持 Embedding")
                vectors = await embed(texts)
                await self._mark_success(
                    candidate,
                    latency_ms=(time.monotonic() - started) * 1000,
                    trace_id=trace_id,
                )
                return vectors
            except Exception as exc:  # noqa: BLE001
                await self._mark_failure(candidate, str(exc), trace_id=trace_id)
                errors.append(f"{candidate}: {exc}")
        raise ProviderError("; ".join(errors) or "未配置可用的 Embedding 模型")

    async def transcribe_audio(
        self,
        data: bytes,
        filename: str = "audio.mp3",
        *,
        model_id: str | None = None,
        language: str | None = None,
        trace_id: str | None = None,
    ) -> str:
        trace_id = trace_id or get_current_trace_id()
        errors: list[str] = []
        for candidate in self._model_candidates_by_type("asr", model_id):
            allowed, entry = self._circuit_allows(candidate)
            if not allowed:
                errors.append(f"{candidate}: circuit open")
                await self._emit_trace(
                    trace_id,
                    "provider_circuit_skip",
                    {
                        "model_id": candidate,
                        "model_type": "asr",
                        "state": entry["state"],
                        "skipped_count": entry["skipped_count"],
                    },
                )
                continue
            started = time.monotonic()
            try:
                provider, _ = self.resolve_provider(candidate, any_type=True)
                transcribe = getattr(provider, "transcribe", None)
                if transcribe is None:
                    raise ProviderError("当前 Provider 不支持 ASR")
                text = await transcribe(data, filename, language=language)
                await self._mark_success(
                    candidate,
                    latency_ms=(time.monotonic() - started) * 1000,
                    trace_id=trace_id,
                )
                return text
            except Exception as exc:  # noqa: BLE001
                await self._mark_failure(candidate, str(exc), trace_id=trace_id)
                errors.append(f"{candidate}: {exc}")
        raise ProviderError("; ".join(errors) or "未配置可用的 ASR 模型")

    async def rerank(
        self,
        query: str,
        documents: list[str],
        *,
        model_id: str | None = None,
        top_n: int | None = None,
        trace_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Rerank documents with an enabled model of type=rerank."""
        trace_id = trace_id or get_current_trace_id()
        if not documents:
            return []
        errors: list[str] = []
        for candidate in self._model_candidates_by_type("rerank", model_id):
            allowed, entry = self._circuit_allows(candidate)
            if not allowed:
                errors.append(f"{candidate}: circuit open")
                await self._emit_trace(
                    trace_id,
                    "provider_circuit_skip",
                    {
                        "model_id": candidate,
                        "model_type": "rerank",
                        "state": entry["state"],
                        "skipped_count": entry["skipped_count"],
                    },
                )
                continue
            started = time.monotonic()
            try:
                provider, _ = self.resolve_provider(candidate, any_type=True)
                rerank = getattr(provider, "rerank", None)
                if rerank is None:
                    raise ProviderError("当前 Provider 不支持 Rerank")
                result = await rerank(query, documents, top_n=top_n)
                await self._mark_success(
                    candidate,
                    latency_ms=(time.monotonic() - started) * 1000,
                    trace_id=trace_id,
                )
                return list(result or [])
            except Exception as exc:  # noqa: BLE001
                await self._mark_failure(candidate, str(exc), trace_id=trace_id)
                errors.append(f"{candidate}: {exc}")
        raise ProviderError("; ".join(errors) or "未配置可用的 Rerank 模型")

    async def generate_images(
        self,
        prompt: str,
        *,
        size: str = "1024x1024",
        n: int = 1,
        model_id: str | None = None,
        trace_id: str | None = None,
    ) -> list[str]:
        """Generate images and return data URLs using an enabled model of type=image."""
        trace_id = trace_id or get_current_trace_id()
        errors: list[str] = []
        for candidate in self._model_candidates_by_type("image", model_id):
            allowed, entry = self._circuit_allows_safe(candidate)
            if not allowed:
                errors.append(f"{candidate}: circuit open")
                continue
            started = time.monotonic()
            try:
                provider, _ = self.resolve_provider(candidate, any_type=True)
                generator = getattr(provider, "generate_image", None)
                if generator is None:
                    raise ProviderError("当前 Provider 不支持图像生成")
                images = await generator(prompt, size=size, n=n)
                await self._mark_success(
                    candidate,
                    latency_ms=(time.monotonic() - started) * 1000,
                    trace_id=trace_id,
                )
                return [
                    "data:image/png;base64," + base64.b64encode(data).decode() for data in images
                ]
            except Exception as exc:  # noqa: BLE001
                await self._mark_failure(candidate, str(exc), trace_id=trace_id)
                errors.append(f"{candidate}: {exc}")
        raise ProviderError(
            "; ".join(errors) or "未配置可用的图像生成模型（请将模型类型设为 image）"
        )

    def _candidate_models(self, model_id: str | None) -> list[str]:
        primary = self.get_model_config(model_id)
        ids = [primary["id"]]
        for model in self.models_of_type("chat"):
            mid = str(model.get("id"))
            if mid not in ids:
                ids.append(mid)
        return ids

    def ensure_default_model(self) -> str:
        """Ensure default_model points to an enabled chat model; pick the first if empty."""
        providers = self._providers_config()
        current = str(providers.get("default_model") or "")
        enabled_chat_ids = [
            str(m.get("id"))
            for m in (providers.get("models") or [])
            if m.get("enable", True)
            and m.get("id")
            and str(m.get("model_type") or "chat") == "chat"
        ]
        virtual_ids = {
            str(item.get("id"))
            for item in (providers.get("virtual_models") or [])
            if isinstance(item, dict) and item.get("id")
        }
        if current in enabled_chat_ids or current in virtual_ids:
            return current
        if not enabled_chat_ids:
            return ""
        selected = enabled_chat_ids[0]
        self.config_manager.update_section("providers", {"default_model": selected})
        logger.info("默认模型未设置或不可用，已自动选择：%s", selected)
        return selected

    async def list_source_models(self, source_id: str) -> list[str]:
        """Fetch model ids from a provider source (used by dashboard model import)."""
        catalog = await self.list_source_models_catalog(source_id)
        return [str(item["id"]) for item in catalog if str(item.get("id") or "").strip()]

    async def _probe_provider(
        self, provider: ChatProvider, *, timeout: float = 10.0
    ) -> dict[str, Any]:
        """Detect model capability by calling real endpoints (never by model name)."""
        started = time.monotonic()
        attempts: dict[str, str] = {}
        order = ("embedding", "asr", "chat", "rerank", "image")
        for candidate in order:
            try:
                async with asyncio.timeout(timeout):
                    if candidate == "embedding":
                        embed = getattr(provider, "embed", None)
                        if embed is None:
                            raise ProviderError("Provider 不支持 /embeddings")
                        vectors = await embed(["ping"])
                        if not isinstance(vectors, list) or not vectors:
                            raise ProviderError("Embedding 返回为空")
                    elif candidate == "asr":
                        transcribe = getattr(provider, "transcribe", None)
                        if transcribe is None:
                            raise ProviderError("Provider 不支持 /audio/transcriptions")
                        await transcribe(_make_test_wav(), "alice_probe.wav")
                    elif candidate == "rerank":
                        rerank = getattr(provider, "rerank", None)
                        if rerank is None:
                            raise ProviderError("Provider 不支持 /rerank")
                        ranked = await rerank("ping", ["pong"])
                        if not isinstance(ranked, list) or not ranked:
                            raise ProviderError("Rerank 返回为空")
                    elif candidate == "image":
                        generator = getattr(provider, "generate_image", None)
                        if generator is None:
                            raise ProviderError("Provider 不支持 /images/generations")
                        images = await generator(
                            "A tiny red circle on a white background",
                            size="1024x1024",
                            n=1,
                        )
                        if not images:
                            raise ProviderError("图像生成返回为空")
                    else:
                        stream = provider.chat_stream(
                            [{"role": "user", "content": "REPLY `PONG` ONLY"}]
                        )
                        try:
                            received = False
                            async for chunk in stream:
                                if chunk.type in {"text", "reasoning", "tool_call", "done"}:
                                    received = True
                                    break
                            if not received:
                                raise ProviderError("Chat 返回为空")
                        finally:
                            aclose = getattr(stream, "aclose", None)
                            if aclose is not None:
                                await aclose()
                return {
                    "model_id": "",
                    "type": candidate,
                    "available": True,
                    "latency_ms": round((time.monotonic() - started) * 1000, 2),
                    "attempts": attempts,
                    "error": "",
                }
            except Exception as exc:  # noqa: BLE001
                attempts[candidate] = str(exc)[:300] or type(exc).__name__
        return {
            "model_id": "",
            "type": "",
            "available": False,
            "latency_ms": round((time.monotonic() - started) * 1000, 2),
            "attempts": attempts,
            "error": "接口探测未发现可用能力（embeddings / audio transcriptions / chat / rerank / image generations 均失败）",
        }

    async def list_models_for_config(self, source_config: dict[str, Any]) -> list[dict[str, Any]]:
        """Fetch model catalog for an ad-hoc or configured source config."""
        if not source_config.get("enable", True):
            raise ProviderError(f"Provider source disabled: {source_config.get('id', '')}")
        provider = self.build_provider({"model": ""}, source_config)
        method = getattr(provider, "list_models_catalog", None)
        if method is not None:
            rows = await method()
            return [row for row in rows if isinstance(row, dict) and row.get("id")]
        models = await provider.list_models()
        return [{"id": str(mid), "type": "", "api_base": "", "api_bases": {}} for mid in models]

    async def list_source_models_catalog(self, source_id: str) -> list[dict[str, Any]]:
        """Return source model ids with optional API-provided metadata."""
        source_config = self.get_source_config(source_id)
        return await self.list_models_for_config(source_config)

    async def probe_source_model_type(
        self,
        source_id: str,
        model_name: str,
        *,
        timeout: float = 10.0,
        model_api_base: str = "",
    ) -> dict[str, Any]:
        """Probe a not-yet-imported model from a provider source via real endpoints."""
        source_config = self.get_source_config(source_id)
        if not source_config.get("enable", True):
            raise ProviderError(f"Provider source disabled: {source_id}")
        model_config: dict[str, Any] = {
            "id": f"{source_id}/{model_name}",
            "provider_source_id": source_id,
            "model": model_name,
            "model_type": "chat",
            "enable": True,
        }
        if model_api_base:
            model_config["api_base"] = model_api_base
        provider = self.build_provider(model_config, source_config)
        result = await self._probe_provider(provider, timeout=timeout)
        result["model_id"] = f"{source_id}/{model_name}"
        return result

    async def probe_model_type(self, model_id: str, *, timeout: float = 10.0) -> dict[str, Any]:
        """Probe an existing configured model via real endpoints."""
        provider, _model_config = self.resolve_provider(model_id, any_type=True)
        result = await self._probe_provider(provider, timeout=timeout)
        result["model_id"] = model_id
        return result

    async def test_model(
        self, model_id: str, timeout: float = 45.0, *, apply_health: bool = False
    ) -> dict[str, Any]:
        """Connectivity test aligned with AstrBot's provider test().

        Sends a minimal real chat request (single attempt) and reports availability.
        """
        result: dict[str, Any] = {
            "id": model_id,
            "model": model_id,
            "type": "chat_completion",
            "name": model_id,
            "status": "unavailable",
            "error": None,
            "latency_ms": None,
        }
        started = time.monotonic()
        try:
            provider, model_config = self.resolve_provider(model_id, any_type=True)
            result["model"] = str(model_config.get("model") or model_id)
            result["type"] = str(
                self.get_source_config(str(model_config.get("provider_source_id") or "")).get(
                    "type", "chat_completion"
                )
            )
            model_type = str(model_config.get("model_type") or "chat")
            if model_type == "embedding":
                async with asyncio.timeout(timeout):
                    await provider.embed(["ping"])
            elif model_type == "asr":
                transcribe = getattr(provider, "transcribe", None)
                if transcribe is None:
                    raise ProviderError("当前 Provider 不支持 ASR 转写")
                async with asyncio.timeout(timeout):
                    await transcribe(_make_test_wav(), "alice_asr_test.wav")
            elif model_type == "rerank":
                rerank = getattr(provider, "rerank", None)
                if rerank is None:
                    raise ProviderError("当前 Provider 不支持 Rerank")
                async with asyncio.timeout(timeout):
                    ranked = await rerank("ping", ["pong"], top_n=1)
                    if not isinstance(ranked, list) or not ranked:
                        raise ProviderError("Rerank 返回为空")
            elif model_type == "image":
                generator = getattr(provider, "generate_image", None)
                if generator is None:
                    raise ProviderError("当前 Provider 不支持图像生成")
                async with asyncio.timeout(timeout):
                    images = await generator(
                        "A tiny red circle on a white background", size="1024x1024", n=1
                    )
                    if not images:
                        raise ProviderError("图像生成返回为空")
            else:
                stream = provider.chat_stream([{"role": "user", "content": "REPLY `PONG` ONLY"}])
                try:
                    async with asyncio.timeout(timeout):
                        async for chunk in stream:
                            if chunk.type == "done":
                                break
                finally:
                    aclose = getattr(stream, "aclose", None)
                    if aclose is not None:
                        await aclose()
            result["status"] = "available"
        except Exception as exc:  # noqa: BLE001
            result["error"] = str(exc) or type(exc).__name__
        result["latency_ms"] = round((time.monotonic() - started) * 1000, 2)
        entry = self._health_entry(model_id)
        entry["last_test_at"] = time.time()
        entry["last_test_ok"] = result["status"] == "available"
        entry["last_test_error"] = str(result.get("error") or "")
        entry["last_test_latency_ms"] = result["latency_ms"]
        if apply_health:
            if result["status"] == "available":
                await self._mark_success(model_id, latency_ms=result["latency_ms"])
            else:
                await self._mark_failure(model_id, str(result.get("error") or "test failed"))
        return result

    async def chat_stream(
        self,
        messages: list[dict[str, Any]],
        *,
        model_id: str | None = None,
        tools: list[dict[str, Any]] | None = None,
        thinking_level: str | None = None,
        trace_id: str | None = None,
    ) -> AsyncIterator[LLMChunk]:
        trace_id = trace_id or get_current_trace_id()
        providers = self._providers_config()
        max_retries = int(providers.get("request_max_retries") or 0)
        errors: list[str] = []
        for candidate in self._candidate_models(model_id):
            allowed, entry = self._circuit_allows(candidate)
            if not allowed:
                errors.append(f"{candidate}: circuit open")
                await self._emit_trace(
                    trace_id,
                    "provider_circuit_skip",
                    {
                        "model_id": candidate,
                        "model_type": "chat",
                        "state": entry["state"],
                        "skipped_count": entry["skipped_count"],
                    },
                )
                continue
            try:
                provider, model_config = self.resolve_provider(candidate)
            except ProviderError as exc:
                await self._mark_failure(candidate, str(exc), trace_id=trace_id)
                errors.append(str(exc))
                continue
            for hook in [*self._before_request_hooks, *self._external_before_hooks]:
                try:
                    outcome = hook(messages, model_config)
                    if hasattr(outcome, "__await__"):
                        outcome = await outcome
                    if isinstance(outcome, list):
                        messages = outcome
                except Exception:
                    logger.exception("Provider before_request hook failed")
            for attempt in range(max_retries + 1):
                emitted = False
                attempt_started = time.monotonic()
                try:
                    call_kwargs: dict[str, Any] = {"tools": tools}
                    if thinking_level and thinking_level != "auto":
                        call_kwargs["thinking_level"] = thinking_level
                    try:
                        stream = provider.chat_stream(messages, **call_kwargs)
                    except TypeError:
                        stream = provider.chat_stream(messages, tools=tools)
                    async for chunk in stream:
                        emitted = True
                        if chunk.type == "usage":
                            chunk.usage = chunk.usage or {}
                        yield chunk
                    await self._mark_success(
                        candidate,
                        latency_ms=(time.monotonic() - attempt_started) * 1000,
                        trace_id=trace_id,
                    )
                    for hook in [*self._after_response_hooks, *self._external_after_hooks]:
                        try:
                            outcome = hook(model_config, None)
                            if hasattr(outcome, "__await__"):
                                await outcome
                        except Exception:
                            logger.exception("Provider after_response hook failed")
                    return
                except ProviderError as exc:
                    await self._mark_failure(candidate, str(exc), trace_id=trace_id)
                    errors.append(f"{candidate}: {exc}")
                    logger.warning("Provider %s attempt %d failed: %s", candidate, attempt + 1, exc)
                    if emitted:
                        raise
                    continue
                except Exception as exc:  # noqa: BLE001
                    await self._mark_failure(candidate, str(exc), trace_id=trace_id)
                    errors.append(f"{candidate}: {exc}")
                    logger.exception("Unexpected provider error for %s", candidate)
                    if emitted:
                        raise ProviderError(str(exc)) from exc
                    continue
        raise ProviderError("; ".join(errors) or "All providers failed")
