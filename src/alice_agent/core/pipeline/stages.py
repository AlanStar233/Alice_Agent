"""M0 pipeline stages: whitelist, rate limit, agent process, respond."""

from __future__ import annotations

import json
import logging
import random
import re
import time
from collections import defaultdict, deque
from collections.abc import AsyncGenerator
from typing import Any

from alice_agent.core.agent.memory import get_sender_scope_id
from alice_agent.core.agent.runtime import AgentRuntime
from alice_agent.core.commands import (
    CommandContext,
    CommandResult,
    CommandSpec,
    command_registry,
    parse_command,
)
from alice_agent.core.commands.registry import split_argv
from alice_agent.core.events.models import (
    AstrMessageEvent,
    MessageChain,
    MessageEventResult,
    Plain,
    TemplateCard,
)
from alice_agent.core.prompts.templates import (
    expand_prompt_template,
    get_prompt_template,
)
from alice_agent.core.skills.loader import discover_skills, read_skill_file
from alice_agent.core.utils.trust import filter_trusted_skills

logger = logging.getLogger(__name__)


class PipelineContext:
    def __init__(
        self,
        *,
        config_manager: Any,
        agent_runtime: AgentRuntime,
        session_store: Any,
        hub: Any = None,
        cancel_session: Any = None,
        group_context: Any = None,
        safety_manager: Any = None,
    ) -> None:
        self.config_manager = config_manager
        self.agent_runtime = agent_runtime
        self.session_store = session_store
        self.hub = hub
        self.cancel_session = cancel_session
        self.group_context = group_context
        self.safety_manager = safety_manager


class Stage:
    async def initialize(self, ctx: PipelineContext) -> None:
        self.ctx = ctx

    async def process(self, event: AstrMessageEvent) -> Any:
        raise NotImplementedError


class WakingCheckStage(Stage):
    async def process(self, event: AstrMessageEvent) -> None:
        return None


class WhitelistCheckStage(Stage):
    async def process(self, event: AstrMessageEvent) -> None:
        whitelist = event.adapter.config.get("whitelist") or []
        if not whitelist:
            return
        allowed = {str(item) for item in whitelist}
        if event.get_sender_id() in allowed or (
            event.get_group_id() and event.get_group_id() in allowed
        ):
            return
        event.stop_event()
        await self.ctx.session_store.record_trace(
            event.trace_id, "whitelist_rejected", {"sender": event.get_sender_id()}
        )
        try:
            await self.ctx.session_store.record_audit(
                "whitelist_rejected",
                target=event.get_sender_id(),
                detail={
                    "umo": event.unified_msg_origin,
                    "sender": event.get_sender_id(),
                    "trace_id": event.trace_id,
                    "whitelist": list(allowed),
                },
                actor="system",
            )
        except Exception:
            pass
        logger.info("Message rejected by whitelist: %s", event.get_sender_id())


class RateLimitStage(Stage):
    def __init__(self, max_events: int = 30, window_seconds: float = 60.0) -> None:
        self.max_events = max_events
        self.window = window_seconds
        self._windows: dict[str, deque[float]] = defaultdict(deque)

    async def process(self, event: AstrMessageEvent) -> None:
        config_manager = self.ctx.config_manager
        if hasattr(config_manager, "get_section_config"):
            cfg = config_manager.get_section_config("rate_limit", event.get_platform_id())
        else:
            cfg = config_manager.get("rate_limit", {}) or {}
        if not bool(cfg.get("enabled", True)):
            return
        max_events = max(1, int(cfg.get("max_events") or self.max_events))
        window = max(0.1, float(cfg.get("window_seconds") or self.window))
        now = time.monotonic()
        bucket = self._windows[event.unified_msg_origin]
        while bucket and now - bucket[0] > window:
            bucket.popleft()
        if len(bucket) >= max_events:
            event.stop_event()
            await self.ctx.session_store.record_trace(
                event.trace_id,
                "rate_limited",
                {
                    "umo": event.unified_msg_origin,
                    "max_events": max_events,
                    "window_seconds": window,
                },
            )
            try:
                await self.ctx.session_store.record_audit(
                    "rate_limited",
                    target=event.unified_msg_origin,
                    detail={
                        "umo": event.unified_msg_origin,
                        "max_events": max_events,
                        "window_seconds": window,
                        "trace_id": event.trace_id,
                    },
                    actor="system",
                )
            except Exception:
                pass
            logger.info(
                "Message rate-limited for %s (max %d events / %.0fs)",
                event.unified_msg_origin,
                max_events,
                window,
            )
            return
        bucket.append(now)


