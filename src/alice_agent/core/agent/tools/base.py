"""Tool abstraction, context and permissions."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class ToolContext:
    event: Any = None
    session_id: str = ""
    config_manager: Any = None
    session_store: Any = None
    provider_manager: Any = None
    agent_runtime: Any = None
    cron_manager: Any = None
    knowledge_manager: Any = None
    workspace: Path = field(default_factory=Path.cwd)


@dataclass
class ToolResult:
    content: str
    is_error: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)
    images: list[Any] = field(default_factory=list)
    files: list[Any] = field(default_factory=list)
    cards: list[Any] = field(default_factory=list)


class Tool(ABC):
    name: str
    description: str
    parameters: dict[str, Any]

    def openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }

    @abstractmethod
    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult: ...


class FunctionTool(Tool):
    def __init__(self, *, name: str, description: str, parameters: dict[str, Any], fn: Any):
        self.name = name
        self.description = description
        self.parameters = parameters
        self._fn = fn

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        result = await self._fn(args, ctx)
        if isinstance(result, ToolResult):
            return result
        return ToolResult(content=str(result))
