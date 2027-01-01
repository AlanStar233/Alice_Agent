"""OpenAI-compatible chat completions provider (SSE streaming)."""

from __future__ import annotations

import base64
import json
from collections.abc import AsyncIterator
from typing import Any

import aiohttp

from ..base import ChatProvider, LLMChunk, ProviderError


class OpenAICompatibleProvider(ChatProvider):
    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
        custom = self.source_config.get("headers") or self.source_config.get("custom_headers") or {}
        headers.update({str(k): str(v) for k, v in custom.items()})
        api_key = str(self.source_config.get("api_key") or "")
        if api_key and "authorization" not in {k.lower() for k in headers}:
            headers["Authorization"] = f"Bearer {api_key}"
        return headers

    def _base_url(self) -> str:
        return str(
            self.model_config.get("api_base") or self.source_config.get("api_base") or ""
        ).rstrip("/")

    def _url(self, path: str) -> str:
        base = self._base_url()
        if not base:
            raise ProviderError("Provider api_base is empty")
        target = path.lstrip("/")
        if base.endswith(f"/{target}"):
            return base
        return f"{base}/{target}"

    def _build_payload(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
        thinking_level: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model_config.get("model"),
            "messages": messages,
            "stream": True,
        }
        if self.source_config.get("stream_options"):
            payload["stream_options"] = {"include_usage": True}
        if tools:
            payload["tools"] = tools
        extra_body = self.model_config.get("custom_extra_body") or {}
        if isinstance(extra_body, dict):
            payload.update(extra_body)
        level = thinking_level or self.model_config.get("thinking_level")
        if level and level != "auto" and "reasoning_effort" not in payload:
            payload["reasoning_effort"] = level
        return payload

    async def chat_stream(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        thinking_level: str | None = None,
    ) -> AsyncIterator[LLMChunk]:
        payload = self._build_payload(messages, tools, thinking_level)
        timeout = aiohttp.ClientTimeout(total=self.timeout)
        tool_calls_acc: dict[int, dict[str, Any]] = {}
        prompt_tokens: int | None = None
        completion_tokens: int | None = None
        async with aiohttp.ClientSession(timeout=timeout) as session:
            try:
                async with session.post(
                    self._url("chat/completions"),
                    headers=self._headers(),
                    json=payload,
                ) as response:
                    if response.status != 200:
                        body = await response.text()
                        raise ProviderError(f"Provider HTTP {response.status}: {body[:500]}")
                    content_type = response.headers.get("Content-Type", "")
                    if (
                        "application/json" in content_type
                        and "text/event-stream" not in content_type
                    ):
                        # Some gateways answer with a non-streaming JSON body even when
                        # stream=true is requested; accept it as a single response.
                        data = await response.json(content_type=None)
                        async for chunk in _chunks_from_completion(data):
                            yield chunk
                        return
                    async for raw_line in response.content:
                        line = raw_line.decode("utf-8", errors="ignore").strip()
                        if not line or not line.startswith("data:"):
                            continue
                        data_str = line[5:].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            obj = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue
                        if obj.get("error"):
                            err = obj["error"]
                            message = err.get("message") if isinstance(err, dict) else str(err)
                            raise ProviderError(f"Provider stream error: {message}")
                        if obj.get("usage"):
                            usage = obj["usage"]
                            prompt_tokens = usage.get("prompt_tokens", prompt_tokens)
                            completion_tokens = usage.get("completion_tokens", completion_tokens)
                        choices = obj.get("choices") or []
                        if not choices:
                            continue
                        choice = choices[0]
                        delta = choice.get("delta") or {}
                        reasoning = delta.get("reasoning_content") or delta.get("reasoning")
                        if isinstance(reasoning, str) and reasoning:
                            yield LLMChunk(type="reasoning", text=reasoning)
                        content = delta.get("content")
                        text = _content_text(content)
                        if text:
                            yield LLMChunk(type="text", text=text)
                        for tc in delta.get("tool_calls") or []:
                            self._accumulate_tool_call(tool_calls_acc, tc)
                        if choice.get("finish_reason"):
                            yield LLMChunk(type="done", finish_reason=choice["finish_reason"])
            except TimeoutError as exc:
                raise ProviderError(f"Provider timeout after {self.timeout}s") from exc
            except aiohttp.ClientError as exc:
                raise ProviderError(f"Provider connection error: {exc}") from exc

        for _, call in sorted(tool_calls_acc.items()):
            yield LLMChunk(type="tool_call", tool_call=call)
        if prompt_tokens is not None or completion_tokens is not None:
            yield LLMChunk(
                type="usage",
                usage={
                    "prompt_tokens": prompt_tokens or 0,
                    "completion_tokens": completion_tokens or 0,
                },
            )

    @staticmethod
    def _accumulate_tool_call(acc: dict[int, dict[str, Any]], tc: dict[str, Any]) -> None:
        index = int(tc.get("index", 0))
        item = acc.setdefault(
            index,
            {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
        )
        if tc.get("id"):
            item["id"] = tc["id"]
        function = tc.get("function") or {}
        if function.get("name"):
            item["function"]["name"] += function["name"]
        if function.get("arguments"):
            if isinstance(function["arguments"], str):
                item["function"]["arguments"] += function["arguments"]
            else:
                item["function"]["arguments"] += json.dumps(
                    function["arguments"], ensure_ascii=False
                )

    async def embed(self, texts: list[str]) -> list[list[float]]:
        timeout = aiohttp.ClientTimeout(total=self.timeout)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(
                self._url("embeddings"),
                headers=self._headers(),
                json={"model": self.model_config.get("model"), "input": texts},
            ) as response:
                if response.status != 200:
                    body = await response.text()
                    raise ProviderError(f"Provider HTTP {response.status}: {body[:500]}")
                data = await response.json(content_type=None)
        rows = sorted(data.get("data") or [], key=lambda item: int(item.get("index") or 0))
        vectors = [list(map(float, row.get("embedding") or [])) for row in rows]
        if len(vectors) != len(texts):
            raise ProviderError(f"Embedding 返回数量不匹配: {len(vectors)} != {len(texts)}")
        return vectors

    async def transcribe(self, data: bytes, filename: str, *, language: str | None = None) -> str:
        timeout = aiohttp.ClientTimeout(total=self.timeout)
        headers = {k: v for k, v in self._headers().items() if k.lower() != "content-type"}
        form = aiohttp.FormData()
        form.add_field("model", str(self.model_config.get("model") or ""))
        form.add_field("file", data, filename=filename or "audio.mp3")
        if language:
            form.add_field("language", language)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(
                self._url("audio/transcriptions"), headers=headers, data=form
            ) as response:
                if response.status != 200:
                    body = await response.text()
                    raise ProviderError(f"ASR HTTP {response.status}: {body[:500]}")
                result = await response.json(content_type=None)
        if isinstance(result, dict):
            return str(result.get("text") or "")
        return str(result)

    async def generate_image(
        self, prompt: str, *, size: str = "1024x1024", n: int = 1
    ) -> list[bytes]:
        timeout = aiohttp.ClientTimeout(total=max(self.timeout, 120))
        payload: dict[str, Any] = {
            "model": self.model_config.get("model"),
            "prompt": prompt,
            "n": max(1, min(int(n or 1), 4)),
            "size": size,
        }
        extra = self.model_config.get("custom_extra_body")
        if isinstance(extra, dict):
            payload.update(extra)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(
                self._url("images/generations"), headers=self._headers(), json=payload
            ) as response:
                if response.status != 200:
                    body = await response.text()
                    raise ProviderError(f"Image HTTP {response.status}: {body[:500]}")
                data = await response.json(content_type=None)
            images: list[bytes] = []
            for item in data.get("data") or []:
                if not isinstance(item, dict):
                    continue
                if item.get("b64_json"):
                    images.append(base64.b64decode(str(item["b64_json"])))
                elif item.get("url"):
                    async with session.get(str(item["url"])) as image_resp:
                        if image_resp.status != 200:
                            continue
                        images.append(await image_resp.read())
            if not images:
                raise ProviderError("图像生成接口未返回图片")
            return images

    async def rerank(
        self,
        query: str,
        documents: list[str],
        *,
        top_n: int | None = None,
    ) -> list[dict[str, Any]]:
        if not documents:
            return []
        timeout = aiohttp.ClientTimeout(total=self.timeout)
        payload: dict[str, Any] = {
            "model": self.model_config.get("model"),
            "query": query,
            "documents": documents,
        }
        payload["top_n"] = max(1, min(int(top_n or len(documents)), len(documents)))
        extra = self.model_config.get("custom_extra_body")
        if isinstance(extra, dict):
            payload.update(extra)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(
                self._url("rerank"), headers=self._headers(), json=payload
            ) as response:
                if response.status != 200:
                    body = await response.text()
                    raise ProviderError(f"Rerank HTTP {response.status}: {body[:500]}")
                data = await response.json(content_type=None)
        rows = data.get("results")
        if not isinstance(rows, list):
            rows = data.get("data") if isinstance(data.get("data"), list) else []
        parsed: list[dict[str, Any]] = []
        for row in rows:
            if not isinstance(row, dict) or row.get("index") is None:
                continue
            score = row.get("relevance_score", row.get("score", 0.0))
            try:
                score_value = float(score)
            except (TypeError, ValueError):
                score_value = 0.0
            parsed.append(
                {
                    "index": int(row.get("index")),
                    "relevance_score": score_value,
                }
            )
        if not parsed or len(parsed) > len(documents):
            raise ProviderError("Rerank 返回格式无效")
        parsed.sort(key=lambda item: item["relevance_score"], reverse=True)
        return parsed

    async def list_models_catalog(self) -> list[dict[str, Any]]:
        """Fetch model ids plus any capability/endpoint metadata exposed by /models."""
        timeout = aiohttp.ClientTimeout(total=min(self.timeout, 15))
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(self._url("models"), headers=self._headers()) as response:
                if response.status != 200:
                    body = await response.text()
                    raise ProviderError(f"HTTP {response.status}: {body[:300]}")
                data = await response.json(content_type=None)
        rows: list[dict[str, Any]] = []
        for item in data.get("data", []) or []:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            model_type = _metadata_model_type(item)
            api_bases = _metadata_api_bases(item)
            rows.append(
                {
                    "id": str(item["id"]),
                    "type": model_type,
                    "api_base": api_bases.get(model_type, ""),
                    "api_bases": api_bases,
                }
            )
        return rows

    async def list_models(self) -> list[str]:
        return [item["id"] for item in await self.list_models_catalog()]


def _normalize_metadata_type(value: Any) -> str:
    raw = str(value or "").strip().lower().replace("_", "-")
    if raw in {"embedding", "embeddings", "embed"}:
        return "embedding"
    if raw in {
        "asr",
        "audio-transcription",
        "audio-transcriptions",
        "speech-to-text",
        "transcribe",
        "transcription",
    }:
        return "asr"
    if raw in {"chat", "chat-completions", "chat-completion", "language", "llm"}:
        return "chat"
    if raw in {"rerank", "re-rank", "reranker", "reranking"}:
        return "rerank"
    if raw in {"image", "images", "image-generation", "text-to-image", "image_generation"}:
        return "image"
    return ""


def _metadata_model_type(item: dict[str, Any]) -> str:
    for key in ("type", "model_type", "task", "recommended_api"):
        normalized = _normalize_metadata_type(item.get(key))
        if normalized:
            return normalized
    modalities = item.get("modalities")
    if isinstance(modalities, dict):
        outputs = [str(v).lower() for v in (modalities.get("output") or [])]
        if "embedding" in outputs:
            return "embedding"
        if "audio" in outputs and "text" in outputs:
            return "chat"
    api = item.get("api")
    if isinstance(api, dict):
        keys = {str(key).lower() for key in api}
        if any("embedding" in key for key in keys):
            return "embedding"
        if any(key in {"chat-completions", "chat_completions"} for key in keys):
            return "chat"
        if any("transcription" in key or "audio" in key for key in keys):
            return "asr"
    return ""


def _metadata_api_bases(item: dict[str, Any]) -> dict[str, str]:
    result: dict[str, str] = {}
    api = item.get("api")
    if not isinstance(api, dict):
        return result
    for raw_key, entry in api.items():
        key = str(raw_key or "").strip().lower()
        if not isinstance(entry, dict):
            continue
        base = str(entry.get("base_url") or entry.get("api_base") or "").strip()
        if not base:
            continue
        if "embedding" in key:
            result.setdefault("embedding", base)
        elif "transcription" in key or "audio" in key:
            result.setdefault("asr", base)
        elif "chat" in key or "completion" in key or "responses" in key:
            result.setdefault("chat", base)
    return result


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict):
                parts.append(str(item.get("text") or ""))
            elif isinstance(item, str):
                parts.append(item)
        return "".join(parts)
    return ""