def _custom_command_spec(cfg: dict[str, Any], name: str) -> CommandSpec | None:
    clean = str(name or "").strip().lower()
    if not clean:
        return None
    for item in cfg.get("custom_commands") or []:
        if not isinstance(item, dict) or not bool(item.get("enabled", True)):
            continue
        cmd_name = str(item.get("name") or "").strip()
        if not cmd_name:
            continue
        aliases = [str(a).strip() for a in (item.get("aliases") or []) if str(a).strip()]
        if clean != cmd_name.lower() and clean not in {a.lower() for a in aliases}:
            continue
        response_template = str(item.get("response") or "")

        async def handler(cmd_ctx: CommandContext, _template: str = response_template):
            argv = split_argv(cmd_ctx.args)
            text = _template.replace("{args}", cmd_ctx.args).replace("$ARGUMENTS", cmd_ctx.args)
            for idx, value in enumerate(argv, start=1):
                text = text.replace(f"{{arg{idx}}}", value)
            return CommandResult(content=text.strip() or "（该自定义指令暂无回复内容）")

        scope = str(item.get("scope") or "all").lower()
        scopes = (
            ["private", "group"]
            if scope == "all"
            else ([scope] if scope in {"private", "group"} else ["private", "group"])
        )
        return CommandSpec(
            name=cmd_name,
            aliases=aliases,
            description=str(item.get("description") or "自定义指令"),
            usage=str(item.get("usage") or f"/{cmd_name}"),
            handler=handler,
            category="custom",
            permission=str(item.get("permission") or "user"),
            scopes=scopes,
            source="custom",
        )
    return None


