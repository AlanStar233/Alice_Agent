"""Lightweight cron / interval / one-shot scheduler for proactive Agent tasks."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta
from datetime import time as dt_time
from typing import Any

from alice_agent.core.events.models import (
    File,
    Image,
    MessageChain,
    Plain,
    TemplateCard,
)

logger = logging.getLogger(__name__)


def _parse_field(
    expr: str, minimum: int, maximum: int, *, names: dict[str, int] | None = None
) -> set[int]:
    values: set[int] = set()
    for part in str(expr or "").split(","):
        part = part.strip()
        if not part:
            raise ValueError("cron 表达式字段不能为空")
        base, step = (part.split("/", 1) + ["1"])[:2] if "/" in part else (part, "1")
        try:
            step_num = int(step)
        except ValueError as exc:
            raise ValueError(f"无效的步长: {step}") from exc
        if step_num <= 0:
            raise ValueError("cron 步长必须大于 0")

        def _token_value(token: str) -> int:
            clean = str(token).strip().lower()
            if names and clean in names:
                return names[clean]
            try:
                return int(clean)
            except ValueError as exc:
                raise ValueError(f"无效的 cron 值: {token}") from exc

        if base == "*":
            start, end = minimum, maximum
        elif "-" in base:
            left, right = base.split("-", 1)
            start, end = _token_value(left), _token_value(right)
        else:
            start = end = _token_value(base)
        if start < minimum or end > maximum or start > end:
            raise ValueError(f"cron 值超出范围: {base} ({minimum}-{maximum})")
        values.update(range(start, end + 1, step_num))
    return values


def validate_cron_expr(expr: str) -> tuple[set[int], set[int], set[int], set[int], set[int]]:
    fields = str(expr or "").strip().split()
    if len(fields) != 5:
        raise ValueError("cron 表达式需要 5 个字段：分 时 日 月 周")
    minute = _parse_field(fields[0], 0, 59)
    hour = _parse_field(fields[1], 0, 23)
    day = _parse_field(fields[2], 1, 31)
    month = _parse_field(fields[3], 1, 12)
    dow_names = {"sun": 0, "mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6}
    weekday_raw = _parse_field(fields[4], 0, 7, names=dow_names)
    weekday = {0 if value == 7 else value for value in weekday_raw}
    if not (minute and hour and day and month and weekday):
        raise ValueError("cron 表达式没有有效时间")
    return minute, hour, day, month, weekday


def next_cron_time(expr: str, after: datetime | None = None) -> datetime:
    minute, hour, day, month, weekday = validate_cron_expr(expr)
    base = (after or datetime.now().astimezone()).replace(second=0, microsecond=0)
    base = base + timedelta(minutes=1)
    day_all = "*" in expr.split()[2]
    dow_all = "*" in expr.split()[4]
    tz = base.tzinfo
    for offset in range(0, 366 * 5):
        candidate_date = base.date() + timedelta(days=offset)
        if candidate_date.month not in month:
            continue
        dom_ok = candidate_date.day in day
        cron_dow = (candidate_date.weekday() + 1) % 7
        dow_ok = cron_dow in weekday
        if day_all and dow_all:
            day_ok = True
        elif day_all:
            day_ok = dow_ok
        elif dow_all:
            day_ok = dom_ok
        else:
            day_ok = dom_ok or dow_ok
        if not day_ok:
            continue
        for h in sorted(hour):
            for m in sorted(minute):
                candidate = datetime.combine(candidate_date, dt_time(h, m), tzinfo=tz)
                if candidate >= base:
                    return candidate
    raise ValueError("cron 表达式在未来 5 年内没有触发时间")


def next_run_timestamp(job: dict[str, Any], after: float | None = None) -> float | None:
    now = time.time() if after is None else float(after)
    schedule_type = str(job.get("schedule_type") or "cron")
    if schedule_type == "interval":
        interval = int(job.get("interval_seconds") or 0)
        if interval <= 0:
            raise ValueError("间隔秒数必须大于 0")
        return now + interval
    if schedule_type == "once":
        run_at = job.get("run_at")
        if not run_at:
            raise ValueError("定时执行时间不能为空")
        return float(run_at)
    if schedule_type == "cron":
        expr = str(job.get("cron_expr") or "").strip()
        after_dt = datetime.fromtimestamp(now).astimezone()
        next_dt = next_cron_time(expr, after_dt)
        return next_dt.timestamp()
    raise ValueError(f"不支持的调度类型: {schedule_type}")


def normalize_cron_job_payload(
    body: dict[str, Any], existing: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Validate and normalize a cron job payload; raises ValueError on invalid input."""
    merged = dict(existing or {})
    merged.update({k: v for k, v in body.items() if v is not None})
    name = str(merged.get("name") or "").strip()
    schedule_type = str(merged.get("schedule_type") or "cron").strip().lower()
    target_umo = str(merged.get("target_umo") or "").strip()
    prompt = str(merged.get("prompt") or "").strip()
    if not name:
        raise ValueError("任务名称不能为空")
    if schedule_type not in {"cron", "interval", "once"}:
        raise ValueError("schedule_type 仅支持 cron / interval / once")
    parts = target_umo.split(":", 3)
    if len(parts) < 4 or not all(parts[:3]):
        raise ValueError("target_umo 格式应为 platform:adapter_id:type:session_id")
    if not prompt:
        raise ValueError("任务提示词不能为空")
    if schedule_type == "cron":
        cron_expr = str(merged.get("cron_expr") or "").strip()
        validate_cron_expr(cron_expr)
        interval_seconds = 0
        run_at = None
    elif schedule_type == "interval":
        cron_expr = ""
        interval_seconds = int(merged.get("interval_seconds") or 0)
        if interval_seconds < 5:
            raise ValueError("间隔秒数不能小于 5")
        run_at = None
    else:
        cron_expr = ""
        interval_seconds = 0
        run_at = merged.get("run_at")
        if not run_at:
            raise ValueError("一次性任务需要 run_at 时间戳或 delay_seconds")
        if isinstance(run_at, str):
            text = run_at.strip()
            try:
                run_at = float(text)
            except ValueError:
                try:
                    run_at = datetime.fromisoformat(text).timestamp()
                except ValueError:
                    raise ValueError("run_at 需要是 Unix 时间戳或 ISO 8601 时间")
        run_at = float(run_at)
    enabled = bool(merged.get("enabled", True))
    clean = {
        "name": name,
        "schedule_type": schedule_type,
        "cron_expr": cron_expr,
        "interval_seconds": interval_seconds,
        "run_at": run_at,
        "target_umo": target_umo,
        "prompt": prompt,
        "enabled": enabled,
    }
    if enabled:
        clean["next_run_at"] = next_run_timestamp(clean, after=time.time())
    else:
        clean["next_run_at"] = None
    return clean


