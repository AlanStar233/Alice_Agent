"""Coalescing stream sender: generation updates state, background task delivers frames."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

logger = logging.getLogger(__name__)

SendFn = Callable[[str, bool], Awaitable[Any]]


class StreamSender:
    """Per-stream sender that never blocks the generation loop.

    ``update`` only mutates the latest cumulative answer text and signals the
    sender. The background task coalesces text and sends at most one frame per
    ``merge_interval`` window, then a final ``finish=True`` frame with retries.

    ``initial_text`` is a placeholder shown before any answer/progress exists;
    as soon as real content arrives it replaces the placeholder (WeCom stream
    frames carry full cumulative content and replace the previous rendering).
    """

    def __init__(
        self,
        send_fn: SendFn,
        *,
        merge_interval_ms: int = 300,
        finish_retry_attempts: int = 3,
        initial_text: str = "",
        stream_id: str = "",
        retry_base_delay: float = 0.2,
    ) -> None:
        self.send_fn = send_fn
        self.merge_interval = max(0.01, merge_interval_ms / 1000.0)
        self.finish_retry_attempts = max(0, int(finish_retry_attempts))
        self.stream_id = stream_id
        self.retry_base_delay = retry_base_delay

        self.initial_text = initial_text
        self.latest_text = ""
        self._initial_pending = bool(initial_text)
        self.last_sent_text: str | None = None
        self.sent_frames: list[tuple[str, bool]] = []
        self._dirty = asyncio.Event()
        self._finished = False
        self._task: asyncio.Task[Any] | None = None
        self._last_send_at = 0.0
        self.errors: list[str] = []
        self.frame_ack_ms: list[float] = []
        self.final_sent = False

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name=f"stream_sender_{self.stream_id}")

    def update(self, text: str) -> None:
        if not text:
            return
        self.latest_text += text
        self._dirty.set()

    def set_text(self, text: str) -> None:
        """Replace the current latest content (used for progress/clearing)."""
        self.latest_text = text
        self._dirty.set()

    async def finish(self, final_text: str | None = None) -> bool:
        if final_text is not None:
            self.latest_text = final_text
        self._finished = True
        self._dirty.set()
        if self._task is None:
            self.start()
        assert self._task is not None
        try:
            await self._task
        except Exception as exc:  # noqa: BLE001
            logger.exception("Stream sender task failed: %s", exc)
            return False
        return self.final_sent

    def _snapshot(self) -> str:
        if self.latest_text:
            return self.latest_text
        return self.initial_text

    async def _run(self) -> None:
        loop = asyncio.get_running_loop()
        # Initial placeholder must be the first frame, even if answer/progress
        # content arrived before this task got scheduled.
        if self._initial_pending:
            self._initial_pending = False
            await self._send(self.initial_text, False, retries=0)
            self._last_send_at = loop.time()
        while True:
            await self._dirty.wait()
            self._dirty.clear()
            if self._finished:
                break
            remaining = self.merge_interval - (loop.time() - self._last_send_at)
            if remaining > 0:
                await asyncio.sleep(remaining)
                if self._finished:
                    break
            snapshot = self._snapshot()
            if snapshot == self.last_sent_text:
                continue
            await self._send(snapshot, False, retries=0)
            self._last_send_at = loop.time()
        final_text = self._snapshot()
        await self._send(final_text, True, retries=self.finish_retry_attempts)

    async def _send(self, content: str, finish: bool, *, retries: int) -> bool:
        attempts = retries + 1
        for attempt in range(attempts):
            started = time.monotonic()
            try:
                result = await self.send_fn(content, finish)
                if result is False:
                    raise RuntimeError("send_fn returned False")
                elapsed_ms = (time.monotonic() - started) * 1000
                self.frame_ack_ms.append(elapsed_ms)
                self.sent_frames.append((content, finish))
                self.last_sent_text = content
                if finish:
                    self.final_sent = True
                return True
            except Exception as exc:  # noqa: BLE001
                self.errors.append(f"{'final' if finish else 'frame'}: {exc}")
                logger.warning(
                    "WeCom stream send failed (finish=%s, attempt=%d/%d): %s",
                    finish,
                    attempt + 1,
                    attempts,
                    exc,
                )
                if attempt + 1 < attempts:
                    await asyncio.sleep(self.retry_base_delay * (2**attempt))
        return False