class CommandStage(Stage):
    async def process(self, event: AstrMessageEvent) -> None:
        cfg = self.ctx.config_manager.get("commands", {}) or {}
        if not bool(cfg.get("enabled", True)):
            return
        parsed = parse_command(event.message_str, cfg.get("prefixes") or None)
        if parsed is None:
            return
        name, args, prefix = parsed
        session = await self.ctx.session_store.get_or_create_session(
            event.unified_msg_origin,
            platform=event.get_platform_name(),
            adapter_id=event.get_platform_id(),
        )
        session_id = str(session.get("id") or "")
        is_group = getattr(event.message_obj, "message_type", "friend") == "group"
        admin_ids = {
            str(item).strip() for item in (cfg.get("admin_user_ids") or []) if str(item).strip()
        }
        sender_id = event.get_sender_id()
        sender_umo = get_sender_scope_id(event)
        identities = {sender_id, sender_umo}
        aliases = self.ctx.config_manager.get_umo_aliases()
        sender_alias = aliases.get(sender_umo, "")
        if sender_alias:
            identities.add(sender_alias)
        is_admin = bool(identities & admin_ids) or (not admin_ids and not is_group)
        disabled = list(cfg.get("disabled") or [])
        started = time.monotonic()
        spec = command_registry.get(name) if name else None
        await self.ctx.session_store.record_trace(
            event.trace_id,
            "command_invoked",
            {
                "command": name or "",
                "args": args[:500],
                "prefix": prefix,
                "is_admin": is_admin,
                "umo": event.unified_msg_origin,
            },
        )
        custom_result: CommandResult | None = None
        if spec is None and name and name.lower().startswith("skill:"):
            skill_name = name.split(":", 1)[1].strip()
            skills_cfg = self.ctx.config_manager.get("skills", {}) or {}
            skills = (
                discover_skills(self.ctx.config_manager.root, skills_cfg.get("directories") or [])
                if skills_cfg.get("enabled", True)
                else []
            )
            skills = filter_trusted_skills(self.ctx.config_manager, skills)
            skill = next((item for item in skills if item.name == skill_name), None)
            if skill is not None:
                try:
                    skill_body = read_skill_file(skill, "SKILL.md")
                    expanded = (
                        f'<invoked_skill name="{skill.name}">\n{skill_body}\n</invoked_skill>'
                    )
                    request = args.strip()
                    if request:
                        expanded += f"\n\n用户请求：{request}"
                    else:
                        expanded += "\n\n请按照上述 Skill 说明执行。"
                    event.message_str = expanded
                    if getattr(event, "message_obj", None) is not None:
                        event.message_obj.message_str = expanded
                    event.set_extra("skill_invoked", skill.name)
                    await self.ctx.session_store.record_trace(
                        event.trace_id,
                        "skill_invoked",
                        {
                            "name": skill.name,
                            "args": args[:500],
                            "expanded_chars": len(expanded),
                        },
                    )
                    return
                except (OSError, ValueError) as exc:
                    custom_result = CommandResult(content=f"读取 Skill 失败：{exc}")
            else:
                available = ", ".join(item.name for item in skills) or "（无）"
                custom_result = CommandResult(
                    content=f"未找到 Skill：`{skill_name}`\n可用 Skills：{available}"
                )
        if not name or spec is None:
            template = get_prompt_template(self.ctx.config_manager.data_dir, name) if name else None
            plugin_manager = getattr(self.ctx.agent_runtime, "plugin_manager", None)
            if template is None and plugin_manager is not None and name:
                template = plugin_manager.get_template(name)
            if template is not None:
                expanded = expand_prompt_template(template["content"], split_argv(args))
                event.message_str = expanded
                if getattr(event, "message_obj", None) is not None:
                    event.message_obj.message_str = expanded
                event.set_extra("prompt_template", template["name"])
                await self.ctx.session_store.record_trace(
                    event.trace_id,
                    "prompt_template_expanded",
                    {
                        "name": template["name"],
                        "args": args[:500],
                        "expanded_chars": len(expanded),
                    },
                )
                return
        if spec is None and name:
            spec = _custom_command_spec(cfg, name)
        ok = True
        try:
            if not name:
                result = CommandResult(content="请输入指令名称，例如 `/help`。")
                ok = False
            elif custom_result is not None:
                result = custom_result
                ok = False
            elif spec is None:
                result = CommandResult(
                    content=f"未知指令：`{prefix}{name}`\n输入 `/help` 查看可用指令。"
                )
                ok = False
            elif command_registry.resolve_disabled(spec.name, disabled) or (
                spec.source == "custom"
                and (
                    spec.name.lower() in {str(item).lower() for item in disabled}
                    or any(
                        alias.lower() in {str(item).lower() for item in disabled}
                        for alias in spec.aliases
                    )
                )
            ):
                result = CommandResult(content=f"指令 `{spec.name}` 已被管理员禁用。")
                ok = False
            elif spec.permission == "admin" and not is_admin:
                result = CommandResult(content="权限不足：该指令仅管理员可用。")
                await self.ctx.session_store.record_trace(
                    event.trace_id,
                    "command_denied",
                    {"command": spec.name, "sender": sender_id},
                )
                try:
                    await self.ctx.session_store.record_audit(
                        "command_denied",
                        target=sender_id,
                        detail={
                            "command": spec.name,
                            "sender": sender_id,
                            "umo": event.unified_msg_origin,
                            "trace_id": event.trace_id,
                        },
                        actor="system",
                    )
                except Exception:
                    pass
                ok = False
            elif is_group and "group" not in spec.scopes:
                result = CommandResult(content="该指令不支持在群聊中使用。")
                ok = False
            elif not is_group and "private" not in spec.scopes:
                result = CommandResult(content="该指令仅支持在群聊中使用。")
                ok = False
            else:
                cmd_ctx = CommandContext(
                    name=spec.name,
                    args=args,
                    argv=split_argv(args),
                    event=event,
                    config_manager=self.ctx.config_manager,
                    session_store=self.ctx.session_store,
                    session=session,
                    is_admin=is_admin,
                    hub=self.ctx.hub,
                    runtime=self.ctx.agent_runtime,
                    cancel_session=getattr(self.ctx, "cancel_session", None),
                )
                result = await spec.handler(cmd_ctx)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Command %s failed", name)
            result = CommandResult(content=f"指令执行失败：{exc}")
            ok = False
        command_name = spec.name if spec is not None else (name or "")
        if result.persist:
            sender_meta = {
                "sender_id": sender_id,
                "sender_name": event.get_sender_name(),
                "sender_umo": get_sender_scope_id(event),
                "command": command_name,
                "exclude_from_context": True,
            }
            await self.ctx.session_store.add_message(
                session_id,
                "user",
                event.message_str,
                trace_id=event.trace_id,
                meta=sender_meta,
            )
            reply_meta: dict[str, Any] = {
                "command": command_name,
                "command_result": True,
                "exclude_from_context": True,
            }
            if result.card:
                reply_meta["cards"] = [{"type": "template_card", "card": result.card}]
            await self.ctx.session_store.add_message(
                session_id,
                "assistant",
                result.content,
                trace_id=event.trace_id,
                meta=reply_meta,
            )
        chain = [Plain(text=result.content)]
        if result.card:
            chain.append(TemplateCard(card=result.card))
        try:
            await event.send(MessageChain(chain=chain))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to send command reply: %s", exc)
        duration_ms = round((time.monotonic() - started) * 1000, 2)
        await self.ctx.session_store.record_trace(
            event.trace_id,
            "command_result",
            {
                "command": command_name,
                "ok": ok,
                "chars": len(result.content),
                "duration_ms": duration_ms,
            },
        )
        await self.ctx.session_store.record_trace(
            event.trace_id,
            "response_sent",
            {"streaming": False, "chars": len(result.content), "command": command_name},
        )
        event.set_extra("command_handled", True)
        event.stop_event()


