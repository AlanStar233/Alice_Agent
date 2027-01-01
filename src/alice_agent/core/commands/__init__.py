"""IM command system (slash commands executed without the model)."""

from .base import CommandContext, CommandResult, CommandSpec
from .registry import command_registry, parse_command, split_argv

__all__ = [
    "CommandContext",
    "CommandResult",
    "CommandSpec",
    "command_registry",
    "parse_command",
    "split_argv",
]

from .builtin import register_builtin_commands  # noqa: E402

register_builtin_commands()
