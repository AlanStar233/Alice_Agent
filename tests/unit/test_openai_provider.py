from __future__ import annotations

import json
import socket
from typing import Any

from aiohttp import web

from alice_agent.core.provider.base import ProviderError
from alice_agent.core.provider.sources.openai_compatible import OpenAICompatibleProvider


def _free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


async def _sse_response(request: web.Request) -> web.StreamResponse:
    payload = await request.json()
    assert request.headers.get("Authorization") == "Bearer test-key"
    assert request.headers.get("X-Custom") == "yes"
    assert payload["model"] == "real-model"
    assert payload.get("custom_flag") == "on"
    assert payload["stream"] is True
    resp = web.StreamResponse(
        status=200,
        headers={"Content-Type": "text/event-stream"},
    )
    await resp.prepare(request)

    async def send(obj: dict[str, Any]) -> None:
        await resp.write(f"data: {json.dumps(obj, ensure_ascii=False)}\n\n".encode())

    await send({"choices": [{"delta": {"reasoning_content": "思考中"}}]})
    await send({"choices": [{"delta": {"content": "你"}}]})
    await send({"choices": [{"delta": {"content": "好"}}]})
    await send(
        {
            "choices": [
                {
                    "delta": {
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "call_1",
                                "function": {"name": "read_file", "arguments": '{"path":'},
                            }
                        ]
                    }
                }
            ]
        }
    )
    await send(
        {
            "choices": [
                {
                    "delta": {
                        "tool_calls": [{"index": 0, "function": {"arguments": ' "AGENTS.md"}'}}]
                    }
                }
            ]
        }
    )
    await send({"choices": [{"delta": {}, "finish_reason": "stop"}]})
    await send({"usage": {"prompt_tokens": 12, "completion_tokens": 5}})
    await resp.write(b"data: [DONE]\n\n")
    await resp.write_eof()
    return resp


async def _json_response(request: web.Request) -> web.Response:
    payload = await request.json()
    assert payload["model"] == "json-model"
    return web.json_response(
        {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": "非流式响应",
                        "tool_calls": [
                            {
                                "id": "call_j",
                                "type": "function",
                                "function": {"name": "list_dir", "arguments": "{}"},
                            }
                        ],
                    },
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 3, "completion_tokens": 2},
        }
    )


async def _models(request: web.Request) -> web.Response:
    assert request.headers.get("Authorization") == "Bearer test-key"
    return web.json_response({"data": [{"id": "real-model"}, {"id": "json-model"}]})


async def _bad_request(request: web.Request) -> web.Response:
    return web.json_response({"error": {"message": "invalid key"}}, status=401)


async def test_openai_provider_streaming_tools_and_models() -> None:
    app = web.Application()
    app.router.add_post("/v1/chat/completions", _sse_response)
    app.router.add_get("/v1/models", _models)
    runner = web.AppRunner(app)
    await runner.setup()
    port = _free_port()
    site = web.TCPSite(runner, "127.0.0.1", port)
    await site.start()
    try:
        provider = OpenAICompatibleProvider(
            source_config={
                "api_base": f"http://127.0.0.1:{port}/v1",
                "api_key": "test-key",
                "headers": {"X-Custom": "yes"},
                "timeout": 10,
            },
            model_config={
                "model": "real-model",
                "custom_extra_body": {"custom_flag": "on"},
            },
        )
        chunks = [
            chunk async for chunk in provider.chat_stream([{"role": "user", "content": "hi"}])
        ]
        text = "".join(c.text for c in chunks if c.type == "text")
        reasoning = "".join(c.text for c in chunks if c.type == "reasoning")
        tool_calls = [c.tool_call for c in chunks if c.type == "tool_call"]
        usage = next(c.usage for c in chunks if c.type == "usage")
        assert text == "你好"
        assert reasoning == "思考中"
        assert tool_calls and tool_calls[0]["function"]["name"] == "read_file"
        assert json.loads(tool_calls[0]["function"]["arguments"]) == {"path": "AGENTS.md"}
        assert usage == {"prompt_tokens": 12, "completion_tokens": 5}
        assert await provider.list_models() == ["real-model", "json-model"]
    finally:
        await runner.cleanup()


async def test_openai_provider_non_stream_json_and_error() -> None:
    app = web.Application()
    app.router.add_post("/v1/chat/completions", _json_response)
    app.router.add_post("/bad/chat/completions", _bad_request)
    runner = web.AppRunner(app)
    await runner.setup()
    port = _free_port()
    site = web.TCPSite(runner, "127.0.0.1", port)
    await site.start()
    try:
        provider = OpenAICompatibleProvider(
            source_config={
                "api_base": f"http://127.0.0.1:{port}/v1",
                "api_key": "k",
                "timeout": 10,
            },
            model_config={"model": "json-model"},
        )
        chunks = [
            chunk async for chunk in provider.chat_stream([{"role": "user", "content": "hi"}])
        ]
        assert any(c.type == "text" and c.text == "非流式响应" for c in chunks)
        assert any(c.type == "tool_call" for c in chunks)

        bad = OpenAICompatibleProvider(
            source_config={
                "api_base": f"http://127.0.0.1:{port}/bad",
                "api_key": "k",
                "timeout": 10,
            },
            model_config={"model": "real-model"},
        )
        try:
            async for _ in bad.chat_stream([{"role": "user", "content": "hi"}]):
                pass
            raise AssertionError("expected ProviderError")
        except ProviderError as exc:
            assert "401" in str(exc) and "invalid key" in str(exc)
    finally:
        await runner.cleanup()
