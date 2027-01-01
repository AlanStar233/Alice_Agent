"""Actor identity and admin permission helpers shared by chat commands and Agent tools."""

from __future__ import annotations

from typing import Any

from alice_agent.core.agent.memory import get_sender_scope_id


def _sender_id(event: Any) -> str:
    if event is None:
        return ""
    try:
        return str(event.get_sender_id() or "")
    except Exception:
        return ""


def actor_key(event: Any) -> str:
    """Stable creator key for ownership checks: sender id, falling back to sender UMO."""
    sender = _sender_id(event)
    if sender:
        return sender
    return get_sender_scope_id(event)


def actor_identities(event: Any, config_manager: Any) -> set[str]:
    identities: set[str] = set()
    sender_id = _sender_id(event)
    if sender_id:
        identities.add(sender_id)
    sender_umo = get_sender_scope_id(event)
    if sender_umo:
        identities.add(sender_umo)
        if config_manager is not None and hasattr(config_manager, "get_umo_alias"):
            alias = config_manager.get_umo_alias(sender_umo)
            if alias:
                identities.add(str(alias))
    return {item for item in identities if item}


def is_admin_event(event: Any, config_manager: Any) -> bool:
    if event is None:
        return False
    try:
        explicit = event.get_extra("is_admin")
    except Exception:
        explicit = None
    if explicit is not None:
        return bool(explicit)
    cfg = (config_manager.get("commands", {}) if config_manager is not None else {}) or {}
    admin_ids = {
        str(item).strip() for item in (cfg.get("admin_user_ids") or []) if str(item).strip()
    }
    identities = actor_identities(event, config_manager)
    if identities & admin_ids:
        return True
    if not admin_ids:
        message_obj = getattr(event, "message_obj", None)
        return getattr(message_obj, "message_type", "friend") != "group"
    return False


def owns_resource(owner: str, event: Any, config_manager: Any) -> bool:
    clean = str(owner or "").strip()
    if not clean:
        return False
    identities = actor_identities(event, config_manager)
    return clean in identities or clean == actor_key(event)
