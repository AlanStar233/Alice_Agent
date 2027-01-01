"""Lightweight local plugin system (manifest + Python setup hook)."""

from __future__ import annotations

import importlib.util
import json
import logging
import sys
import uuid
from pathlib import Path
from typing import Any

from alice_agent.core.agent.tools.base import Tool
from alice_agent.core.commands.base import CommandSpec
from alice_agent.core.commands.registry import command_registry

logger = logging.getLogger(__name__)


class PluginAPI:
    def __init__(
        self, manager: PluginManager, plugin_id: str, plugin_dir: Path, config: dict[str, Any]
    ) -> None:
        self._manager = manager
        self.plugin_id = plugin_id
        self.plugin_dir = plugin_dir
        self.data_dir = plugin_dir / "data"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.config = config
        self.logger = logging.getLogger(f"alice_agent.plugin.{plugin_id}")

    def register_tool(self, tool: Tool) -> None:
        self._manager._plugin_tools[self.plugin_id].append(tool)

    def register_command(self, spec: CommandSpec) -> None:
        spec.source = f"plugin:{self.plugin_id}"
        command_registry.register(spec)
        self._manager._plugin_commands[self.plugin_id].append(spec)

    def register_prompt_template(
        self,
        name: str,
        content: str,
        *,
        description: str = "",
        argument_hint: str = "",
    ) -> None:
        self._manager._plugin_templates[name] = {
            "name": name,
            "description": description,
            "argument_hint": argument_hint,
            "content": str(content or "").strip(),
            "updated_at": 0,
            "source": f"plugin:{self.plugin_id}",
        }
        self._manager._plugin_template_names[self.plugin_id].append(name)

    def register_before_tool_hook(self, hook: Any) -> None:
        self._manager._plugin_before_hooks.append(hook)

    def register_after_tool_hook(self, hook: Any) -> None:
        self._manager._plugin_after_hooks.append(hook)

    def register_provider_hook(
        self, *, before_request: Any = None, after_response: Any = None
    ) -> None:
        if before_request:
            self._manager._provider_before_hooks.append(before_request)
        if after_response:
            self._manager._provider_after_hooks.append(after_response)