class ProfileRouteStage(Stage):
    async def process(self, event: AstrMessageEvent) -> None:
        config_manager = self.ctx.config_manager
        resolver = getattr(config_manager, "resolve_config_profile", None)
        routed: dict[str, Any] | None = None
        if resolver is not None:
            try:
                routed = resolver(
                    bot_id=str(event.get_platform_id() or ""),
                    umo=event.unified_msg_origin,
                    sender_id=event.get_sender_id(),
                    group_id=event.get_group_id(),
                    message_type=getattr(event.message_obj, "message_type", "friend"),
                )
            except Exception:
                logger.exception("Profile routing failed for %s", event.trace_id)
                routed = None
        profile = routed.get("profile") if isinstance(routed, dict) else None
        rule = routed.get("rule") if isinstance(routed, dict) else None
        profile_id = str(profile.get("id") or "") if isinstance(profile, dict) else ""
        profile_name = str(profile.get("name") or profile_id) if isinstance(profile, dict) else ""
        if profile_id:
            event.set_extra("config_profile_id", profile_id)
            event.set_extra("config_profile_name", profile_name)
        await self.ctx.session_store.record_trace(
            event.trace_id,
            "profile_routed",
            {
                "matched": bool(profile_id),
                "profile_id": profile_id,
                "profile_name": profile_name,
                "source": str(routed.get("source") or "") if isinstance(routed, dict) else "",
                "rule_id": str(rule.get("id") or "") if isinstance(rule, dict) else "",
                "bot_id": str(event.get_platform_id() or ""),
                "umo": event.unified_msg_origin,
                "chat_type": getattr(event.message_obj, "message_type", "friend"),
                "sender_id": event.get_sender_id(),
                "group_id": event.get_group_id(),
            },
        )


