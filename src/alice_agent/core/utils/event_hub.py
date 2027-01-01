"""In-process pub/sub hub used to fan out logs, trace and status to SSE clients."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any


class EventHub:
    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._recent_logs: deque[dict[str, Any]] = deque(maxlen=500)
        self._closed = False

    def publish(self, topic: str, data: Any = None) -> None:
        if self._closed:
            return
        event = {"topic": topic, "data": data}
        if topic == "log":
            self._recent_logs.append(data if isinstance(data, dict) else {"message": str(data)})
        for queue in list(self._subscribers):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                # Drop oldest for slow consumers.
                try:
                    queue.get_nowait()
                    queue.put_nowait(event)
                except Exception:
                    pass

    def recent_logs(self) -> list[dict[str, Any]]:
        return list(self._recent_logs)

    def close_streams(self) -> None:
        """Wake and terminate all SSE streams (used during graceful shutdown)."""
        self._closed = True
        for queue in list(self._subscribers):
            try:
                queue.put_nowait({"topic": "shutdown", "data": None})
            except asyncio.QueueFull:
                try:
                    queue.get_nowait()
                    queue.put_nowait({"topic": "shutdown", "data": None})
                except Exception:
                    pass

    @asynccontextmanager
    async def subscribe(self, buffer_size: int = 100):
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=buffer_size)
        self._subscribers.add(queue)
        try:
            yield queue
        finally:
            self._subscribers.discard(queue)

    async def stream(self, heartbeat_seconds: float = 15.0) -> AsyncIterator[dict[str, Any]]:
        async with self.subscribe() as queue:
            while True:
                if self._closed:
                    return
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=heartbeat_seconds)
                except TimeoutError:
                    yield {"topic": "heartbeat", "data": None}
                    continue
                if event.get("topic") == "shutdown":
                    return
                yield event
