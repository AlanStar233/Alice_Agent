"""Adapter registry: built-in and future plugin-provided adapters."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from alice_agent.core.config.schema import ADAPTER_FIELDS, ADAPTER_META, FieldSpec
from alice_agent.core.platform.base import AdapterContext, PlatformAdapter


@dataclass
class AdapterSpec:
    type: str
    cls: type[PlatformAdapter]
    name: str
    description: str = ""
    fields: list[FieldSpec] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "name": self.name,
            "description": self.description,
            "fields": [f.to_dict() for f in self.fields],
            "meta": self.meta,
        }


class AdapterRegistry:
    def __init__(self) -> None:
        self._adapters: dict[str, AdapterSpec] = {}

    def register(self, adapter_cls: type[PlatformAdapter]) -> type[PlatformAdapter]:
        adapter_type = adapter_cls.adapter_type
        if not adapter_type:
            raise ValueError("Adapter class must define adapter_type")
        meta = ADAPTER_META.get(adapter_type, {})
        self._adapters[adapter_type] = AdapterSpec(
            type=adapter_type,
            cls=adapter_cls,
            name=meta.get("name", adapter_type),
            description=meta.get("description", ""),
            fields=ADAPTER_FIELDS.get(adapter_type, []),
            meta=meta,
        )
        return adapter_cls

    def get(self, adapter_type: str) -> AdapterSpec | None:
        return self._adapters.get(adapter_type)

    def list(self) -> list[AdapterSpec]:
        return list(self._adapters.values())

    def list_meta(self) -> list[dict[str, Any]]:
        return [spec.to_dict() for spec in self._adapters.values()]

    def create(self, bot_config: dict[str, Any], context: AdapterContext) -> PlatformAdapter:
        adapter_type = bot_config.get("type", "")
        spec = self.get(adapter_type)
        if spec is None:
            raise ValueError(f"Unknown adapter type: {adapter_type}")
        return spec.cls(bot_config, context)


registry = AdapterRegistry()