class PluginManager:
    def __init__(
        self, config_manager: Any, tool_manager: Any = None, provider_manager: Any = None
    ) -> None:
        self.config_manager = config_manager
        self.tool_manager = tool_manager
        self.provider_manager = provider_manager
        self.plugins: dict[str, dict[str, Any]] = {}
        self._plugin_tools: dict[str, list[Tool]] = {}
        self._plugin_commands: dict[str, list[CommandSpec]] = {}
        self._plugin_templates: dict[str, dict[str, Any]] = {}
        self._plugin_template_names: dict[str, list[str]] = {}
        self._plugin_before_hooks: list[Any] = []
        self._plugin_after_hooks: list[Any] = []
        self._provider_before_hooks: list[Any] = []
        self._provider_after_hooks: list[Any] = []
        self.plugins_dir = Path(config_manager.data_dir) / "plugins"

    async def start(self) -> None:
        await self.reload()

    async def reload(self) -> None:
        self._unload_all()
        self.plugins_dir.mkdir(parents=True, exist_ok=True)
        for plugin_dir in sorted(self.plugins_dir.iterdir()):
            if not plugin_dir.is_dir():
                continue
            manifest_path = plugin_dir / "plugin.json"
            if not manifest_path.is_file():
                continue
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except Exception as exc:  # noqa: BLE001
                logger.warning("Invalid plugin manifest %s: %s", manifest_path, exc)
                continue
            plugin_id = str(manifest.get("id") or plugin_dir.name).strip()
            if not plugin_id:
                continue
            try:
                await self._load_plugin(plugin_id, plugin_dir, manifest)
            except Exception as exc:  # noqa: BLE001
                logger.exception("Failed to load plugin %s: %s", plugin_id, exc)
                self.plugins[plugin_id] = self._status_record(
                    plugin_id, plugin_dir, manifest, loaded=False, error=str(exc)
                )
        self._sync_tool_manager()

    def _unload_all(self) -> None:
        for plugin_id, specs in self._plugin_commands.items():
            for spec in specs:
                command_registry.unregister_source(f"plugin:{plugin_id}")
        for names in self._plugin_template_names.values():
            for name in names:
                self._plugin_templates.pop(name, None)
        self.plugins.clear()
        self._plugin_tools.clear()
        self._plugin_commands.clear()
        self._plugin_template_names.clear()
        self._plugin_before_hooks.clear()
        self._plugin_after_hooks.clear()
        self._provider_before_hooks.clear()
        self._provider_after_hooks.clear()
        self._sync_tool_manager()

    def _sync_tool_manager(self) -> None:
        if self.tool_manager is not None:
            self.tool_manager.plugin_manager = self
            self.tool_manager.set_plugin_hooks(self._plugin_before_hooks, self._plugin_after_hooks)
        if self.provider_manager is not None:
            self.provider_manager.set_external_hooks(
                self._provider_before_hooks, self._provider_after_hooks
            )

    def _config_for(
        self, plugin_id: str, plugin_dir: Path, manifest: dict[str, Any]
    ) -> dict[str, Any]:
        defaults: dict[str, Any] = dict(manifest.get("defaults") or {})
        for field in manifest.get("config_schema") or []:
            if isinstance(field, dict) and "key" in field:
                defaults.setdefault(str(field["key"]), field.get("default", ""))
        config_path = plugin_dir / "config.json"
        if config_path.is_file():
            try:
                loaded = json.loads(config_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    defaults.update(loaded)
            except Exception:
                pass
        return defaults

    async def _load_plugin(
        self, plugin_id: str, plugin_dir: Path, manifest: dict[str, Any]
    ) -> None:
        enabled = bool(manifest.get("enabled", True))
        record = self._status_record(plugin_id, plugin_dir, manifest, loaded=False)
        self.plugins[plugin_id] = record
        if not enabled:
            return
        config = self._config_for(plugin_id, plugin_dir, manifest)
        entry = str(manifest.get("entry") or "plugin.py")
        entry_path = plugin_dir / entry
        if not entry_path.is_file():
            return
        self._plugin_tools.setdefault(plugin_id, [])
        self._plugin_commands.setdefault(plugin_id, [])
        self._plugin_template_names.setdefault(plugin_id, [])
        api = PluginAPI(self, plugin_id, plugin_dir, config)
        module_name = f"alice_plugin_{plugin_id}_{uuid.uuid4().hex[:6]}"
        spec = importlib.util.spec_from_file_location(module_name, entry_path)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"无法加载插件入口: {entry_path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
        setup = getattr(module, "setup", None)
        if callable(setup):
            result = setup(api)
            if hasattr(result, "__await__"):
                await result
        record["loaded"] = True
        record["config"] = self._mask_config(config, manifest)
        record["tools"] = [tool.name for tool in self._plugin_tools[plugin_id]]
        record["commands"] = [cmd.name for cmd in self._plugin_commands[plugin_id]]

    @staticmethod
    def _mask_config(config: dict[str, Any], manifest: dict[str, Any]) -> dict[str, Any]:
        masked = dict(config)
        for field in manifest.get("config_schema") or []:
            if not isinstance(field, dict):
                continue
            key = str(field.get("key") or "")
            if key and (field.get("secret") or field.get("type") == "secret"):
                value = str(masked.get(key) or "")
                masked[key] = "********" if value else ""
        return masked

    def _status_record(
        self,
        plugin_id: str,
        plugin_dir: Path,
        manifest: dict[str, Any],
        *,
        loaded: bool,
        error: str = "",
    ) -> dict[str, Any]:
        config = self._config_for(plugin_id, plugin_dir, manifest)
        return {
            "id": plugin_id,
            "name": str(manifest.get("name") or plugin_id),
            "version": str(manifest.get("version") or "0.0.0"),
            "description": str(manifest.get("description") or ""),
            "enabled": bool(manifest.get("enabled", True)),
            "loaded": loaded,
            "error": error,
            "config": self._mask_config(config, manifest),
            "config_schema": list(manifest.get("config_schema") or []),
            "tools": [],
            "commands": [],
        }

    def build_tools(self) -> list[Tool]:
        tools: list[Tool] = []
        for items in self._plugin_tools.values():
            tools.extend(items)
        return tools

    def get_template(self, name: str) -> dict[str, Any] | None:
        return self._plugin_templates.get(name)

    def list_templates(self) -> list[dict[str, Any]]:
        return list(self._plugin_templates.values())

    def status(self) -> list[dict[str, Any]]:
        return list(self.plugins.values())

    def get_plugin(self, plugin_id: str) -> dict[str, Any] | None:
        return self.plugins.get(plugin_id)

    async def update_config(self, plugin_id: str, config: dict[str, Any]) -> dict[str, Any]:
        plugin = self.plugins.get(plugin_id)
        if plugin is None:
            raise KeyError(plugin_id)
        plugin_dir = self.plugins_dir / plugin_id
        manifest = json.loads((plugin_dir / "plugin.json").read_text(encoding="utf-8"))
        current = self._config_for(plugin_id, plugin_dir, manifest)
        # Preserve masked secrets from existing config if unchanged.
        for key, value in list(config.items()):
            if value == "********" and key in current:
                config[key] = current[key]
        merged = {**current, **config}
        self._sync_tool_manager()
        # Full reload is safe for local plugins and updates tools/commands/hooks.
        (plugin_dir / "config.json").write_text(
            json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        await self.reload()
        return self.plugins.get(plugin_id, plugin)

    async def set_enabled(self, plugin_id: str, enabled: bool) -> dict[str, Any]:
        plugin_dir = self.plugins_dir / plugin_id
        manifest_path = plugin_dir / "plugin.json"
        if not manifest_path.is_file():
            raise KeyError(plugin_id)
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["enabled"] = bool(enabled)
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        await self.reload()
        return self.plugins.get(plugin_id, {"id": plugin_id, "enabled": enabled})
