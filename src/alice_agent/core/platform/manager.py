"""Multi-bot platform manager: adapter lifecycle, status, webhook routing."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from alice_agent.core.platform.adapters import (  # noqa: F401
    MockAdapter,
    TelegramBotAdapter,
    WecomAIBotAdapter,
)
from alice_agent.core.platform.base import AdapterContext, PlatformAdapter
from alice_agent.core.platform.registry import registry

logger = logging.getLogger(__name__)


class PlatformManager:
    def __init__(self, config_manager: Any, context: AdapterContext) -> None:
        self.config_manager = config_manager
        self.context = context
        self.adapters: dict[str, PlatformAdapter] = {}

    async def initialize(self) -> None:
        for bot in self.config_manager.list_bots(masked=False):
            if not bot.get("enable", True):
                continue
            try:
                await self._create_and_start(bot)
            except Exception as exc:  # noqa: BLE001
                logger.error("Failed to start bot %s: %s", bot.get("id"), exc)

    async def _create_and_start(self, bot: dict[str, Any]) -> PlatformAdapter:
        adapter = registry.create(bot, self.context)
        self.adapters[adapter.bot_id] = adapter
        try:
            await asyncio.wait_for(adapter.start(), timeout=15)
        except Exception as exc:  # noqa: BLE001
            adapter.set_status("error", last_error=str(exc))
            logger.error("Adapter start failed for %s: %s", adapter.bot_id, exc)
            raise
        return adapter

    async def start_bot(self, bot_id: str) -> None:
        existing = self.adapters.get(bot_id)
        if existing is not None and existing.status().state in {"connected", "connecting"}:
            return
        if bot_id in self.adapters:
            await self.stop_bot(bot_id)
        bot = self.config_manager.get_bot(bot_id, masked=False)
        if bot is None:
            raise KeyError(f"Bot not found: {bot_id}")
        await self._create_and_start(bot)

    async def stop_bot(self, bot_id: str) -> None:
        adapter = self.adapters.pop(bot_id, None)
        if adapter is None:
            return
        try:
            await adapter.stop()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to stop bot %s: %s", bot_id, exc)

    async def remove_bot(self, bot_id: str) -> None:
        await self.stop_bot(bot_id)
        self.config_manager.delete_bot(bot_id)

    async def reload_bot(self, bot_id: str) -> None:
        bot = self.config_manager.get_bot(bot_id, masked=False)
        if bot is None:
            await self.stop_bot(bot_id)
            return
        await self.start_bot(bot_id)

    async def shutdown(self) -> None:
        for bot_id in list(self.adapters.keys()):
            await self.stop_bot(bot_id)

    def get_adapter(self, bot_id: str) -> PlatformAdapter | None:
        return self.adapters.get(bot_id)

    def find_webhook_adapter(self, key: str) -> PlatformAdapter | None:
        for adapter in self.adapters.values():
            matcher = getattr(adapter, "matches_webhook_key", None)
            if matcher and matcher(key):
                return adapter
        return None

    def list_status(self) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for bot in self.config_manager.list_bots(masked=True):
            adapter = self.adapters.get(bot["id"])
            status = (
                adapter.status().to_dict()
                if adapter
                else {"state": "stopped", "detail": "", "last_error": "", "started_at": None}
            )
            meta = registry.get(bot.get("type", ""))
            result.append(
                {
                    **bot,
                    "status": status,
                    "adapter_meta": meta.meta if meta else {},
                }
            )
        return result
