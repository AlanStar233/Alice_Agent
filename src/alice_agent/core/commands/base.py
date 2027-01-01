"""Command specification and execution context."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass
class CommandResult:
    content: str
    card: dict[str, Any] | None = None
    persist: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class CommandContext:
    name: str
    args: str
    argv: list[str]
    event: Any
    config_manager: Any
    session_store: Any
    session: dict[str, Any]
    is_admin: bool
    hub: Any = None
    runtime: Any = None
    cancel_session: Any = None

    @property
    def sender_id(self) -> str:
        event = self.event
        if event is None:
            return ""
        try:
            return str(event.get_sender_id() or "")
        except Exception:
            return ""


CommandHandler = Callable[[CommandContext], Awaitable[CommandResult]]


@dataclass
class CommandSpec:
    name: str
    description: str
    usage: str
    handler: CommandHandler
    aliases: list[str] = field(default_factory=list)
    category: str = "general"
    permission: str = "user"  # user | admin
    scopes: list[str] = field(default_factory=lambda: ["private", "group"])
    hidden: bool = False
    source: str = "builtin"

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "aliases": list(self.aliases),
            "description": self.description,
            "usage": self.usage,
            "category": self.category,
            "permission": self.permission,
            "scopes": list(self.scopes),
            "hidden": self.hidden,
            "source": self.source,
        }
