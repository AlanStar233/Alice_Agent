"""Async event bus dispatching incoming message events to the pipeline scheduler."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

from alice_agent.core.events.models import AstrMessageEvent

logger = logging.getLogger(__name__)


class EventBus:
    def __init__(self, scheduler: Any, *, hub: Any = None, store: Any = None) -> None:
        self.scheduler = scheduler
        self.hub = hub
        self.store = store
        self.queue: asyncio.Queue[AstrMessageEvent] = asyncio.Queue()
        self._pending: set[asyncio.Task[Any]] = set()
        self._session_tasks: dict[str, set[asyncio.Task[Any]]] = {}
        self._task: asyncio.Task[Any] | None = None
        self._closed = False
        self.router: Callable[[AstrMessageEvent], Any] | None = None

    def publish(self, event: AstrMessageEvent) -> None:
        if self._closed:
            return
        self.queue.put_nowait(event)

    async def dispatch(self) -> None:
        while not self._closed:
            event = await self.queue.get()
            try:
                umo_label = self.scheduler.ctx.config_manager.format_umo_label(
                    event.unified_msg_origin
                )
            except Exception:
                umo_label = event.unified_msg_origin
            logger.info(
                "收到消息 [%s/%s] [%s] %s: %s",
                event.get_platform_name(),
                event.get_platform_id(),
                umo_label,
                event.get_sender_name() or event.get_sender_id(),
                event.message_str[:500],
            )
            scheduler = self.router(event) if self.router else self.scheduler
            if scheduler is None:
                logger.error("No scheduler found for event %s", event.unified_msg_origin)
                continue
            task = asyncio.create_task(scheduler.execute(event))
            self._pending.add(task)
            umo = event.unified_msg_origin
            self._session_tasks.setdefault(umo, set()).add(task)

            def _done(done_task: asyncio.Task[Any], key: str = umo) -> None:
                self._pending.discard(done_task)
                tasks = self._session_tasks.get(key)
                if tasks is not None:
                    tasks.discard(done_task)
                    if not tasks:
                        self._session_tasks.pop(key, None)

            task.add_done_callback(_done)

    async def cancel_session(self, umo: str) -> int:
        """Cancel active turn tasks for a session, excluding the caller task."""
        current = asyncio.current_task()
        tasks = [
            task
            for task in list(self._session_tasks.get(umo, set()))
            if task is not current and not task.done()
        ]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        return len(tasks)

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self.dispatch(), name="event_bus")

    async def close(self) -> None:
        self._closed = True
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
            self._task = None
        for task in list(self._pending):
            task.cancel()
        if self._pending:
            await asyncio.gather(*list(self._pending), return_exceptions=True)
        while not self.queue.empty():
            item = self.queue.get_nowait()
            try:
                if self.store is not None:
                    await self.store.record_trace(
                        item.trace_id, "pipeline_end", {"status": "cancelled"}
                    )
            except Exception:
                pass

    async def wait_idle(self, timeout: float = 5.0) -> None:
        """Wait for queued and pending events to finish (useful for tests)."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while self.queue.qsize() > 0 or self._pending:
            if loop.time() > deadline:
                return
            if self._pending:
                await asyncio.wait(list(self._pending), timeout=0.05)
            else:
                await asyncio.sleep(0.01)