class ContentSafetyStage(Stage):
    async def process(self, event: AstrMessageEvent) -> None:
        manager = self.ctx.safety_manager
        if manager is None:
            return
        verdict = await manager.check(event)
        if verdict.error:
            try:
                await self.ctx.session_store.record_trace(
                    event.trace_id,
                    "content_safety_error",
                    {"error": verdict.error},
                )
            except Exception:
                pass
        if not verdict.flagged:
            return
        config_manager = self.ctx.config_manager
        if hasattr(config_manager, "get_section_config"):
            cfg = config_manager.get_section_config("content_safety", event.get_platform_id())
        else:
            cfg = config_manager.get("content_safety", {}) or {}
        action = str(cfg.get("action") or "block").strip().lower()
        if action not in {"block", "alert"}:
            action = "block"
        blocked = action == "block"
        detail = {
            "action": action,
            "source": verdict.source,
            "category": verdict.category,
            "reason": verdict.reason,
            "matches": verdict.matches,
            "text": str(event.message_str or "")[:1000],
            "umo": event.unified_msg_origin,
            "sender_id": event.get_sender_id(),
            "group_id": event.get_group_id(),
            "trace_id": event.trace_id,
            "profile_id": str(event.get_extra("config_profile_id") or ""),
        }
        event_name = "content_safety_blocked" if blocked else "content_safety_flagged"
        await self.ctx.session_store.record_trace(event.trace_id, event_name, detail)
        try:
            await self.ctx.session_store.record_audit(
                event_name,
                target=event.get_sender_id(),
                detail=detail,
                actor="system",
            )
        except Exception:
            pass
        if self.ctx.hub is not None:
            try:
                self.ctx.hub.publish(
                    "content_safety",
                    {
                        "action": action,
                        "event": event_name,
                        "source": verdict.source,
                        "category": verdict.category,
                        "reason": verdict.reason,
                        "umo": event.unified_msg_origin,
                        "sender_id": event.get_sender_id(),
                    },
                )
            except Exception:
                pass
        logger.warning(
            "Content safety %s [%s] %s: %s",
            event_name,
            verdict.source,
            event.get_sender_id(),
            verdict.reason,
        )
        if not blocked:
            return
        reply_text = str(cfg.get("reply_text") or "抱歉，该消息包含不适宜内容，已被安全策略拦截。")
        try:
            await event.send(MessageChain.message(reply_text))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to send content safety reply: %s", exc)
        event.set_extra("content_safety_blocked", True)
        event.stop_event()


class GroupContextStage(Stage):
    async def process(self, event: AstrMessageEvent) -> None:
        if getattr(event.message_obj, "message_type", "friend") != "group":
            return
        config_manager = self.ctx.config_manager
        if hasattr(config_manager, "get_group_chat_config"):
            cfg = config_manager.get_group_chat_config(
                umo=event.unified_msg_origin,
                group_id=event.get_group_id(),
                bot_id=event.get_platform_id(),
            )
        else:
            cfg = config_manager.get("group_chat", {}) or {}
        if not bool(cfg.get("enabled", True)):
            return
        manager = getattr(self.ctx, "group_context", None)
        if manager is not None:
            manager.record(event)


