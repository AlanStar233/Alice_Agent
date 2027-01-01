"""Command registry and parser."""

from __future__ import annotations

import re
import shlex

from .base import CommandSpec

DEFAULT_PREFIXES = ["/", "！"]


class CommandRegistry:
    def __init__(self) -> None:
        self._commands: dict[str, CommandSpec] = {}

    def register(self, spec: CommandSpec) -> None:
        self._commands[spec.name.lower()] = spec
        for alias in spec.aliases:
            self._commands[alias.lower()] = spec

    def get(self, name: str) -> CommandSpec | None:
        return self._commands.get(name.lower())

    def unique_commands(self) -> list[CommandSpec]:
        seen: set[str] = set()
        result: list[CommandSpec] = []
        for spec in self._commands.values():
            if spec.name in seen:
                continue
            seen.add(spec.name)
            result.append(spec)
        return sorted(result, key=lambda spec: (spec.category, spec.name))

    def unregister_source(self, source: str) -> None:
        unique = [spec for spec in self.unique_commands() if spec.source != source]
        self._commands = {}
        for spec in unique:
            self.register(spec)

    def resolve_disabled(self, name: str, disabled: list[str]) -> bool:
        blocked = {str(item).lower() for item in disabled or []}
        spec = self.get(name)
        if spec is None:
            return False
        return spec.name.lower() in blocked or any(
            alias.lower() in blocked for alias in spec.aliases
        )


def parse_command(
    text: str,
    prefixes: list[str] | None = None,
) -> tuple[str, str, str] | None:
    """Return (command_name, args_text, prefix) if text starts with a command prefix."""
    raw = (text or "").strip()
    if not raw:
        return None
    # WeCom group messages may include a leading @mention before the command.
    raw = re.sub(r"^(?:@\S+\s+)+", "", raw).strip()
    active_prefixes = [str(p) for p in (prefixes or DEFAULT_PREFIXES) if str(p)]
    matched_prefix = ""
    for prefix in sorted(active_prefixes, key=len, reverse=True):
        if raw.startswith(prefix):
            matched_prefix = prefix
            break
    if not matched_prefix:
        return None
    body = raw[len(matched_prefix) :].strip()
    if not body:
        return "", "", matched_prefix
    parts = body.split(maxsplit=1)
    name = parts[0].strip()
    args = parts[1].strip() if len(parts) > 1 else ""
    return name, args, matched_prefix


def split_argv(args: str) -> list[str]:
    if not args:
        return []
    try:
        return shlex.split(args)
    except ValueError:
        return args.split()


command_registry = CommandRegistry()
