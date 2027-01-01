from __future__ import annotations

import asyncio

import pytest

from alice_agent.core.platform.adapters.wecom_ai_bot.sender import StreamSender


@pytest.mark.asyncio
async def test_sender_coalesces_and_final_frame_is_last() -> None:
    frames: list[tuple[str, bool]] = []

    async def send_fn(content: str, finish: bool) -> bool:
        frames.append((content, finish))
        return True

    sender = StreamSender(
        send_fn,
        merge_interval_ms=50,
        finish_retry_attempts=0,
        initial_text="收到",
        stream_id="s1",
    )
    sender.start()
    await asyncio.sleep(0)  # let initial frame start
    sender.update("A")
    sender.update("B")
    sender.update("C")
    assert await sender.finish() is True

    assert frames[0] == ("收到", False)
    # Initial placeholder is replaced once real answer content arrives.
    assert frames[-1] == ("ABC", True)
    assert all("收到" not in content for content, finish in frames if content and content != "收到")
    # Generation updates only mutated state, final text is complete and ordered last.
    assert sender.final_sent is True
    assert all(finish is False for _, finish in frames[:-1])
    assert len(frames) <= 4


@pytest.mark.asyncio
async def test_sender_retries_final_frame() -> None:
    attempts: list[tuple[str, bool]] = []
    fail_until = 2

    async def send_fn(content: str, finish: bool) -> bool:
        attempts.append((content, finish))
        if finish and sum(1 for _, f in attempts if f) <= fail_until:
            raise RuntimeError("ack timeout")
        return True

    sender = StreamSender(
        send_fn,
        merge_interval_ms=20,
        finish_retry_attempts=3,
        stream_id="s2",
        retry_base_delay=0.001,
    )
    sender.update("hello")
    assert await sender.finish() is True
    final_attempts = [f for f in attempts if f[1]]
    assert len(final_attempts) == 3
    assert final_attempts[-1][0] == "hello"
    assert len(sender.errors) == 2


@pytest.mark.asyncio
async def test_sender_does_not_block_update_caller() -> None:
    release = asyncio.Event()

    async def slow_send(content: str, finish: bool) -> bool:
        if not finish:
            await release.wait()
        return True

    sender = StreamSender(
        slow_send,
        merge_interval_ms=10,
        finish_retry_attempts=0,
        initial_text="start",
        stream_id="s3",
    )
    sender.start()
    started = asyncio.get_running_loop().time()
    for _ in range(100):
        sender.update("x")
    assert asyncio.get_running_loop().time() - started < 0.05
    release.set()
    assert await sender.finish() is True
    assert sender.sent_frames[-1][1] is True