class GroupChatPolicyStage(Stage):
    DEFAULT_SMART_PROMPT = (
        "你是群聊消息筛选器。判断当前群消息是否值得机器人主动回复："
        "明确的提问、请求帮助、业务/内容讨论通常值得回复；纯闲聊、表情、"
        "与机器人无关的对话可以不回复。只输出 JSON，不要输出解释："
        '{"should_reply": true, "reason": "简短原因"}。'
    )

    def __init__(self) -> None:
        self._last_reply: dict[str, float] = {}

    @staticmethod
    def _parse_smart_json(raw: str) -> dict[str, Any]:
        text = str(raw or "").strip()
        if text.startswith("```"):
            text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
            text = re.sub(r"\s*```$", "", text)
        try:
            parsed = json.loads(text)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            start = text.find("{")
            end = text.rfind("}")
            if start >= 0 and end > start:
                try:
                    parsed = json.loads(text[start : end + 1])
                    return parsed if isinstance(parsed, dict) else {}
                except json.JSONDecodeError:
                    pass
        return {}

    async def _smart_reply_decision(
        self, event: AstrMessageEvent, cfg: dict[str, Any]
    ) -> tuple[bool, str, str]:
        proactivity = max(
            0,
            min(
                100,
                int(
                    cfg.get("proactivity_percent", 50)
                    if cfg.get("proactivity_percent") is not None
                    else 50
                ),
            ),
        )
        if self._is_woken(event, cfg):
            return True, "smart_woken", "被 @ 或命中唤醒词"
        if proactivity <= 0:
            return False, "smart_proactivity_zero", "主动回复积极性为 0"
        provider_manager = getattr(self.ctx.agent_runtime, "provider_manager", None)
        model_id = str(cfg.get("model_id") or "").strip() or None
        smart_prompt = str(cfg.get("smart_reply_prompt") or "").strip()
        if provider_manager is None:
            allowed = proactivity >= 100 or random.random() * 100 < proactivity
            return (
                allowed,
                "smart_fallback_reply" if allowed else "smart_fallback_skip",
                "无可用模型，按积极性概率决定",
            )
        prompt = (
            self.DEFAULT_SMART_PROMPT
            + f"\n当前主动回复积极性：{proactivity}%（0 几乎不主动插话，100 尽量参与值得回复的消息）。"
        )
        if smart_prompt:
            prompt += f"\n额外回复倾向要求：{smart_prompt}"
        messages = [
            {"role": "system", "content": prompt},
            {
                "role": "user",
                "content": (
                    f"群标识：{event.unified_msg_origin}\n"
                    f"发送者：{event.get_sender_id()}\n"
                    f"消息：{str(event.message_str or '')[:3000]}"
                ),
            },
        ]
        try:
            parts: list[str] = []
            async for chunk in provider_manager.chat_stream(
                messages,
                model_id=model_id,
                trace_id=event.trace_id,
            ):
                if getattr(chunk, "type", "") == "text" and getattr(chunk, "text", ""):
                    parts.append(str(chunk.text))
            payload = self._parse_smart_json("".join(parts))
            should = payload.get("should_reply")
            if should is None:
                should = payload.get("reply")
            if isinstance(should, str):
                should = should.strip().lower() in {"true", "1", "yes", "reply", "是"}
            reason = str(payload.get("reason") or "").strip()
            if not bool(should):
                return False, "smart_model_skip", reason or "智能策略判定不主动回复"
            if proactivity >= 100:
                return True, "smart_model_reply", reason or "智能策略判定回复"
            if random.random() * 100 < proactivity:
                return True, "smart_model_reply", reason or "智能策略判定回复"
            return (
                False,
                "smart_proactivity_filter",
                f"智能策略判定相关，但积极性 {proactivity}% 未命中",
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Smart group reply check failed: %s", exc)
            allowed = proactivity >= 100 or random.random() * 100 < proactivity
            return (
                allowed,
                "smart_fallback_reply" if allowed else "smart_fallback_skip",
                f"智能回复判断失败，按积极性概率决定: {exc}",
            )

    @staticmethod
    def _is_woken(event: AstrMessageEvent, cfg: dict[str, Any]) -> bool:
        raw = getattr(event.message_obj, "raw_message", None)

        def has_flag(data: Any) -> bool:
            if not isinstance(data, dict):
                return False
            for key in ("is_wake", "mention_bot", "at_bot", "mentioned_bot", "wake"):
                if data.get(key):
                    return True
            nested = data.get("message_data")
            if isinstance(nested, dict):
                return has_flag(nested)
            return False

        if has_flag(raw) or bool(event.get_extra("group_wake")):
            return True
        text = str(event.message_str or "")
        lowered = text.casefold()
        bot_names: set[str] = set()
        adapter = getattr(event, "adapter", None)
        if adapter is not None:
            for value in (
                getattr(adapter, "bot_name", ""),
                (getattr(adapter, "config", {}) or {}).get("display_name", ""),
                (getattr(adapter, "config", {}) or {}).get("wecom_ai_bot_name", ""),
            ):
                clean = str(value or "").strip()
                if clean:
                    bot_names.add(clean.casefold())
        for name in bot_names:
            if name and (f"@{name}" in lowered or name in lowered):
                return True
        for word in cfg.get("wake_words") or []:
            clean = str(word or "").strip()
            if clean and clean.casefold() in lowered:
                return True
        return False

    async def process(self, event: AstrMessageEvent) -> None:
        if getattr(event.message_obj, "message_type", "friend") != "group":
            return
        config_manager = self.ctx.config_manager
        if hasattr(config_manager, "get_group_chat_config"):
            cfg = config_manager.get_group_chat_config(
                umo=event.unified_msg_origin,
                group_id=event.get_group_id(),
                bot_id=event.get_platform_id(),
            )
        else:
            cfg = config_manager.get("group_chat", {}) or {}
        mode = str(cfg.get("reply_mode") or "all").strip().lower()
        if mode not in {"all", "mention", "keyword", "smart", "disabled"}:
            mode = "all"
        allowed = True
        reason = "mode_all"
        smart_reason = ""
        if mode == "disabled":
            allowed = False
            reason = "mode_disabled"
        elif mode == "mention":
            allowed = self._is_woken(event, cfg)
            reason = "woken" if allowed else "not_mentioned"
        elif mode == "smart":
            allowed, reason, smart_reason = await self._smart_reply_decision(event, cfg)
        elif mode == "keyword":
            keywords = [
                str(item).strip() for item in (cfg.get("reply_keywords") or []) if str(item).strip()
            ]
            lowered = str(event.message_str or "").casefold()
            allowed = any(keyword.casefold() in lowered for keyword in keywords)
            reason = "keyword_matched" if allowed else "keyword_not_matched"

        umo = event.unified_msg_origin
        if allowed:
            try:
                cooldown = int(cfg.get("cooldown_seconds") or 0)
            except (TypeError, ValueError):
                cooldown = 0
            if cooldown > 0:
                now = time.monotonic()
                last = self._last_reply.get(umo)
                if last is not None and now - last < cooldown:
                    allowed = False
                    reason = "cooldown"
                else:
                    self._last_reply[umo] = now
            else:
                self._last_reply[umo] = time.monotonic()

        override_id = str(cfg.get("matched_group_override") or "")
        override_name = str(cfg.get("matched_group_name") or "")
        if allowed:
            if override_id:
                event.set_extra("group_override_id", override_id)
            group_prompt = str(cfg.get("system_prompt") or "").strip()
            if group_prompt:
                event.set_extra("group_system_prompt", group_prompt)
            group_model = str(cfg.get("model_id") or "").strip()
            if group_model:
                event.set_extra("group_model_id", group_model)
        data = {
            "allowed": allowed,
            "reason": reason,
            "reply_mode": mode,
            "smart_reason": smart_reason,
            "proactivity_percent": cfg.get("proactivity_percent") if mode == "smart" else None,
            "umo": umo,
            "group_id": event.get_group_id(),
            "bot_id": event.get_platform_id(),
            "matched_group_override": override_id,
            "matched_group_name": override_name,
        }
        await self.ctx.session_store.record_trace(
            event.trace_id,
            "group_reply_allowed" if allowed else "group_reply_skipped",
            data,
        )
        if not allowed:
            event.stop_event()


class ProcessStage(Stage):
    async def process(self, event: AstrMessageEvent) -> None:
        runtime: AgentRuntime = self.ctx.agent_runtime

        async def stream() -> AsyncGenerator[MessageChain, None]:
            session = await self.ctx.session_store.get_or_create_session(
                event.unified_msg_origin,
                platform=event.get_platform_name(),
                adapter_id=event.get_platform_id(),
            )
            session_id = str(session.get("id") or "")

            def emit(kind: str, text: str = "") -> None:
                hub = getattr(self.ctx, "hub", None)
                if hub is None:
                    return
                try:
                    hub.publish(
                        "session_stream",
                        {
                            "session_id": session_id,
                            "trace_id": event.trace_id,
                            "type": kind,
                            "text": text,
                            "ts": time.time(),
                        },
                    )
                except Exception:
                    pass

            manager = getattr(self.ctx, "group_context", None)
            if manager is not None:
                group_prompt, group_count = manager.consume_prompt(event)
                if group_prompt:
                    event.set_extra("group_context", group_prompt)
                    event.set_extra("group_context_messages", group_count)

            finished_emitted = False
            emit("start")
            try:
                async for turn_event in runtime.run_turn(event):
                    if turn_event.type == "text_delta" and turn_event.text:
                        emit("text_delta", turn_event.text)
                        yield MessageChain.message(turn_event.text)
                    elif turn_event.type == "reasoning_delta" and turn_event.text:
                        yield MessageChain.message(turn_event.text, type="reasoning")
                    elif turn_event.type in ("progress", "reasoning_status") and turn_event.text:
                        emit("progress", turn_event.text)
                        yield MessageChain(chain=[Plain(text=turn_event.text)], type="progress")
                    elif turn_event.type == "attachment":
                        images = list(turn_event.data.get("images") or [])
                        files = list(turn_event.data.get("files") or [])
                        cards = list(turn_event.data.get("cards") or [])
                        if images or files or cards:
                            yield MessageChain(chain=[*images, *files, *cards], type="attachment")
                    elif turn_event.type == "error" and turn_event.text:
                        emit("error", turn_event.text)
                        yield MessageChain.message(turn_event.text)
                    elif turn_event.type == "turn_finished":
                        emit("finished")
                        finished_emitted = True
            finally:
                if not finished_emitted:
                    emit("finished")

        event.set_result(
            MessageEventResult(
                result_content_type="streaming",
                async_stream=stream(),
            )
        )


class RespondStage(Stage):
    async def process(self, event: AstrMessageEvent) -> None:
        result = event.get_result()
        if result is None:
            return
        if result.result_content_type in ("streaming", "streaming_finish") and result.async_stream:
            outline_parts: list[str] = []

            async def traced_stream() -> AsyncGenerator[MessageChain, None]:
                async for chain in result.async_stream:  # type: ignore[union-attr]
                    if chain.type not in ("status", "reasoning", "progress"):
                        outline_parts.append(chain.get_plain_text())
                    yield chain

            started = time.monotonic()
            await event.send_streaming(traced_stream())
            reply_text = "".join(outline_parts)
            logger.info(
                "回复消息 [%s/%s] [%s] %s: %s",
                event.get_platform_name(),
                event.get_platform_id(),
                self.ctx.config_manager.format_umo_label(event.unified_msg_origin),
                event.get_sender_id(),
                reply_text[:1000],
            )
            await self.ctx.session_store.record_trace(
                event.trace_id,
                "response_sent",
                {
                    "streaming": True,
                    "chars": sum(len(p) for p in outline_parts),
                    "send_duration_ms": round((time.monotonic() - started) * 1000, 2),
                },
            )
            return
        if result.chain:
            chain = MessageChain(chain=result.chain)
            await event.send(chain)
            reply_text = chain.get_plain_text()
            logger.info(
                "回复消息 [%s/%s] [%s] %s: %s",
                event.get_platform_name(),
                event.get_platform_id(),
                self.ctx.config_manager.format_umo_label(event.unified_msg_origin),
                event.get_sender_id(),
                reply_text[:1000],
            )
            await self.ctx.session_store.record_trace(
                event.trace_id,
                "response_sent",
                {
                    "streaming": False,
                    "chars": len(reply_text),
                },
            )