async def _chunks_from_completion(data: dict[str, Any]) -> AsyncIterator[LLMChunk]:
    choices = data.get("choices") or []
    if choices:
        message = choices[0].get("message") or {}
        reasoning = message.get("reasoning_content") or message.get("reasoning")
        if isinstance(reasoning, str) and reasoning:
            yield LLMChunk(type="reasoning", text=reasoning)
        text = _content_text(message.get("content"))
        if text:
            yield LLMChunk(type="text", text=text)
        for idx, tc in enumerate(message.get("tool_calls") or []):
            function = tc.get("function") or {}
            arguments = function.get("arguments") or ""
            if not isinstance(arguments, str):
                arguments = json.dumps(arguments, ensure_ascii=False)
            yield LLMChunk(
                type="tool_call",
                tool_call={
                    "id": str(tc.get("id") or f"call_{idx}"),
                    "type": "function",
                    "function": {
                        "name": str(function.get("name") or ""),
                        "arguments": arguments,
                    },
                },
            )
        if choices[0].get("finish_reason"):
            yield LLMChunk(type="done", finish_reason=choices[0]["finish_reason"])
    usage = data.get("usage")
    if usage:
        yield LLMChunk(
            type="usage",
            usage={
                "prompt_tokens": int(usage.get("prompt_tokens") or 0),
                "completion_tokens": int(usage.get("completion_tokens") or 0),
            },
        )
