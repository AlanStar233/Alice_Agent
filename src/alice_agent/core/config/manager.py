"""Configuration loading, validation, secret masking and persistence."""

from __future__ import annotations

import copy
import os
import re
import secrets
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

from .schema import (
    ADAPTER_FIELDS,
    DEFAULT_CONFIG,
    SECTIONS,
    FieldSpec,
)

AGENT_POLICY_SECTIONS = {"content_safety", "rate_limit", "knowledge", "tools"}
MASK = "********"
_ENV_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")
_SECRET_KEY_HINTS = ("secret", "token", "password", "api_key", "aes_key")


def deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge patch into base (returns a new dict)."""
    result = copy.deepcopy(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def get_path(data: dict[str, Any], dotted: str, default: Any = None) -> Any:
    cur: Any = data
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


def set_path(data: dict[str, Any], dotted: str, value: Any) -> None:
    parts = dotted.split(".")
    cur = data
    for part in parts[:-1]:
        nxt = cur.get(part)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[part] = nxt
        cur = nxt
    cur[parts[-1]] = value


def _is_secret_name(key: str) -> bool:
    lower = key.lower()
    if lower in {
        "password",
        "password_hash",
        "secret",
        "secret_key",
        "token",
        "api_key",
        "encoding_aes_key",
        "aes_key",
        "authorization",
    }:
        return True
    return lower.endswith(("_secret", "_api_key", "_token", "_aes_key"))


class ConfigManager:
    """Loads YAML config, applies env expansion, validates and persists changes."""

    def __init__(
        self,
        root: Path | str | None = None,
        config_path: Path | str | None = None,
        data_dir: Path | str | None = None,
    ):
        self.root = (
            Path(root or os.environ.get("ALICE_AGENT_ROOT") or Path.cwd()).expanduser().resolve()
        )
        raw_data_dir = data_dir or os.environ.get("ALICE_AGENT_DATA_DIR")
        if raw_data_dir:
            data_path = Path(raw_data_dir).expanduser()
            if not data_path.is_absolute():
                data_path = self.root / data_path
            self.data_dir = data_path.resolve()
        else:
            self.data_dir = self.root / "data"
        self.config_path = (
            Path(config_path).expanduser().resolve()
            if config_path
            else self.data_dir / "config" / "config.yaml"
        )
        self._config: dict[str, Any] = {}
        self._listeners: list[Callable[[str], None]] = []

    # ---- lifecycle -----------------------------------------------------
    def load(self) -> dict[str, Any]:
        config = copy.deepcopy(DEFAULT_CONFIG)
        if self.config_path.exists():
            with self.config_path.open(encoding="utf-8") as fh:
                loaded = yaml.safe_load(fh) or {}
            if not isinstance(loaded, dict):
                raise ValueError("Config file root must be a mapping")
            config = deep_merge(config, loaded)
        # Expand ${ENV} references after merge so env vars can override defaults.
        self._config = _expand_env(config)
        return self._config

    def reload(self) -> dict[str, Any]:
        """Reload configuration from disk (e.g. after manual YAML edits)."""
        return self.load()

    def ensure_initialized(self) -> None:
        """Create default config file if missing and generate runtime secrets."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.config_path.exists():
            self._config = copy.deepcopy(DEFAULT_CONFIG)
            self._ensure_secrets()
            self.save()
        else:
            self.load()
            changed = self._ensure_secrets()
            if changed:
                self.save()

    def _ensure_secrets(self) -> bool:
        changed = False
        server = self._config.setdefault("server", {})
        if not server.get("secret_key"):
            # Keep env-managed secrets untouched; only generate for missing values.
            server["secret_key"] = secrets.token_urlsafe(32)
            changed = True
        return changed

    def save(self) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        payload = yaml.safe_dump(
            self._config, allow_unicode=True, sort_keys=False, default_flow_style=False
        )
        fd, tmp_name = tempfile.mkstemp(dir=self.config_path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
            os.replace(tmp_name, self.config_path)
        finally:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)

    def add_listener(self, listener: Callable[[str], None]) -> None:
        self._listeners.append(listener)

    def _notify(self, section: str) -> None:
        for listener in list(self._listeners):
            try:
                listener(section)
            except Exception:
                # Listener failures must not break config persistence.
                pass

    # ---- accessors -----------------------------------------------------
    @property
    def config(self) -> dict[str, Any]:
        if not self._config:
            self.load()
        return self._config

    def get(self, key: str, default: Any = None) -> Any:
        return get_path(self.config, key, default)

    def get_plain(self, section: str) -> dict[str, Any]:
        value = self.config.get(section)
        return copy.deepcopy(value) if isinstance(value, dict) else {}

    def get_masked(self, section: str) -> dict[str, Any]:
        return mask_secrets(self.config.get(section, {}), SECTIONS.get(section))

    def server_password_hash(self) -> str:
        return str(self.get("server.password_hash", "") or "")

    def set_password_hash(self, value: str) -> None:
        self.server_set("password_hash", value)

    def server_set(self, key: str, value: Any) -> None:
        self.config.setdefault("server", {})[key] = value
        self.save()

    # ---- validation ----------------------------------------------------
    def validate_section(self, section: str, data: Any) -> list[dict[str, str]]:
        errors: list[dict[str, str]] = []
        spec = SECTIONS.get(section)
        if spec is None or not isinstance(data, dict):
            return errors
        for field_spec in spec.fields:
            value = get_path(data, field_spec.key)
            if value is None:
                if field_spec.required:
                    errors.append({"field": field_spec.key, "message": "该字段必填"})
                continue
            errors.extend(_validate_value(field_spec, value, field_spec.key))
        return errors

    def _apply_defaults_for_section(self, section: str, value: dict[str, Any]) -> dict[str, Any]:
        spec = SECTIONS.get(section)
        if not spec:
            return value
        for field_spec in spec.fields:
            if get_path(value, field_spec.key) is None and field_spec.default is not None:
                set_path(value, field_spec.key, copy.deepcopy(field_spec.default))
        return value

    def update_section(self, section: str, patch: dict[str, Any]) -> dict[str, Any]:
        """Merge patch into a section, validate and persist.

        Secret fields masked as ``********`` keep their previous value.
        Returns the masked section.
        """
        if section not in SECTIONS:
            raise KeyError(f"Unknown config section: {section}")
        current = copy.deepcopy(self.config.get(section, {}))
        merged = deep_merge(current, patch)
        # Preserve existing secret values when client sends mask or omits secret.
        spec = SECTIONS.get(section)
        if spec and isinstance(merged, dict):
            _restore_masked_secrets(spec.fields, current, merged)
            merged = self._apply_defaults_for_section(section, merged)
            errors = self.validate_section(section, merged)
            if errors:
                raise ConfigValidationError(errors)
        self._config[section] = merged
        self.save()
        self._notify(section)
        return self.get_masked(section)

    # ---- per-bot memory policy -----------------------------------------
    def get_memory_agent_overrides(self) -> dict[str, dict[str, Any]]:
        raw = self.get("memory_agent_overrides", {}) or {}
        if not isinstance(raw, dict):
            return {}
        return {
            str(bot_id): copy.deepcopy(value)
            for bot_id, value in raw.items()
            if isinstance(value, dict)
        }

    def has_memory_agent_override(self, bot_id: str) -> bool:
        return str(bot_id) in self.get_memory_agent_overrides()

    def get_memory_config(self, bot_id: str | None = None) -> dict[str, Any]:
        base = copy.deepcopy(self.get("memory", {}) or {})
        if bot_id:
            override = self.get_memory_agent_overrides().get(str(bot_id))
            if isinstance(override, dict):
                base = deep_merge(base, override)
        return base

    def set_memory_agent_override(self, bot_id: str, values: dict[str, Any]) -> dict[str, Any]:
        clean_id = str(bot_id or "").strip()
        if not clean_id:
            raise ConfigValidationError([{"field": "bot_id", "message": "bot_id 不能为空"}])
        if self.get_bot(clean_id, masked=False) is None:
            raise KeyError(f"Bot not found: {clean_id}")
        payload = copy.deepcopy(values or {})
        if not isinstance(payload, dict):
            raise ConfigValidationError([{"field": "memory", "message": "配置必须是对象"}])
        errors = self.validate_section("memory", payload)
        if errors:
            raise ConfigValidationError(errors)
        fields = {field.key for field in SECTIONS["memory"].fields}
        clean_payload = {key: value for key, value in payload.items() if key in fields}
        overrides = self.get_memory_agent_overrides()
        overrides[clean_id] = clean_payload
        self._config["memory_agent_overrides"] = overrides
        self.save()
        self._notify("memory")
        return self.get_memory_config(clean_id)

    def clear_memory_agent_override(self, bot_id: str) -> dict[str, Any]:
        clean_id = str(bot_id or "").strip()
        overrides = self.get_memory_agent_overrides()
        overrides.pop(clean_id, None)
        self._config["memory_agent_overrides"] = overrides
        self.save()
        self._notify("memory")
        return self.get_memory_config(clean_id)

    # ---- per-bot agent config ------------------------------------------
    def get_bot_agent_overrides(self) -> dict[str, dict[str, Any]]:
        raw = self.get("agents.bot_overrides", {}) or {}
        if not isinstance(raw, dict):
            return {}
        return {
            str(bot_id): copy.deepcopy(value)
            for bot_id, value in raw.items()
            if isinstance(value, dict)
        }

    def has_bot_agent_override(self, bot_id: str) -> bool:
        return str(bot_id) in self.get_bot_agent_overrides()

    def get_profiles_config(self) -> dict[str, Any]:
        raw = self.get("profiles", {}) or {}
        return raw if isinstance(raw, dict) else {}

    def list_config_profiles(self) -> list[dict[str, Any]]:
        raw = self.get_profiles_config().get("profiles") or []
        return [item for item in raw if isinstance(item, dict)]

    def get_config_profile(self, profile_id: str) -> dict[str, Any] | None:
        clean = str(profile_id or "").strip()
        if not clean:
            return None
        for profile in self.list_config_profiles():
            if str(profile.get("id") or "").strip() == clean:
                return copy.deepcopy(profile)
        return None

    @staticmethod
    def _profile_agent_overrides(profile: dict[str, Any]) -> dict[str, Any]:
        overrides: dict[str, Any] = {}
        if str(profile.get("agent_name") or "").strip():
            overrides["name"] = str(profile.get("agent_name") or "").strip()
        if str(profile.get("model_id") or "").strip():
            overrides["model_id"] = str(profile.get("model_id") or "").strip()
        if str(profile.get("system_prompt") or "").strip():
            overrides["system_prompt"] = str(profile.get("system_prompt") or "")
        for key in ("reasoning_visible", "show_tool_progress"):
            value = str(profile.get(key) or "inherit").strip().lower()
            if value in {"show", "true", "1", "on"}:
                overrides[key] = True
            elif value in {"hide", "false", "0", "off"}:
                overrides[key] = False
        try:
            max_steps = int(profile.get("max_steps") or 0)
        except (TypeError, ValueError):
            max_steps = 0
        if max_steps > 0:
            overrides["max_steps"] = max_steps
        try:
            timeout = int(profile.get("tool_call_timeout") or 0)
        except (TypeError, ValueError):
            timeout = 0
        if timeout > 0:
            overrides["tool_call_timeout"] = timeout
        try:
            max_chars = int(profile.get("tool_result_max_chars"))
        except (TypeError, ValueError):
            max_chars = -1
        if max_chars >= 0:
            overrides["tool_result_max_chars"] = max_chars
        thinking = str(profile.get("thinking_level") or "inherit").strip().lower()
        if thinking in {"auto", "low", "medium", "high"}:
            overrides["thinking_level"] = thinking
        try:
            image_limit = int(profile.get("history_image_limit"))
        except (TypeError, ValueError):
            image_limit = -1
        if image_limit >= 0:
            overrides["history_image_limit"] = image_limit
        compaction = str(profile.get("compaction_enabled") or "inherit").strip().lower()
        if compaction in {"on", "true", "1", "enabled"}:
            overrides["compaction"] = {"enabled": True}
        elif compaction in {"off", "false", "0", "disabled"}:
            overrides["compaction"] = {"enabled": False}
        return overrides

    def resolve_config_profile(
        self,
        *,
        bot_id: str = "",
        umo: str = "",
        sender_id: str = "",
        group_id: str = "",
        message_type: str = "",
    ) -> dict[str, Any] | None:
        cfg = self.get_profiles_config()
        if not bool(cfg.get("enabled", True)):
            return None
        profiles = {
            str(item.get("id") or "").strip(): item
            for item in self.list_config_profiles()
            if str(item.get("id") or "").strip()
        }
        rules = [item for item in (cfg.get("rules") or []) if isinstance(item, dict)]
        ordered = sorted(
            enumerate(rules),
            key=lambda pair: (-int(pair[1].get("priority") or 0), pair[0]),
        )
        clean_bot = str(bot_id or "").strip()
        clean_umo = str(umo or "").strip()
        clean_sender = str(sender_id or "").strip()
        clean_group = str(group_id or "").strip()
        clean_type = str(message_type or "").strip().lower()
        for _, rule in ordered:
            if not bool(rule.get("enabled", True)):
                continue
            profile_id = str(rule.get("profile_id") or "").strip()
            profile = profiles.get(profile_id)
            if profile is None or not bool(profile.get("enabled", True)):
                continue
            if (
                str(rule.get("bot_id") or "").strip()
                and str(rule.get("bot_id")).strip() != clean_bot
            ):
                continue
            if str(rule.get("umo") or "").strip() and str(rule.get("umo")).strip() != clean_umo:
                continue
            prefix = str(rule.get("umo_prefix") or "").strip()
            if prefix and not clean_umo.startswith(prefix):
                continue
            if (
                str(rule.get("sender_id") or "").strip()
                and str(rule.get("sender_id")).strip() != clean_sender
            ):
                continue
            if (
                str(rule.get("group_id") or "").strip()
                and str(rule.get("group_id")).strip() != clean_group
            ):
                continue
            chat_type = str(rule.get("chat_type") or "any").strip().lower()
            if chat_type and chat_type != "any" and chat_type != clean_type:
                continue
            return {
                "profile": copy.deepcopy(profile),
                "rule": copy.deepcopy(rule),
                "source": "rule",
                "matched": True,
            }
        default_id = str(cfg.get("default_profile_id") or "").strip()
        if default_id:
            profile = profiles.get(default_id)
            if profile is not None and bool(profile.get("enabled", True)):
                return {
                    "profile": copy.deepcopy(profile),
                    "rule": None,
                    "source": "default",
                    "matched": True,
                }
        return None

    def get_agent_config(
        self, bot_id: str | None = None, profile_id: str | None = None
    ) -> dict[str, Any]:
        base = copy.deepcopy(self.get("agent", {}) or {})
        if profile_id:
            profile = self.get_config_profile(profile_id)
            if profile is not None and bool(profile.get("enabled", True)):
                base = deep_merge(base, self._profile_agent_overrides(profile))
        if bot_id:
            override = self.get_bot_agent_overrides().get(str(bot_id))
            if isinstance(override, dict):
                base = deep_merge(base, override)
        return base

    def set_bot_agent_override(self, bot_id: str, values: dict[str, Any]) -> dict[str, Any]:
        clean_id = str(bot_id or "").strip()
        if not clean_id:
            raise ConfigValidationError([{"field": "bot_id", "message": "bot_id 不能为空"}])
        if self.get_bot(clean_id, masked=False) is None:
            raise KeyError(f"Bot not found: {clean_id}")
        payload = copy.deepcopy(values or {})
        if not isinstance(payload, dict):
            raise ConfigValidationError([{"field": "agent", "message": "配置必须是对象"}])
        errors = self.validate_section("agent", payload)
        if errors:
            raise ConfigValidationError(errors)
        overrides = self.get_bot_agent_overrides()
        overrides[clean_id] = payload
        self._config.setdefault("agents", {})["bot_overrides"] = overrides
        self.save()
        self._notify("agents")
        return self.get_agent_config(clean_id)

    def clear_bot_agent_override(self, bot_id: str) -> dict[str, Any]:
        clean_id = str(bot_id or "").strip()
        overrides = self.get_bot_agent_overrides()
        overrides.pop(clean_id, None)
        self._config.setdefault("agents", {})["bot_overrides"] = overrides
        self.save()
        self._notify("agents")
        return self.get_agent_config(clean_id)

    # ---- subagents ------------------------------------------------------
    def get_subagents_config(self) -> dict[str, Any]:
        raw = self.get("subagents", {}) or {}
        return raw if isinstance(raw, dict) else {}

    def list_subagents(self, enabled_only: bool = True) -> list[dict[str, Any]]:
        raw = self.get_subagents_config().get("subagents") or []
        result: list[dict[str, Any]] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            if not str(item.get("id") or "").strip():
                continue
            if enabled_only and not bool(item.get("enabled", True)):
                continue
            result.append(copy.deepcopy(item))
        return result

    def get_subagent(self, subagent_id: str) -> dict[str, Any] | None:
        clean = str(subagent_id or "").strip()
        if not clean:
            return None
        for item in self.list_subagents(enabled_only=False):
            if str(item.get("id") or "").strip() == clean:
                return item
        return None

    # ---- generic per-Agent section policy overrides --------------------
    def get_agent_section_overrides(self, section: str) -> dict[str, dict[str, Any]]:
        raw = self.get("agent_overrides", {}) or {}
        if not isinstance(raw, dict):
            return {}
        section_map = raw.get(section) or {}
        if not isinstance(section_map, dict):
            return {}
        return {
            str(bot_id): copy.deepcopy(value)
            for bot_id, value in section_map.items()
            if isinstance(value, dict)
        }

    def has_agent_section_override(self, section: str, bot_id: str) -> bool:
        return str(bot_id) in self.get_agent_section_overrides(section)

    def get_section_config(self, section: str, bot_id: str | None = None) -> dict[str, Any]:
        base = copy.deepcopy(self.get(section, {}) or {})
        if bot_id:
            override = self.get_agent_section_overrides(section).get(str(bot_id))
            if isinstance(override, dict):
                base = deep_merge(base, override)
        return base

    def set_agent_section_override(
        self, section: str, bot_id: str, values: dict[str, Any]
    ) -> dict[str, Any]:
        if section not in AGENT_POLICY_SECTIONS:
            raise KeyError(f"Section does not support Agent overrides: {section}")
        clean_id = str(bot_id or "").strip()
        if not clean_id:
            raise ConfigValidationError([{"field": "bot_id", "message": "bot_id 不能为空"}])
        if self.get_bot(clean_id, masked=False) is None:
            raise KeyError(f"Bot not found: {clean_id}")
        payload = copy.deepcopy(values or {})
        if not isinstance(payload, dict):
            raise ConfigValidationError([{"field": section, "message": "配置必须是对象"}])
        errors = self.validate_section(section, payload)
        if errors:
            raise ConfigValidationError(errors)
        fields = {field.key for field in SECTIONS[section].fields}
        clean_payload = {key: value for key, value in payload.items() if key in fields}
        raw = self.get("agent_overrides", {}) or {}
        if not isinstance(raw, dict):
            raw = {}
        section_map = raw.get(section) or {}
        if not isinstance(section_map, dict):
            section_map = {}
        section_map[clean_id] = clean_payload
        raw[section] = section_map
        self._config["agent_overrides"] = raw
        self.save()
        self._notify(section)
        return self.get_section_config(section, clean_id)

    def clear_agent_section_override(self, section: str, bot_id: str) -> dict[str, Any]:
        if section not in AGENT_POLICY_SECTIONS:
            raise KeyError(f"Section does not support Agent overrides: {section}")
        clean_id = str(bot_id or "").strip()
        raw = self.get("agent_overrides", {}) or {}
        if isinstance(raw, dict):
            section_map = raw.get(section)
            if isinstance(section_map, dict):
                section_map = dict(section_map)
                section_map.pop(clean_id, None)
                raw = dict(raw)
                raw[section] = section_map
                self._config["agent_overrides"] = raw
                self.save()
                self._notify(section)
        return self.get_section_config(section, clean_id)

    # ---- group chat overrides ------------------------------------------
    def get_group_chat_agent_overrides(self) -> dict[str, dict[str, Any]]:
        raw = self.get("group_chat_agent_overrides", {}) or {}
        if not isinstance(raw, dict):
            return {}
        return {
            str(bot_id): copy.deepcopy(value)
            for bot_id, value in raw.items()
            if isinstance(value, dict)
        }

    def has_group_chat_agent_override(self, bot_id: str) -> bool:
        return str(bot_id) in self.get_group_chat_agent_overrides()

    def get_agent_group_chat_config(self, bot_id: str | None = None) -> dict[str, Any]:
        base = copy.deepcopy(self.get("group_chat", {}) or {})
        if bot_id:
            override = self.get_group_chat_agent_overrides().get(str(bot_id))
            if isinstance(override, dict):
                base = deep_merge(base, override)
        return base

    def set_group_chat_agent_override(self, bot_id: str, values: dict[str, Any]) -> dict[str, Any]:
        clean_id = str(bot_id or "").strip()
        if not clean_id:
            raise ConfigValidationError([{"field": "bot_id", "message": "bot_id 不能为空"}])
        if self.get_bot(clean_id, masked=False) is None:
            raise KeyError(f"Bot not found: {clean_id}")
        payload = copy.deepcopy(values or {})
        if not isinstance(payload, dict):
            raise ConfigValidationError([{"field": "group_chat", "message": "配置必须是对象"}])
        errors = self.validate_section("group_chat", payload)
        if errors:
            raise ConfigValidationError(errors)
        fields = {field.key for field in SECTIONS["group_chat"].fields}
        clean_payload = {key: value for key, value in payload.items() if key in fields}
        overrides = self.get_group_chat_agent_overrides()
        overrides[clean_id] = clean_payload
        self._config["group_chat_agent_overrides"] = overrides
        self.save()
        self._notify("group_chat")
        return self.get_agent_group_chat_config(clean_id)

    def clear_group_chat_agent_override(self, bot_id: str) -> dict[str, Any]:
        clean_id = str(bot_id or "").strip()
        overrides = self.get_group_chat_agent_overrides()
        overrides.pop(clean_id, None)
        self._config["group_chat_agent_overrides"] = overrides
        self.save()
        self._notify("group_chat")
        return self.get_agent_group_chat_config(clean_id)

    def get_group_chat_overrides(self) -> list[dict[str, Any]]:
        raw = self.get("group_chat_groups", []) or []
        if not isinstance(raw, list):
            return []
        return [copy.deepcopy(item) for item in raw if isinstance(item, dict)]

    @staticmethod
    def _normalize_group_override(payload: dict[str, Any]) -> dict[str, Any]:
        override = dict(payload or {})
        override_id = str(override.get("id") or "").strip()
        if not override_id:
            override_id = f"group-{secrets.token_hex(6)}"
        override["id"] = override_id
        override["name"] = str(override.get("name") or "").strip()
        override["enabled"] = bool(override.get("enabled", True))
        try:
            override["priority"] = int(override.get("priority") or 0)
        except (TypeError, ValueError) as exc:
            raise ConfigValidationError(
                [{"field": "priority", "message": "优先级必须是整数"}]
            ) from exc
        for key in (
            "umo",
            "umo_prefix",
            "group_id",
            "bot_id",
            "system_prompt",
            "model_id",
            "smart_reply_prompt",
        ):
            override[key] = str(override.get(key) or "").strip()
        reply_mode = str(override.get("reply_mode") or "inherit").strip().lower()
        if reply_mode not in {"inherit", "all", "mention", "keyword", "disabled"}:
            raise ConfigValidationError([{"field": "reply_mode", "message": "无效的群聊回复策略"}])
        override["reply_mode"] = reply_mode
        for key in ("reply_keywords", "wake_words"):
            raw_list = override.get(key) or []
            if isinstance(raw_list, str):
                raw_list = [raw_list]
            if not isinstance(raw_list, list):
                raise ConfigValidationError([{"field": key, "message": "必须是字符串列表"}])
            override[key] = [str(item).strip() for item in raw_list if str(item).strip()]
        try:
            cooldown = int(override.get("cooldown_seconds", -1))
        except (TypeError, ValueError) as exc:
            raise ConfigValidationError(
                [{"field": "cooldown_seconds", "message": "冷却时间必须是整数秒"}]
            ) from exc
        override["cooldown_seconds"] = max(-1, min(cooldown, 3600))
        try:
            proactivity = int(override.get("proactivity_percent", -1))
        except (TypeError, ValueError) as exc:
            raise ConfigValidationError(
                [{"field": "proactivity_percent", "message": "积极性必须是 0-100 的整数"}]
            ) from exc
        override["proactivity_percent"] = max(-1, min(proactivity, 100))
        return override

    def upsert_group_chat_override(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ConfigValidationError([{"field": "group", "message": "配置必须是对象"}])
        override = self._normalize_group_override(payload)
        overrides = self.get_group_chat_overrides()
        for idx, existing in enumerate(overrides):
            if str(existing.get("id") or "") == override["id"]:
                overrides[idx] = override
                break
        else:
            overrides.append(override)
        self._config["group_chat_groups"] = overrides
        self.save()
        self._notify("group_chat_groups")
        return copy.deepcopy(override)

    def delete_group_chat_override(self, override_id: str) -> bool:
        clean = str(override_id or "").strip()
        overrides = self.get_group_chat_overrides()
        kept = [item for item in overrides if str(item.get("id") or "") != clean]
        if len(kept) == len(overrides):
            return False
        self._config["group_chat_groups"] = kept
        self.save()
        self._notify("group_chat_groups")
        return True

    @staticmethod
    def _group_override_matches(
        override: dict[str, Any],
        *,
        umo: str,
        group_id: str,
        bot_id: str,
    ) -> bool:
        if not bool(override.get("enabled", True)):
            return False
        exact_umo = str(override.get("umo") or "").strip()
        if exact_umo and exact_umo != umo:
            return False
        prefix = str(override.get("umo_prefix") or "").strip()
        if prefix and not umo.startswith(prefix):
            return False
        exact_group = str(override.get("group_id") or "").strip()
        if exact_group and exact_group != group_id:
            return False
        exact_bot = str(override.get("bot_id") or "").strip()
        if exact_bot and exact_bot != bot_id:
            return False
        return True

    def get_group_chat_config(
        self,
        *,
        umo: str = "",
        group_id: str = "",
        bot_id: str = "",
    ) -> dict[str, Any]:
        base = self.get_agent_group_chat_config(str(bot_id or "") or None)
        overrides = self.get_group_chat_overrides()
        ordered = sorted(
            enumerate(overrides),
            key=lambda pair: (-int(pair[1].get("priority") or 0), pair[0]),
        )
        for _, override in ordered:
            if not self._group_override_matches(
                override, umo=str(umo or ""), group_id=str(group_id or ""), bot_id=str(bot_id or "")
            ):
                continue
            base["matched_group_override"] = str(override.get("id") or "")
            base["matched_group_name"] = str(override.get("name") or override.get("id") or "")
            mode = str(override.get("reply_mode") or "inherit").strip().lower()
            if mode and mode != "inherit":
                base["reply_mode"] = mode
            if override.get("reply_keywords"):
                base["reply_keywords"] = list(override.get("reply_keywords") or [])
            if override.get("wake_words"):
                base["wake_words"] = list(override.get("wake_words") or [])
            try:
                cooldown = int(override.get("cooldown_seconds", -1))
            except (TypeError, ValueError):
                cooldown = -1
            if cooldown >= 0:
                base["cooldown_seconds"] = cooldown
            if str(override.get("system_prompt") or "").strip():
                base["system_prompt"] = str(override.get("system_prompt") or "").strip()
            if str(override.get("model_id") or "").strip():
                base["model_id"] = str(override.get("model_id") or "").strip()
            try:
                proactivity = int(override.get("proactivity_percent", -1))
            except (TypeError, ValueError):
                proactivity = -1
            if proactivity >= 0:
                base["proactivity_percent"] = proactivity
            if str(override.get("smart_reply_prompt") or "").strip():
                base["smart_reply_prompt"] = str(override.get("smart_reply_prompt") or "").strip()
            break
        return base

    # ---- UMO / session aliases -----------------------------------------
    def get_umo_aliases(self) -> dict[str, str]:
        raw = self.get("aliases.umo", {}) or {}
        if not isinstance(raw, dict):
            return {}
        return {str(k): str(v) for k, v in raw.items() if str(v).strip()}

    def get_umo_alias(self, umo: str) -> str:
        return self.get_umo_aliases().get(str(umo), "")

    def format_umo_label(self, umo: str) -> str:
        alias = self.get_umo_alias(umo)
        return f"{alias}（{umo}）" if alias else str(umo)

    def set_umo_alias(self, umo: str, alias: str) -> dict[str, str]:
        aliases = dict(self.get_umo_aliases())
        clean_umo = str(umo or "").strip()
        clean_alias = str(alias or "").strip()
        if not clean_umo:
            raise ConfigValidationError([{"field": "umo", "message": "UMO 不能为空"}])
        if clean_alias:
            if len(clean_alias) > 80:
                raise ConfigValidationError([{"field": "alias", "message": "别名最多 80 个字符"}])
            aliases[clean_umo] = clean_alias
        else:
            aliases.pop(clean_umo, None)
        # Replace the whole mapping so deletions are persisted (deep merge would keep old keys).
        self._config.setdefault("aliases", {})["umo"] = aliases
        self.save()
        self._notify("aliases")
        return aliases

    # ---- bots CRUD -----------------------------------------------------
    def list_bots(self, masked: bool = True) -> list[dict[str, Any]]:
        bots = copy.deepcopy(self.config.get("bots", []) or [])
        if not masked:
            return bots
        for bot in bots:
            fields = ADAPTER_FIELDS.get(bot.get("type", ""), [])
            bot["config"] = mask_secrets(bot.get("config", {}), fields=fields)
        return bots

    def get_bot(self, bot_id: str, masked: bool = False) -> dict[str, Any] | None:
        for bot in self.list_bots(masked=masked):
            if bot.get("id") == bot_id:
                return bot
        return None

    def add_bot(self, payload: dict[str, Any]) -> dict[str, Any]:
        bot = self._normalize_bot(payload, existing=None)
        bots = self.config.setdefault("bots", [])
        if any(b.get("id") == bot["id"] for b in bots):
            raise ConfigValidationError([{"field": "id", "message": "机器人 ID 已存在"}])
        bots.append(bot)
        self.save()
        self._notify("bots")
        return self.get_bot(bot["id"], masked=True) or bot

    def update_bot(self, bot_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        bots = self.config.setdefault("bots", [])
        for idx, bot in enumerate(bots):
            if bot.get("id") != bot_id:
                continue
            updated = self._normalize_bot({**bot, **payload}, existing=bot)
            updated["id"] = bot_id
            # preserve secret fields masked by client
            old_cfg = bot.get("config", {})
            fields = ADAPTER_FIELDS.get(updated.get("type", ""), [])
            for field_spec in fields:
                if field_spec.secret and get_path(updated.get("config", {}), field_spec.key) in (
                    MASK,
                    None,
                ):
                    set_path(
                        updated.setdefault("config", {}),
                        field_spec.key,
                        get_path(old_cfg, field_spec.key, ""),
                    )
            bots[idx] = updated
            self.save()
            self._notify("bots")
            return self.get_bot(bot_id, masked=True) or updated
        raise KeyError(f"Bot not found: {bot_id}")

    def delete_bot(self, bot_id: str) -> None:
        bots = self.config.setdefault("bots", [])
        new_bots = [b for b in bots if b.get("id") != bot_id]
        if len(new_bots) == len(bots):
            raise KeyError(f"Bot not found: {bot_id}")
        self._config["bots"] = new_bots
        self.save()
        self._notify("bots")

    def _normalize_bot(
        self, payload: dict[str, Any], existing: dict[str, Any] | None
    ) -> dict[str, Any]:
        errors: list[dict[str, str]] = []
        bot_id = str(payload.get("id") or "").strip()
        bot_type = str(payload.get("type") or "").strip()
        if not bot_id:
            errors.append({"field": "id", "message": "ID 必填"})
        if not bot_type:
            errors.append({"field": "type", "message": "Adapter 类型必填"})
        fields = ADAPTER_FIELDS.get(bot_type)
        if fields is None:
            errors.append({"field": "type", "message": f"未知 Adapter 类型: {bot_type}"})
            fields = []
        cfg = copy.deepcopy(payload.get("config") or {})
        if not isinstance(cfg, dict):
            errors.append({"field": "config", "message": "config 必须是对象"})
            cfg = {}
        if existing is None:
            for field_spec in fields:
                if get_path(cfg, field_spec.key) is None and field_spec.default is not None:
                    set_path(cfg, field_spec.key, copy.deepcopy(field_spec.default))
        for field_spec in fields:
            value = get_path(cfg, field_spec.key)
            if value is not None:
                errors.extend(_validate_value(field_spec, value, f"config.{field_spec.key}"))
            elif field_spec.required:
                errors.append({"field": f"config.{field_spec.key}", "message": "该字段必填"})
        if errors:
            raise ConfigValidationError(errors)
        return {
            "id": bot_id,
            "type": bot_type,
            "name": str(
                payload.get("name")
                or payload.get("config", {}).get("wecom_ai_bot_name")
                or payload.get("config", {}).get("display_name")
                or bot_id
            ),
            "enable": bool(payload.get("enable", True)),
            "config": cfg,
        }

    # ---- schema export -------------------------------------------------
    def export_schema(self, section: str | None = None) -> dict[str, Any]:
        from .schema import schema_to_dict

        schema = schema_to_dict()
        if section:
            if section not in schema:
                raise KeyError(f"Unknown config section: {section}")
            return schema[section]
        return schema


class ConfigValidationError(Exception):
    """Raised when config validation fails; carries field-level errors."""

    def __init__(self, errors: list[dict[str, str]]):
        super().__init__("Configuration validation failed")
        self.errors = errors


def _restore_masked_secrets(fields: list[FieldSpec], old: Any, new: Any) -> None:
    """Keep previous secret values when the client echoes back MASK."""
    if not isinstance(new, dict) or not isinstance(old, dict):
        return
    for field_spec in fields:
        new_value = get_path(new, field_spec.key)
        if field_spec.secret:
            if new_value == MASK:
                set_path(new, field_spec.key, get_path(old, field_spec.key, ""))
        elif field_spec.item_fields and isinstance(new_value, list):
            old_items = get_path(old, field_spec.key)
            if not isinstance(old_items, list):
                continue
            old_by_id = {
                str(item.get("id")): item
                for item in old_items
                if isinstance(item, dict) and item.get("id") is not None
            }
            for idx, item in enumerate(new_value):
                if not isinstance(item, dict):
                    continue
                old_item = (
                    old_by_id.get(str(item.get("id"))) if item.get("id") is not None else None
                )
                if old_item is None and idx < len(old_items):
                    old_item = old_items[idx]
                if isinstance(old_item, dict):
                    _restore_masked_secrets(field_spec.item_fields, old_item, item)
        elif field_spec.type == "dict" and isinstance(new_value, dict):
            old_value = get_path(old, field_spec.key)
            if isinstance(old_value, dict):
                for key, value in list(new_value.items()):
                    if value == MASK and key in old_value:
                        new_value[key] = old_value[key]


def _validate_value(field_spec: FieldSpec, value: Any, field_path: str) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    t = field_spec.type
    if t in ("string", "textarea", "secret"):
        if not isinstance(value, str):
            errors.append({"field": field_path, "message": "必须是字符串"})
    elif t == "int":
        if not isinstance(value, int) or isinstance(value, bool):
            errors.append({"field": field_path, "message": "必须是整数"})
        else:
            errors.extend(_range_errors(field_spec, value, field_path))
    elif t == "float":
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            errors.append({"field": field_path, "message": "必须是数字"})
        else:
            errors.extend(_range_errors(field_spec, float(value), field_path))
    elif t == "bool":
        if not isinstance(value, bool):
            errors.append({"field": field_path, "message": "必须是布尔值"})
    elif t == "select":
        valid = {str(o.value) for o in field_spec.options or []}
        if valid and str(value) not in valid:
            errors.append({"field": field_path, "message": f"必须是 {sorted(valid)} 之一"})
    elif t == "list":
        if not isinstance(value, list):
            errors.append({"field": field_path, "message": "必须是列表"})
        else:
            if field_spec.item_fields:
                for idx, item in enumerate(value):
                    if not isinstance(item, dict):
                        errors.append({"field": f"{field_path}[{idx}]", "message": "必须是对象"})
                        continue
                    for sub in field_spec.item_fields:
                        sub_val = get_path(item, sub.key)
                        if sub_val is None:
                            if sub.required:
                                errors.append(
                                    {
                                        "field": f"{field_path}[{idx}].{sub.key}",
                                        "message": "该字段必填",
                                    }
                                )
                            continue
                        errors.extend(
                            _validate_value(sub, sub_val, f"{field_path}[{idx}].{sub.key}")
                        )
            elif field_spec.item_type == "string":
                for idx, item in enumerate(value):
                    if not isinstance(item, str):
                        errors.append({"field": f"{field_path}[{idx}]", "message": "必须是字符串"})
    elif t == "dict":
        if not isinstance(value, dict):
            errors.append({"field": field_path, "message": "必须是对象"})
    return errors


def _range_errors(field_spec: FieldSpec, value: float, field_path: str) -> list[dict[str, str]]:
    errors = []
    if field_spec.minimum is not None and value < field_spec.minimum:
        errors.append({"field": field_path, "message": f"不能小于 {field_spec.minimum}"})
    if field_spec.maximum is not None and value > field_spec.maximum:
        errors.append({"field": field_path, "message": f"不能大于 {field_spec.maximum}"})
    return errors


def mask_secrets(value: Any, section: Any = None, fields: list[FieldSpec] | None = None) -> Any:
    """Return a masked deep copy; secret values are replaced by MASK."""
    masked = copy.deepcopy(value)
    if fields is None and section is not None:
        fields = section.fields
    if fields:
        for field_spec in fields:
            if field_spec.secret:
                current = get_path(masked, field_spec.key)
                if current:
                    set_path(masked, field_spec.key, MASK)
                elif current == "":
                    set_path(masked, field_spec.key, "")
            elif field_spec.item_fields and isinstance(get_path(masked, field_spec.key), list):
                items = get_path(masked, field_spec.key)
                for item in items:
                    if isinstance(item, dict):
                        for sub in field_spec.item_fields:
                            if sub.secret and get_path(item, sub.key):
                                set_path(item, sub.key, MASK)
    _mask_generic(masked)
    return masked


def _mask_generic(value: Any) -> None:
    """Recursively mask values under secret-looking keys in dicts/lists."""
    if isinstance(value, dict):
        for key, val in list(value.items()):
            if isinstance(val, str) and val and _is_secret_name(str(key)):
                value[key] = MASK
            else:
                _mask_generic(val)
    elif isinstance(value, list):
        for item in value:
            _mask_generic(item)


def _expand_env(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _expand_env(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_expand_env(v) for v in value]
    if isinstance(value, str):

        def repl(match: re.Match[str]) -> str:
            name, default = match.group(1), match.group(2)
            return os.environ.get(name, default or "")

        return _ENV_RE.sub(repl, value)
    return value
