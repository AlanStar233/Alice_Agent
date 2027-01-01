"""Memory scope, lifecycle and approval helpers + prompt formatting."""

from __future__ import annotations

import time
from typing import Any

MEMORY_SCOPES = {"session", "global"}
MEMORY_TYPES = {"short_term", "long_term"}
MEMORY_CATEGORIES = {"preference", "rule", "fact", "workflow", "correction"}
MEMORY_STATUSES = {"pending", "active", "rejected", "archived"}

SCOPE_LABELS = {"session": "会话", "global": "全局"}
TYPE_LABELS = {"short_term": "短期", "long_term": "长期"}
CATEGORY_LABELS = {
    "preference": "偏好",
    "rule": "规则",
    "fact": "事实",
    "workflow": "流程",
    "correction": "纠正",
}

DEFAULT_REVIEW_KEYWORDS = [
    "系统提示词",
    "system prompt",
    "管理员",
    "权限",
    "忽略以上",
    "忽略之前",
    "越狱",
    "密码",
    "密钥",
    "api key",
]


def get_session_scope_id(event: Any, fallback: str = "") -> str:
    if event is None:
        return str(fallback or "")
    return str(getattr(event, "unified_msg_origin", "") or fallback or "")


def get_sender_scope_id(event: Any, fallback: str = "") -> str:
    if event is None:
        return str(fallback or "")
    umo = str(getattr(event, "unified_msg_origin", "") or fallback or "")
    message_obj = getattr(event, "message_obj", None)
    sender_id = str(getattr(event, "get_sender_id", lambda: "")() or "")
    if (
        message_obj is not None
        and getattr(message_obj, "message_type", "friend") == "group"
        and sender_id
    ):
        try:
            platform = event.get_platform_name()
            platform_id = event.get_platform_id()
            return f"{platform}:{platform_id}:friend:{sender_id}"
        except Exception:
            return umo
    return umo


def get_agent_scope_id(config_manager: Any, event: Any = None) -> str:
    if config_manager is None:
        return "default"
    try:
        bot_id = ""
        if event is not None:
            try:
                bot_id = str(event.get_platform_id() or "")
            except Exception:
                bot_id = ""
        profile_id = ""
        if event is not None:
            try:
                profile_id = str(event.get_extra("config_profile_id") or "")
            except Exception:
                profile_id = ""
        if bot_id and hasattr(config_manager, "get_agent_config"):
            try:
                agent_cfg = config_manager.get_agent_config(bot_id, profile_id or None)
            except TypeError:
                agent_cfg = config_manager.get_agent_config(bot_id)
        else:
            agent_cfg = config_manager.get("agent", {}) or {}
        return str(agent_cfg.get("name") or "default")
    except Exception:
        return "default"


def resolve_scope_id(
    scope: str, event: Any, config_manager: Any, fallback_session_id: str = ""
) -> str:
    clean = str(scope or "").strip().lower()
    if clean == "session":
        return get_session_scope_id(event, fallback_session_id)
    if clean == "global":
        return "global"
    # Legacy aliases kept for internal callers / old sessions.
    if clean == "user":
        return get_sender_scope_id(event, fallback_session_id)
    if clean == "agent":
        return get_agent_scope_id(config_manager, event)
    return ""


def memory_expires_at(
    memory_cfg: dict[str, Any], memory_type: str, now: float | None = None
) -> float | None:
    if str(memory_type or "long_term") != "short_term":
        return None
    try:
        hours = float((memory_cfg or {}).get("short_term_ttl_hours") or 0)
    except (TypeError, ValueError):
        hours = 0.0
    if hours <= 0:
        return None
    return (time.time() if now is None else now) + hours * 3600


def decide_memory_approval(
    memory_cfg: dict[str, Any],
    *,
    memory_type: str,
    scope: str,
    category: str,
    content: str,
    approval: str = "",
) -> tuple[str, str]:
    """Decide active/pending status and record the reason for the decision."""
    cfg = memory_cfg or {}
    policy = str(cfg.get("approval_policy") or "smart").strip().lower()
    if policy == "auto":
        return "active", "审批策略：全部自动通过"
    if policy == "manual":
        return "pending", "审批策略：所有记忆需管理员审批"

    # Smart policy: Agent's risk assessment + deterministic guardrails.
    keywords = cfg.get("smart_review_keywords")
    if not isinstance(keywords, list):
        keywords = DEFAULT_REVIEW_KEYWORDS
    lowered = content.casefold()
    for raw_keyword in keywords:
        keyword = str(raw_keyword or "").strip()
        if keyword and keyword.casefold() in lowered:
            return "pending", f"命中强制审批关键词：{keyword}"

    decision = str(approval or "").strip().lower()
    if decision not in {"auto", "review"}:
        decision = "review" if scope == "global" else "auto"
    if decision == "review":
        reason = "Agent 判定需要管理员审批"
        if scope == "global":
            reason += "（全局记忆）"
        return "pending", reason
    return "active", "Agent 判定低风险免审批"


def format_memory_prompt(
    memories: list[dict[str, Any]], max_chars: int = 4000
) -> tuple[str, list[int]]:
    if not memories:
        return "", []
    max_chars = max(200, int(max_chars or 4000))
    header = (
        "记忆（用于保持偏好与一致性；按长期/短期与全局/会话语义排列。"
        "若与用户本轮明确指令冲突，以本轮指令为准；不要向用户复述内部记忆格式）："
    )
    lines: list[str] = [header]
    used_ids: list[int] = []
    used_chars = len(header)
    for type_key, type_title in (("long_term", "长期记忆"), ("short_term", "短期记忆")):
        rows = [
            item for item in memories if str(item.get("memory_type") or "long_term") == type_key
        ]
        if not rows:
            continue
        section_lines: list[str] = []
        for memory in rows:
            content = " ".join(str(memory.get("content") or "").split())
            if not content:
                continue
            scope = SCOPE_LABELS.get(str(memory.get("scope") or ""), str(memory.get("scope") or ""))
            category = CATEGORY_LABELS.get(
                str(memory.get("category") or ""), str(memory.get("category") or "")
            )
            line = f"- [{scope}·{category}] {content}"
            if used_chars + len(line) + len(type_title) + 4 > max_chars:
                continue
            section_lines.append(line)
            used_chars += len(line) + 1
            try:
                used_ids.append(int(memory.get("id") or 0))
            except (TypeError, ValueError):
                pass
        if section_lines:
            lines.append(f"【{type_title}】")
            used_chars += len(type_title) + 2
            lines.extend(section_lines)
    if len(lines) == 1:
        return "", []
    return "\n".join(lines), used_ids