class CronManager:
    def __init__(self, alice_app: Any) -> None:
        self.app = alice_app
        self._task: asyncio.Task[Any] | None = None
        self._running: set[str] = set()
        self._stopped = False

    async def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stopped = False
        self._task = asyncio.create_task(self._loop(), name="cron_manager")

    async def stop(self) -> None:
        self._stopped = True
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass

    async def _loop(self) -> None:
        while not self._stopped:
            try:
                due = await self.app.store.list_due_cron_jobs(time.time())
                for job in due:
                    job_id = str(job.get("id") or "")
                    if not job_id or job_id in self._running:
                        continue
                    self._running.add(job_id)

                    async def run_one(item: dict[str, Any] = job) -> None:
                        try:
                            await self.execute_job(item)
                        finally:
                            self._running.discard(str(item.get("id") or ""))

                    asyncio.create_task(run_one())
            except Exception:  # noqa: BLE001
                logger.exception("Cron scheduler loop error")
            await asyncio.sleep(5)

    async def run_job_now(self, job_id: str) -> dict[str, Any]:
        job = await self.app.store.get_cron_job(job_id)
        if job is None:
            raise KeyError(job_id)
        if job_id in self._running:
            return {"ok": False, "error": "任务正在执行中"}
        self._running.add(job_id)
        try:
            return await self.execute_job(job, manual=True)
        finally:
            self._running.discard(job_id)

    async def execute_job(self, job: dict[str, Any], *, manual: bool = False) -> dict[str, Any]:
        job_id = str(job.get("id") or "")
        target_umo = str(job.get("target_umo") or "").strip()
        prompt = str(job.get("prompt") or "").strip()
        name = str(job.get("name") or job_id)
        started = time.time()
        reply_text = ""
        trace_id = ""
        session_id = ""
        attachments: dict[str, list[Any]] = {"images": [], "files": [], "cards": []}
        error = ""
        ok = True
        try:
            if not target_umo:
                raise ValueError("目标会话 UMO 不能为空")
            if not prompt:
                raise ValueError("任务提示词不能为空")
            async for event in self.app.chat_service.stream_turn(
                prompt,
                umo=target_umo,
                sender_id="cron",
                sender_name=f"定时任务·{name}",
                platform="cron",
                adapter_id="cron",
                is_admin=False,
            ):
                if event.get("type") == "start":
                    trace_id = str(event.get("trace_id") or "")
                    session_id = str(event.get("session_id") or "")
                elif event.get("type") == "done":
                    reply_text = str(event.get("text") or "")
                    attachments = event.get("attachments") or attachments
                    if event.get("error"):
                        error = str(event.get("error"))
            parts = target_umo.split(":", 3)
            if len(parts) < 4:
                raise ValueError("目标 UMO 格式应为 platform:adapter_id:type:session_id")
            platform, adapter_id, _session_type, target_session = parts
            adapter = self.app.platform_manager.get_adapter(adapter_id)
            if adapter is None:
                raise ValueError(f"目标机器人未运行: {adapter_id}")
            chain_components: list[Any] = []
            if reply_text:
                chain_components.append(Plain(text=reply_text))
            for raw in attachments.get("images") or []:
                try:
                    chain_components.append(Image(**raw))
                except Exception:  # noqa: BLE001
                    continue
            for raw in attachments.get("files") or []:
                try:
                    chain_components.append(File(**raw))
                except Exception:  # noqa: BLE001
                    continue
            for raw in attachments.get("cards") or []:
                try:
                    chain_components.append(TemplateCard(**raw))
                except Exception:  # noqa: BLE001
                    continue
            if chain_components and not error:
                await adapter.send_by_session(
                    {
                        "target_id": target_session,
                        "session_id": target_session,
                        "umo": target_umo,
                        "platform": platform,
                    },
                    MessageChain(chain=chain_components),
                )
            if trace_id:
                await self.app.store.record_trace(
                    trace_id,
                    "cron_job_run",
                    {
                        "job_id": job_id,
                        "name": name,
                        "manual": manual,
                        "target_umo": target_umo,
                        "chars": len(reply_text),
                        "error": error,
                    },
                )
            if error:
                ok = False
        except Exception as exc:  # noqa: BLE001
            ok = False
            error = str(exc)
            logger.warning("Cron job %s failed: %s", job_id, exc)
        updates: dict[str, Any] = {
            "last_run_at": time.time(),
            "last_status": "ok" if ok else "error",
            "last_error": error,
        }
        schedule_type = str(job.get("schedule_type") or "cron")
        try:
            if schedule_type == "once" and not manual:
                updates["enabled"] = False
                updates["next_run_at"] = None
            else:
                updates["next_run_at"] = next_run_timestamp(job, after=time.time())
        except Exception as exc:  # noqa: BLE001
            updates["next_run_at"] = None
            updates["last_error"] = error or str(exc)
            if not ok:
                updates["last_status"] = "error"
        await self.app.store.update_cron_job(job_id, **updates)
        return {
            "ok": ok,
            "job_id": job_id,
            "session_id": session_id,
            "trace_id": trace_id,
            "reply": reply_text,
            "chars": len(reply_text),
            "error": error,
            "duration_ms": round((time.time() - started) * 1000, 2),
        }
