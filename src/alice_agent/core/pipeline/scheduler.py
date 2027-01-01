"""Sequential pipeline scheduler (M0; onion-model stages can be added later)."""

from __future__ import annotations

import asyncio
import inspect
import logging
import time

from alice_agent.core.pipeline.stages import (
    CommandStage,
    ContentSafetyStage,
    GroupChatPolicyStage,
    GroupContextStage,
    PipelineContext,
    ProcessStage,
    ProfileRouteStage,
    RateLimitStage,
    RespondStage,
    Stage,
    WakingCheckStage,
    WhitelistCheckStage,
)

from ..events.models import AstrMessageEvent

logger = logging.getLogger(__name__)


class PipelineScheduler:
    def __init__(self, ctx: PipelineContext) -> None:
        self.ctx = ctx
        self.stages: list[Stage] = []

    async def initialize(self) -> None:
        stage_instances: list[Stage] = [
            WakingCheckStage(),
            WhitelistCheckStage(),
            RateLimitStage(),
            ProfileRouteStage(),
            CommandStage(),
            ContentSafetyStage(),
            GroupContextStage(),
            GroupChatPolicyStage(),
            ProcessStage(),
            RespondStage(),
        ]
        for stage in stage_instances:
            await stage.initialize(self.ctx)
            self.stages.append(stage)

    async def execute(self, event: AstrMessageEvent) -> None:
        started = time.monotonic()
        status = "completed"
        try:
            for stage in self.stages:
                result = stage.process(event)
                if inspect.isasyncgen(result):
                    async for _ in result:
                        pass
                else:
                    await result
                if event.is_stopped():
                    status = "completed" if event.get_extra("command_handled") else "stopped"
                    break
        except asyncio.CancelledError:
            status = "cancelled"
            logger.info("Pipeline cancelled for trace %s", event.trace_id)
            try:
                await self.ctx.session_store.record_trace(
                    event.trace_id, "pipeline_cancelled", {"umo": event.unified_msg_origin}
                )
            except Exception:
                pass
            try:
                await event.adapter.stop_streaming(event)
            except Exception:
                logger.exception("Failed to stop stream for cancelled event")
        except Exception as exc:  # noqa: BLE001
            status = "error"
            logger.exception("Pipeline execution failed for trace %s", event.trace_id)
            try:
                await self.ctx.session_store.record_trace(
                    event.trace_id, "pipeline_error", {"error": str(exc)}
                )
            except Exception:
                pass
        finally:
            try:
                await self.ctx.session_store.record_trace(
                    event.trace_id,
                    "pipeline_end",
                    {
                        "status": status,
                        "duration_ms": round((time.monotonic() - started) * 1000, 2),
                    },
                )
            except Exception:
                pass
