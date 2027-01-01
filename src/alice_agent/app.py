"""Application container and lifecycle."""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

from alice_agent.core.agent.context_store import ensure_bot_context_files
from alice_agent.core.agent.runtime import AgentRuntime
from alice_agent.core.agent.tools.manager import ToolManager
from alice_agent.core.chat.service import ChatService
from alice_agent.core.config.manager import ConfigManager
from alice_agent.core.cron.manager import CronManager
from alice_agent.core.events.bus import EventBus
from alice_agent.core.group import GroupChatContext
from alice_agent.core.knowledge.manager import KnowledgeManager
from alice_agent.core.mcp.manager import McpManager
from alice_agent.core.pipeline.scheduler import PipelineScheduler
from alice_agent.core.pipeline.stages import PipelineContext
from alice_agent.core.platform.base import AdapterContext
from alice_agent.core.platform.manager import PlatformManager
from alice_agent.core.plugins import PluginManager
from alice_agent.core.provider.manager import ProviderManager
from alice_agent.core.safety import ContentSafetyManager
from alice_agent.core.session.store import SessionStore
from alice_agent.core.utils.event_hub import EventHub
from alice_agent.core.utils.logging import setup_logging

logger = logging.getLogger(__name__)


class AliceApp:
    def __init__(
        self,
        root: Path | str | None = None,
        config_path: Path | str | None = None,
        *,
        data_dir: Path | str | None = None,
        initialize_config: bool = True,
    ) -> None:
        self.config_manager = ConfigManager(root=root, config_path=config_path, data_dir=data_dir)
        self.hub = EventHub()
        if initialize_config:
            self.config_manager.ensure_initialized()
        else:
            self.config_manager.load()
        self.store = SessionStore(
            self.config_manager.data_dir / "alice.db",
            hub=self.hub,
            backup_dir=self.config_manager.data_dir / "backups",
        )
        self.provider_manager = ProviderManager(self.config_manager)

        async def _provider_trace(trace_id: str, event: str, data: dict[str, Any]) -> None:
            await self.store.record_trace(trace_id, event, data)

        self.provider_manager.set_trace_recorder(_provider_trace)
        self.mcp_manager = McpManager(self.config_manager)
        self.tool_manager = ToolManager(self.config_manager, mcp_manager=self.mcp_manager)
        self.plugin_manager = PluginManager(
            self.config_manager,
            tool_manager=self.tool_manager,
            provider_manager=self.provider_manager,
        )
        self.tool_manager.plugin_manager = self.plugin_manager
        self.agent_runtime = AgentRuntime(
            self.config_manager,
            self.provider_manager,
            self.store,
            tool_manager=self.tool_manager,
            hub=self.hub,
            workspace=self.config_manager.root,
        )
        self.agent_runtime.plugin_manager = self.plugin_manager
        self.chat_service = ChatService(self)
        self.cron_manager = CronManager(self)
        self.knowledge_manager = KnowledgeManager(
            self.config_manager, self.provider_manager, self.store
        )
        self.agent_runtime.cron_manager = self.cron_manager
        self.agent_runtime.knowledge_manager = self.knowledge_manager
        self.group_context = GroupChatContext(self.config_manager)
        self.safety_manager = ContentSafetyManager(self.config_manager, self.provider_manager)
        self.pipeline_ctx = PipelineContext(
            config_manager=self.config_manager,
            agent_runtime=self.agent_runtime,
            session_store=self.store,
            hub=self.hub,
            group_context=self.group_context,
            safety_manager=self.safety_manager,
        )
        self.scheduler = PipelineScheduler(self.pipeline_ctx)
        self.bus = EventBus(self.scheduler, hub=self.hub, store=self.store)
        self.pipeline_ctx.cancel_session = self.bus.cancel_session
        self.platform_manager = PlatformManager(
            self.config_manager,
            AdapterContext(
                self.config_manager,
                self.bus.publish,
                hub=self.hub,
                session_store=self.store,
                provider_manager=self.provider_manager,
            ),
        )
        self._initialized = False
        self.started_at = time.time()

    async def initialize(self) -> None:
        if self._initialized:
            return
        self.started_at = time.time()
        setup_logging(self.config_manager.get("server.log_level", "INFO"), self.hub)
        await self.store.initialize()
        for bot in self.config_manager.list_bots(masked=False):
            try:
                ensure_bot_context_files(self.config_manager.data_dir, str(bot.get("id") or ""))
            except (OSError, ValueError):
                continue
        # MCP servers connect in the background so a broken MCP endpoint never blocks startup.
        await self.mcp_manager.start(wait=False)
        try:
            await self.plugin_manager.start()
        except Exception as exc:  # noqa: BLE001
            logger.warning("插件加载失败: %s", exc)
        await self.scheduler.initialize()
        await self.provider_manager.start_health_monitor()
        await self.platform_manager.initialize()
        default_model = ""
        try:
            default_model = self.provider_manager.ensure_default_model()
        except Exception as exc:  # noqa: BLE001
            logger.warning("检查默认模型失败: %s", exc)
        if not default_model:
            logger.warning(
                "尚未配置可用的默认模型，请前往 Web「模型与 Provider」页面添加模型并设为默认"
            )
        self.bus.start()
        await self.cron_manager.start()
        self._initialized = True
        logger.info(
            "Alice_Agent 启动完成：%d 个机器人实例，默认模型 %s",
            len(self.platform_manager.adapters),
            default_model or "未配置",
        )

    async def stop(self) -> None:
        if not self._initialized:
            return
        await self.cron_manager.stop()
        await self.chat_service.stop()
        await self.platform_manager.shutdown()
        await self.provider_manager.stop_health_monitor()
        await self.mcp_manager.stop()
        await self.bus.close()
        await self.store.close()
        self._initialized = False

    def dashboard_config(self) -> dict[str, Any]:
        return self.config_manager.get("server", {}) or {}
