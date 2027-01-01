"""FastAPI dashboard: auth, config schema APIs, bots, sessions, traces, SSE, webhooks."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import mimetypes
import re
import secrets
import shutil
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Query, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    StreamingResponse,
)

from alice_agent import __version__
from alice_agent.core.agent.context_store import (
    CONTEXT_FILE_TYPES,
    ContextFileStore,
    ensure_bot_context_files,
)
from alice_agent.core.agent.memory import memory_expires_at
from alice_agent.core.chat.service import ChatServiceError
from alice_agent.core.config.manager import AGENT_POLICY_SECTIONS, MASK, ConfigValidationError
from alice_agent.core.config.schema import SECTIONS
from alice_agent.core.mcp.manager import test_mcp_server
from alice_agent.core.platform.registry import registry
from alice_agent.core.skills.loader import (
    discover_skills,
    list_skill_files,
    read_skill_file,
)
from alice_agent.core.utils.identifiers import validate_identifier
from alice_agent.dashboard.auth import COOKIE_NAME, AuthManager, hash_password
from alice_agent.dashboard.helpers import (
    API_KEY_SCOPES,
    PROVIDER_SOURCE_TEMPLATES,
    ApiError,
    _hash_api_key,
    expand_truncated_tool_messages,
    fail,
    ok,
)
from alice_agent.dashboard.schemas import (
    AliasPayload,
    ApiKeyPayload,
    AuthBody,
    BotPayload,
    ContextFilePayload,
    CronJobPayload,
    KnowledgeBasePayload,
    KnowledgeDocumentPayload,
    KnowledgeExternalTestPayload,
    KnowledgeSearchPayload,
    McpTestPayload,
    MemoryPayload,
    MemoryUpdatePayload,
    OnboardingBotPayload,
    OnboardingDefaultModelPayload,
    OnboardingModelPayload,
    OnboardingProviderModelsPayload,
    OpenChatPayload,
    ProactivePushPayload,
    ProjectPayload,
    ProviderTestPayload,
    SimulatePayload,
    SkillImportPayload,
)

logger = logging.getLogger(__name__)


def create_app(alice_app: Any, *, static_dir: Path | None = None) -> FastAPI:
    auth = AuthManager(alice_app.config_manager)
    import os

    env_static = os.environ.get("ALICE_AGENT_STATIC_DIR", "").strip()
    dist_dir = Path(
        static_dir
        or (Path(env_static) if env_static else None)
        or Path(__file__).resolve().parent.parent.parent.parent / "dashboard" / "dist"
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await alice_app.initialize()
        try:
            yield
        finally:
            await alice_app.stop()

    app = FastAPI(title="Alice_Agent", version=__version__, lifespan=lifespan)

    @app.middleware("http")
    async def audit_mutation_middleware(request: Request, call_next):
        response = await call_next(request)
        method = request.method.upper()
        path = request.url.path
        if method in {"POST", "PUT", "PATCH", "DELETE"} and path.startswith("/api/v1/"):
            actor = "anonymous"
            token = request.cookies.get(COOKIE_NAME)
            if token:
                payload = auth.tokens.verify(token)
                if payload:
                    actor = str(payload.get("sub") or "admin")
            if actor == "anonymous":
                raw_key = _extract_api_key(request)
                if raw_key:
                    key_row = await alice_app.store.find_api_key_by_hash(_hash_api_key(raw_key))
                    if key_row:
                        actor = f"api:{key_row.get('name') or key_row.get('id')}"
            try:
                await alice_app.store.record_audit(
                    f"{method} {path}",
                    target=path,
                    detail={
                        "method": method,
                        "path": path,
                        "status": response.status_code,
                    },
                    actor=actor,
                    ip=request.client.host if request.client else "",
                )
            except Exception:
                logger.debug("Failed to record audit log", exc_info=True)
        return response

    # ---- error handling -------------------------------------------------
    @app.exception_handler(ApiError)
    async def handle_api_error(_: Request, exc: ApiError) -> JSONResponse:
        return fail(exc.status_code, exc.message, exc.code, exc.details)

    @app.exception_handler(ConfigValidationError)
    async def handle_config_error(_: Request, exc: ConfigValidationError) -> JSONResponse:
        return fail(422, "配置校验失败", "validation_error", exc.errors)

    @app.exception_handler(RequestValidationError)
    async def handle_request_validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        return fail(422, "请求参数校验失败", "request_validation_error", exc.errors())

    @app.exception_handler(Exception)
    async def handle_unexpected(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled API error")
        return fail(500, f"服务器内部错误: {exc}", "internal_error")

    # ---- auth dependency ------------------------------------------------
    def current_admin(request: Request) -> str:
        token = request.cookies.get(COOKIE_NAME)
        if not token:
            raise ApiError(401, "未登录", code="unauthorized")
        payload = auth.tokens.verify(token)
        if not payload:
            raise ApiError(401, "登录已过期，请重新登录", code="unauthorized")
        return str(payload.get("sub") or "")

    def set_session_cookie(response: Response, username: str) -> None:
        token = auth.tokens.create(username)
        response.set_cookie(
            COOKIE_NAME,
            token,
            httponly=True,
            samesite="lax",
            max_age=7 * 24 * 3600,
            path="/",
        )

    def _extract_api_key(request: Request) -> str:
        header = request.headers.get("authorization") or ""
        if header.lower().startswith("bearer "):
            return header[7:].strip()
        return (request.headers.get("x-api-key") or "").strip()

    def require_scope(scope: str | None):
        async def dependency(request: Request) -> dict[str, Any]:
            token = request.cookies.get(COOKIE_NAME)
            if token:
                payload = auth.tokens.verify(token)
                if payload:
                    return {
                        "username": str(payload.get("sub") or "admin"),
                        "via": "session",
                        "scopes": ["*"],
                        "key_id": "",
                    }
            raw_key = _extract_api_key(request)
            if not raw_key:
                raise ApiError(401, "未登录或缺少 API Key", code="unauthorized")
            row = await alice_app.store.find_api_key_by_hash(_hash_api_key(raw_key))
            if row is None:
                raise ApiError(401, "API Key 无效", code="invalid_api_key")
            if row.get("revoked_at"):
                raise ApiError(401, "API Key 已吊销", code="api_key_revoked")
            scopes = [str(item) for item in (row.get("scopes") or [])]
            if scope and "*" not in scopes and scope not in scopes:
                raise ApiError(
                    403,
                    f"API Key 缺少 `{scope}` 权限",
                    code="insufficient_scope",
                    details={"required": scope, "scopes": scopes},
                )
            now = time.time()
            if now - float(row.get("last_used_at") or 0) > 60:
                await alice_app.store.touch_api_key(str(row.get("id") or ""))
            return {
                "username": f"api:{row.get('name') or row.get('id')}",
                "via": "api_key",
                "scopes": scopes,
                "key_id": str(row.get("id") or ""),
            }

        return dependency

    # ---- public health / auth ------------------------------------------
    @app.get("/api/v1/health")
    async def health() -> JSONResponse:
        return ok(
            {
                "status": "ok",
                "version": __version__,
                "bots": len(alice_app.platform_manager.adapters),
            }
        )

    @app.get("/api/v1/auth/status")
    async def auth_status() -> JSONResponse:
        return ok({"initialized": auth.initialized, "username": auth.username})

    @app.post("/api/v1/auth/setup")
    async def auth_setup(body: AuthBody) -> JSONResponse:
        if auth.initialized:
            raise ApiError(409, "管理员密码已设置", code="already_initialized")
        if len(body.password) < 6:
            raise ApiError(422, "密码至少 6 位", code="weak_password")
        alice_app.config_manager.set_password_hash(hash_password(body.password))
        response = ok({"username": auth.username})
        set_session_cookie(response, auth.username)
        return response

    @app.post("/api/v1/auth/login")
    async def auth_login(body: AuthBody) -> JSONResponse:
        if not auth.initialized:
            raise ApiError(409, "请先初始化管理员密码", code="not_initialized")
        username = body.username or auth.username
        if not auth.verify_credentials(username, body.password):
            raise ApiError(401, "用户名或密码错误", code="invalid_credentials")
        response = ok({"username": username})
        set_session_cookie(response, username)
        return response

    @app.post("/api/v1/auth/logout")
    async def auth_logout() -> JSONResponse:
        response = ok({"logged_out": True})
        response.delete_cookie(COOKIE_NAME, path="/")
        return response

    @app.get("/api/v1/auth/me")
    async def auth_me(username: str = Depends(current_admin)) -> JSONResponse:
        return ok({"username": username})

    # ---- API keys / Open API auth ---------------------------------------
    @app.get("/api/v1/api-keys")
    async def api_keys_list(_: str = Depends(current_admin)) -> JSONResponse:
        return ok(
            {
                "keys": await alice_app.store.list_api_keys(),
                "scopes": API_KEY_SCOPES,
            }
        )

    @app.post("/api/v1/api-keys")
    async def api_keys_create(
        body: ApiKeyPayload, username: str = Depends(current_admin)
    ) -> JSONResponse:
        name = body.name.strip()
        if not name:
            raise ApiError(422, "名称不能为空", code="validation_error")
        scopes: list[str] = []
        for item in body.scopes or []:
            clean = str(item).strip()
            if clean not in API_KEY_SCOPES:
                raise ApiError(422, f"不支持的 scope: {clean}", code="validation_error")
            if clean not in scopes:
                scopes.append(clean)
        if not scopes:
            raise ApiError(422, "至少选择一个权限范围", code="validation_error")
        if "*" in scopes:
            scopes = ["*"]
        raw_key = f"ak_{secrets.token_urlsafe(32)}"
        prefix = raw_key[:14]
        created = await alice_app.store.create_api_key(
            name, prefix, _hash_api_key(raw_key), scopes, created_by=username
        )
        return ok({**created, "key": raw_key})

    @app.post("/api/v1/api-keys/{key_id}/revoke")
    async def api_keys_revoke(key_id: str, _: str = Depends(current_admin)) -> JSONResponse:
        found = await alice_app.store.revoke_api_key(key_id)
        if not found:
            raise ApiError(404, "API Key 不存在", code="not_found")
        return ok({"revoked": key_id})

    @app.delete("/api/v1/api-keys/{key_id}")
    async def api_keys_delete(key_id: str, _: str = Depends(current_admin)) -> JSONResponse:
        found = await alice_app.store.delete_api_key(key_id)
        if not found:
            raise ApiError(404, "API Key 不存在", code="not_found")
        return ok({"deleted": key_id})

    # ---- onboarding -----------------------------------------------------
    def _onboarding_status() -> dict[str, Any]:
        providers_cfg = alice_app.config_manager.get_masked("providers") or {}
        sources = [s for s in (providers_cfg.get("sources") or []) if isinstance(s, dict)]
        models = [m for m in (providers_cfg.get("models") or []) if isinstance(m, dict)]
        chat_models = [
            m
            for m in models
            if m.get("enable", True) and str(m.get("model_type") or "chat") == "chat"
        ]
        default_model = str(providers_cfg.get("default_model") or "")
        default_valid = any(str(m.get("id") or "") == default_model for m in chat_models)
        bots = alice_app.config_manager.list_bots(masked=True)
        enabled_bots = [b for b in bots if b.get("enable", True)]
        online_bots = [
            b
            for b in alice_app.platform_manager.list_status()
            if b.get("status", {}).get("state") == "connected"
        ]
        admin_ready = bool(alice_app.config_manager.server_password_hash())
        model_ready = bool(chat_models) and default_valid
        bot_ready = bool(enabled_bots)
        minimum_ready = admin_ready and model_ready
        return {
            "admin_ready": admin_ready,
            "model_ready": model_ready,
            "bot_ready": bot_ready,
            "webchat_ready": model_ready,
            "minimum_ready": minimum_ready,
            "providers": {
                "sources": len(sources),
                "chat_models": len(chat_models),
                "default_model": default_model,
                "default_valid": default_valid,
                "available_models": [
                    {
                        "id": str(m.get("id") or ""),
                        "model": str(m.get("model") or ""),
                        "provider_source_id": str(m.get("provider_source_id") or ""),
                    }
                    for m in chat_models
                ],
            },
            "bots": {
                "total": len(bots),
                "enabled": len(enabled_bots),
                "online": len(online_bots),
                "items": [
                    {
                        "id": str(b.get("id") or ""),
                        "name": str(b.get("name") or b.get("id") or ""),
                        "type": str(b.get("type") or ""),
                        "enable": bool(b.get("enable", True)),
                    }
                    for b in bots
                ],
            },
            "checks": [
                {
                    "id": "admin",
                    "label": "管理员账户",
                    "ready": admin_ready,
                    "optional": False,
                    "detail": "已完成管理员密码初始化" if admin_ready else "尚未设置管理员密码",
                },
                {
                    "id": "model",
                    "label": "对话模型",
                    "ready": model_ready,
                    "optional": False,
                    "detail": (
                        f"默认模型 {default_model}"
                        if model_ready
                        else (
                            "已添加模型但尚未设置可用默认模型"
                            if chat_models
                            else "尚未配置可用的对话模型"
                        )
                    ),
                },
                {
                    "id": "bot",
                    "label": "消息渠道",
                    "ready": bot_ready,
                    "optional": True,
                    "detail": (
                        f"已配置 {len(enabled_bots)} 个机器人实例"
                        if bot_ready
                        else "未配置机器人；可先使用内置实时聊天（WebChat）"
                    ),
                },
                {
                    "id": "webchat",
                    "label": "Web 实时聊天",
                    "ready": model_ready,
                    "optional": False,
                    "detail": "配置模型后即可直接使用实时聊天",
                },
            ],
            "data_dir": str(alice_app.config_manager.data_dir),
            "config_path": str(alice_app.config_manager.config_path),
        }

    @app.get("/api/v1/onboarding/status")
    async def onboarding_status(_: str = Depends(current_admin)) -> JSONResponse:
        return ok(_onboarding_status())

    @app.post("/api/v1/onboarding/provider-models")
    async def onboarding_provider_models(
        body: OnboardingProviderModelsPayload, _: str = Depends(current_admin)
    ) -> JSONResponse:
        source_id = body.source_id.strip() or "openai"
        api_base = body.api_base.strip()
        if not api_base:
            raise ApiError(422, "请先填写 API Base", code="validation_error")
        sources, _, _ = _providers_plain()
        existing = next((s for s in sources if s.get("id") == source_id), None)
        old_secret = str((existing or {}).get("api_key") or "")
        old_headers = (existing or {}).get("headers")
        api_key = body.api_key.strip()
        if api_key == MASK:
            api_key = old_secret
        headers = body.headers if body.headers is not None else old_headers
        if not isinstance(headers, dict):
            headers = {}
        clean_headers = {
            str(key).strip(): str(value) for key, value in headers.items() if str(key).strip()
        }
        source_config = {
            "id": source_id,
            "type": "openai_compatible",
            "api_base": api_base,
            "api_key": api_key or old_secret,
            "headers": clean_headers,
            "stream_options": False,
            "timeout": 120,
            "enable": True,
            **(existing or {}),
        }
        source_config.update(
            {
                "api_base": api_base,
                "api_key": api_key or old_secret,
                "headers": clean_headers,
                "enable": True,
            }
        )
        try:
            rows = await alice_app.provider_manager.list_models_for_config(source_config)
        except Exception as exc:  # noqa: BLE001
            raise ApiError(400, f"获取模型列表失败: {exc}", code="fetch_models_failed") from exc
        models = [
            {
                "id": str(row.get("id") or ""),
                "type": str(row.get("type") or ""),
                "api_base": str(row.get("api_base") or ""),
            }
            for row in rows
            if str(row.get("id") or "").strip()
        ]
        return ok({"models": models, "count": len(models), "provider_source_id": source_id})

    @app.post("/api/v1/onboarding/model")
    async def onboarding_model(
        body: OnboardingModelPayload, _: str = Depends(current_admin)
    ) -> JSONResponse:
        source_id = body.source_id.strip()
        api_base = body.api_base.strip()
        model_name = body.model.strip()
        api_key = body.api_key.strip()
        try:
            source_id = validate_identifier(source_id, label="供应商源 ID")
        except ValueError as exc:
            raise ApiError(422, str(exc), code="validation_error") from exc
        if not api_base:
            raise ApiError(422, "API Base 必填", code="validation_error")
        if not model_name:
            raise ApiError(422, "模型名必填", code="validation_error")
        context_tokens = max(1000, min(int(body.context_tokens or 128000), 2000000))
        sources, models, _ = _providers_plain()
        existing_source = next((s for s in sources if s.get("id") == source_id), None)
        old_secret = str((existing_source or {}).get("api_key") or "")
        old_headers = (existing_source or {}).get("headers")
        if api_key == MASK:
            api_key = old_secret
        headers = body.headers if body.headers is not None else old_headers
        if not isinstance(headers, dict):
            headers = {}
        clean_headers = {
            str(key).strip(): str(value) for key, value in headers.items() if str(key).strip()
        }
        source_entry = {
            "id": source_id,
            "type": "openai_compatible",
            "api_base": api_base,
            "api_key": api_key or old_secret,
            "headers": clean_headers,
            "stream_options": False,
            "timeout": 120,
            "enable": True,
            **(existing_source or {}),
        }
        source_entry.update(
            {
                "id": source_id,
                "type": "openai_compatible",
                "api_base": api_base,
                "api_key": api_key or old_secret,
                "headers": clean_headers,
                "enable": True,
            }
        )
        if existing_source is None:
            sources.append(source_entry)
        else:
            idx = sources.index(existing_source)
            sources[idx] = source_entry
        model_id = f"{source_id}/{model_name}"
        existing_model = next((m for m in models if m.get("id") == model_id), None)
        model_entry = {
            "id": model_id,
            "provider_source_id": source_id,
            "model": model_name,
            "model_type": "chat",
            "enable": True,
            "max_context_tokens": context_tokens,
            "reasoning": False,
            "timeout": 0,
            "custom_extra_body": {},
            **(existing_model or {}),
        }
        model_entry.update(
            {
                "id": model_id,
                "provider_source_id": source_id,
                "model": model_name,
                "model_type": "chat",
                "enable": True,
                "max_context_tokens": context_tokens,
            }
        )
        if existing_model is None:
            models.append(model_entry)
        else:
            models[models.index(existing_model)] = model_entry
        alice_app.config_manager.update_section(
            "providers",
            {"sources": sources, "models": models, "default_model": model_id},
        )
        if alice_app.hub is not None:
            alice_app.hub.publish("config_changed", {"section": "providers"})
        return ok({"model_id": model_id, **_onboarding_status()})

    @app.post("/api/v1/onboarding/default-model")
    async def onboarding_default_model(
        body: OnboardingDefaultModelPayload, _: str = Depends(current_admin)
    ) -> JSONResponse:
        model_id = body.model_id.strip()
        _, models, _ = _providers_plain()
        enabled_chat_ids = [
            str(m.get("id"))
            for m in models
            if m.get("enable", True)
            and m.get("id")
            and str(m.get("model_type") or "chat") == "chat"
        ]
        if not model_id or model_id not in enabled_chat_ids:
            raise ApiError(422, f"模型不存在或未启用: {model_id}", code="validation_error")
        alice_app.config_manager.update_section("providers", {"default_model": model_id})
        if alice_app.hub is not None:
            alice_app.hub.publish("config_changed", {"section": "providers"})
        return ok(_onboarding_status())

    @app.post("/api/v1/onboarding/bot")
    async def onboarding_bot(
        body: OnboardingBotPayload, _: str = Depends(current_admin)
    ) -> JSONResponse:
        bot_id = body.id.strip()
        wecom_bot_id = body.bot_id.strip()
        secret = body.secret.strip()
        try:
            bot_id = validate_identifier(bot_id, label="机器人实例 ID")
        except ValueError as exc:
            raise ApiError(422, str(exc), code="validation_error") from exc
        if not wecom_bot_id:
            raise ApiError(422, "BotID 必填", code="validation_error")
        if not secret:
            raise ApiError(422, "Secret 必填", code="validation_error")
        payload = {
            "id": bot_id,
            "type": "wecom_ai_bot",
            "name": body.name.strip() or bot_id,
            "enable": bool(body.enable),
            "config": {
                "connection_mode": "long_connection",
                "wecom_ai_bot_name": body.name.strip() or bot_id,
                "bot_id": wecom_bot_id,
                "secret": secret,
            },
        }
        try:
            bot = alice_app.config_manager.add_bot(payload)
        except ConfigValidationError as exc:
            raise ApiError(
                422, "配置校验失败", code="validation_error", details=exc.errors
            ) from exc
        try:
            ensure_bot_context_files(alice_app.config_manager.data_dir, bot_id)
        except (OSError, ValueError):
            pass
        started = False
        start_error = ""
        if bot.get("enable", True):
            try:
                await alice_app.platform_manager.start_bot(bot_id)
                started = True
            except Exception as exc:  # noqa: BLE001
                start_error = str(exc)
        status = next(
            (item for item in alice_app.platform_manager.list_status() if item["id"] == bot_id),
            bot,
        )
        return ok(
            {
                "bot": status,
                "started": started,
                "start_error": start_error,
                **_onboarding_status(),
            }
        )

    # ---- meta -----------------------------------------------------------
    @app.get("/api/v1/meta/config-schema")
    async def meta_config_schema(
        section: str | None = None, _: str = Depends(current_admin)
    ) -> JSONResponse:
        try:
            return ok(alice_app.config_manager.export_schema(section))
        except KeyError as exc:
            raise ApiError(404, str(exc), code="not_found") from exc

    @app.get("/api/v1/meta/adapters")
    async def meta_adapters(_: str = Depends(current_admin)) -> JSONResponse:
        return ok([item for item in registry.list_meta() if item.get("type") != "mock"])

    @app.get("/api/v1/meta/providers")
    async def meta_providers(_: str = Depends(current_admin)) -> JSONResponse:
        providers = alice_app.config_manager.get_masked("providers")
        return ok(
            {
                "sources": providers.get("sources", []),
                "models": providers.get("models", []),
                "default_model": providers.get("default_model", ""),
                "fallback_models": providers.get("fallback_models", []),
            }
        )

    # ---- config sections ------------------------------------------------
    @app.get("/api/v1/config/{section}")
    async def config_get(section: str, _: str = Depends(current_admin)) -> JSONResponse:
        if section not in SECTIONS:
            raise ApiError(404, f"未知配置分区: {section}", code="not_found")
        data = alice_app.config_manager.get_masked(section)
        spec = SECTIONS[section]
        if section == "server":
            data.pop("password_hash", None)
            data["password_set"] = auth.initialized
            data.pop("secret_key", None)
        return ok({"section": spec.to_dict(), "values": data})

    @app.put("/api/v1/config/{section}")
    async def config_put(
        section: str, body: dict[str, Any], _: str = Depends(current_admin)
    ) -> JSONResponse:
        if section not in SECTIONS:
            raise ApiError(404, f"未知配置分区: {section}", code="not_found")
        spec = SECTIONS[section]
        if not isinstance(body, dict):
            raise ApiError(422, "请求体必须是配置对象", code="invalid_body")
        values = alice_app.config_manager.update_section(section, body)
        if section == "server":
            values.pop("password_hash", None)
            values.pop("secret_key", None)
            values["password_set"] = auth.initialized
        if section == "mcp":
            await alice_app.mcp_manager.reload()
        if alice_app.hub is not None:
            alice_app.hub.publish("config_changed", {"section": section})
        return ok(
            {
                "section": spec.to_dict(),
                "values": values,
                "restart_required": not spec.hot_reload,
            }
        )

    # ---- bots -----------------------------------------------------------
    @app.get("/api/v1/bots")
    async def bots_list(_: str = Depends(current_admin)) -> JSONResponse:
        return ok(alice_app.platform_manager.list_status())

    @app.post("/api/v1/bots")
    async def bots_create(body: BotPayload, _: str = Depends(current_admin)) -> JSONResponse:
        payload = body.model_dump(exclude_none=True)
        bot = alice_app.config_manager.add_bot(payload)
        try:
            ensure_bot_context_files(alice_app.config_manager.data_dir, str(bot.get("id") or ""))
        except (OSError, ValueError):
            pass
        result: dict[str, Any] = {"bot": bot, "started": False, "start_error": ""}
        if bot.get("enable", True):
            try:
                await alice_app.platform_manager.start_bot(bot["id"])
                result["started"] = True
            except Exception as exc:  # noqa: BLE001
                result["start_error"] = str(exc)
        for item in alice_app.platform_manager.list_status():
            if item["id"] == bot["id"]:
                result["bot"] = item
                break
        return ok(result)

    @app.patch("/api/v1/bots/{bot_id}")
    async def bots_update(
        bot_id: str, body: BotPayload, _: str = Depends(current_admin)
    ) -> JSONResponse:
        payload = body.model_dump(exclude_none=True)
        try:
            bot = alice_app.config_manager.update_bot(bot_id, payload)
        except KeyError as exc:
            raise ApiError(404, str(exc), code="not_found") from exc
        try:
            if bot.get("enable", True):
                await alice_app.platform_manager.reload_bot(bot_id)
            else:
                await alice_app.platform_manager.stop_bot(bot_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Bot reload/start failed for %s: %s", bot_id, exc)
        status = next(
            (b for b in alice_app.platform_manager.list_status() if b["id"] == bot_id), bot
        )
        return ok(status)

    @app.delete("/api/v1/bots/{bot_id}")
    async def bots_delete(bot_id: str, _: str = Depends(current_admin)) -> JSONResponse:
        try:
            await alice_app.platform_manager.remove_bot(bot_id)
        except KeyError as exc:
            raise ApiError(404, str(exc), code="not_found") from exc
        return ok({"deleted": bot_id})

    @app.post("/api/v1/bots/{bot_id}/start")
    async def bots_start(bot_id: str, _: str = Depends(current_admin)) -> JSONResponse:
        try:
            await alice_app.platform_manager.start_bot(bot_id)
        except KeyError as exc:
            raise ApiError(404, str(exc), code="not_found") from exc
        except Exception as exc:  # noqa: BLE001
            raise ApiError(400, f"启动失败: {exc}", code="start_failed") from exc
        return ok(_bot_status(alice_app, bot_id))

    @app.post("/api/v1/bots/{bot_id}/stop")
    async def bots_stop(bot_id: str, _: str = Depends(current_admin)) -> JSONResponse:
        await alice_app.platform_manager.stop_bot(bot_id)
        return ok(_bot_status(alice_app, bot_id))

    @app.post("/api/v1/bots/{bot_id}/test")
    async def bots_test(bot_id: str, _: str = Depends(current_admin)) -> JSONResponse:
        bot = alice_app.config_manager.get_bot(bot_id, masked=False)
        if bot is None:
            raise ApiError(404, f"机器人不存在: {bot_id}", code="not_found")
        checks: list[dict[str, Any]] = []
        spec = registry.get(bot.get("type", ""))
        checks.append(
            {"name": "adapter_type", "ok": spec is not None, "message": bot.get("type", "")}
        )
        cfg = bot.get("config") or {}
        if bot.get("type") == "wecom_ai_bot":
            mode = cfg.get("connection_mode", "long_connection")
            if mode == "long_connection":
                checks.append({"name": "bot_id", "ok": bool(cfg.get("bot_id")), "message": "BotID"})
                checks.append(
                    {"name": "secret", "ok": bool(cfg.get("secret")), "message": "Secret"}
                )
            else:
                checks.append({"name": "token", "ok": bool(cfg.get("token")), "message": "Token"})
                checks.append(
                    {
                        "name": "encoding_aes_key",
                        "ok": len(str(cfg.get("encoding_aes_key") or "")) >= 43,
                        "message": "EncodingAESKey",
                    }
                )
        adapter = alice_app.platform_manager.get_adapter(bot_id)
        checks.append(
            {
                "name": "connection",
                "ok": bool(adapter and adapter.status().state == "connected"),
                "message": adapter.status().state if adapter else "stopped",
            }
        )
        return ok({"bot_id": bot_id, "ok": all(c["ok"] for c in checks), "checks": checks})

    @app.post("/api/v1/bots/{bot_id}/simulate")
    async def bots_simulate(
        bot_id: str, body: SimulatePayload, _: str = Depends(current_admin)
    ) -> JSONResponse:
        adapter = alice_app.platform_manager.get_adapter(bot_id)
        if adapter is None:
            raise ApiError(404, "机器人未启动", code="not_running")
        simulate = getattr(adapter, "simulate_message", None)
        if simulate is None:
            raise ApiError(400, "该 Adapter 不支持模拟消息", code="unsupported")
        event = await simulate(body.text, user_id=body.user_id, group_id=body.group_id)
        return ok({"trace_id": event.trace_id, "umo": event.unified_msg_origin})

    # ---- providers ------------------------------------------------------
    def _providers_plain() -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
        cfg = alice_app.config_manager.get_plain("providers")
        return (
            list(cfg.get("sources") or []),
            list(cfg.get("models") or []),
            str(cfg.get("default_model") or ""),
        )

    @app.get("/api/v1/meta/provider-templates")
    async def meta_provider_templates(_: str = Depends(current_admin)) -> JSONResponse:
        return ok(PROVIDER_SOURCE_TEMPLATES)

    @app.get("/api/v1/provider-sources")
    async def provider_sources_list(_: str = Depends(current_admin)) -> JSONResponse:
        return ok(alice_app.config_manager.get_masked("providers").get("sources", []))

    @app.post("/api/v1/provider-sources")
    async def provider_source_upsert(
        body: dict[str, Any], _: str = Depends(current_admin)
    ) -> JSONResponse:
        sources, _, _ = _providers_plain()
        payload = dict(body or {})
        source_id = str(payload.get("id") or "").strip()
        if not source_id:
            raise ApiError(422, "供应商 ID 必填", code="validation_error")
        source_type = str(payload.get("type") or "openai_compatible")
        if source_type not in {"mock", "openai_compatible"}:
            raise ApiError(422, f"不支持的供应商类型: {source_type}", code="validation_error")
        existing = next((s for s in sources if s.get("id") == source_id), None)
        defaults: dict[str, Any] = {
            "id": source_id,
            "type": source_type,
            "api_base": "",
            "api_key": "",
            "headers": {},
            "stream_options": False,
            "timeout": 120,
            "enable": True,
        }
        if existing is None:
            if payload.get("api_key") in (MASK,):
                raise ApiError(
                    422,
                    "新建供应商需要填写真实 API Key（不能使用掩码 ********）",
                    code="validation_error",
                )
            source = {**defaults, **payload, "id": source_id}
            sources.append(source)
        else:
            # Merge over plain config so omitted fields keep existing (secret) values.
            merged = {**existing, **payload, "id": source_id}
            old_key = str(existing.get("api_key") or "")
            if merged.get("api_key") in (None, MASK):
                merged["api_key"] = old_key
            if str(merged.get("api_key") or "") in ("", MASK):
                raise ApiError(
                    422,
                    "API Key 未设置或仍是掩码 ********，请填写真实密钥后再保存",
                    code="validation_error",
                )
            idx = sources.index(existing)
            sources[idx] = merged
        alice_app.config_manager.update_section("providers", {"sources": sources})
        masked = alice_app.config_manager.get_masked("providers").get("sources", [])
        return ok(next((s for s in masked if s.get("id") == source_id), {}))

    @app.post("/api/v1/providers/reorder")
    async def providers_reorder(
        body: dict[str, Any], _: str = Depends(current_admin)
    ) -> JSONResponse:
        _, models, default_model = _providers_plain()
        model_type = str(body.get("model_type") or "chat").strip().lower()
        if model_type not in {"chat", "asr", "embedding", "rerank", "image"}:
            raise ApiError(
                422,
                "model_type 只能是 chat / asr / embedding / rerank / image",
                code="validation_error",
            )
        raw_ids = body.get("model_ids")
        if not isinstance(raw_ids, list):
            raise ApiError(422, "model_ids 必须是数组", code="validation_error")
        ordered_ids = [str(item) for item in raw_ids if str(item).strip()]
        type_models = [m for m in models if str(m.get("model_type") or "chat") == model_type]
        type_ids = {str(m.get("id")) for m in type_models}
        if set(ordered_ids) != type_ids or len(ordered_ids) != len(type_ids):
            raise ApiError(422, "model_ids 必须完整包含该类型下的所有模型", code="validation_error")
        by_id = {str(m.get("id")): m for m in type_models}
        ordered_models = [by_id[mid] for mid in ordered_ids]
        iterator = iter(ordered_models)
        new_models = []
        for model in models:
            if str(model.get("model_type") or "chat") == model_type:
                new_models.append(next(iterator))
            else:
                new_models.append(model)
        patch: dict[str, Any] = {"models": new_models}
        if model_type == "chat":
            patch["default_model"] = ordered_ids[0] if ordered_ids else ""
            patch["fallback_models"] = ordered_ids[1:]
        elif default_model:
            patch["default_model"] = default_model
        alice_app.config_manager.update_section("providers", patch)
        masked = alice_app.config_manager.get_masked("providers")
        return ok(
            {
                "models": masked.get("models", []),
                "default_model": masked.get("default_model", ""),
                "fallback_models": masked.get("fallback_models", []),
            }
        )

    @app.delete("/api/v1/provider-sources/{source_id:path}")
    async def provider_source_delete(
        source_id: str, _: str = Depends(current_admin)
    ) -> JSONResponse:
        sources, models, default_model = _providers_plain()
        new_sources = [s for s in sources if s.get("id") != source_id]
        if len(new_sources) == len(sources):
            raise ApiError(404, f"供应商不存在: {source_id}", code="not_found")
        removed_model_ids = {
            m.get("id") for m in models if m.get("provider_source_id") == source_id
        }
        new_models = [m for m in models if m.get("provider_source_id") != source_id]
        patch: dict[str, Any] = {"sources": new_sources, "models": new_models}
        if default_model in removed_model_ids:
            patch["default_model"] = next(
                (
                    m.get("id")
                    for m in new_models
                    if m.get("enable", True) and str(m.get("model_type") or "chat") == "chat"
                ),
                "",
            )
        alice_app.config_manager.update_section("providers", patch)
        return ok({"deleted": source_id})

    @app.get("/api/v1/provider-sources/{source_id:path}/models")
    async def provider_source_models(
        source_id: str, _: str = Depends(current_admin)
    ) -> JSONResponse:
        try:
            models = await alice_app.provider_manager.list_source_models(source_id)
        except Exception as exc:  # noqa: BLE001
            raise ApiError(400, f"获取模型列表失败: {exc}", code="fetch_models_failed") from exc
        return ok({"models": models, "provider_source_id": source_id})

    @app.post("/api/v1/provider-sources/{source_id:path}/import-models")
    async def provider_source_import_models(
        source_id: str, body: dict[str, Any], _: str = Depends(current_admin)
    ) -> JSONResponse:
        sources, models, _ = _providers_plain()
        if not any(s.get("id") == source_id for s in sources):
            raise ApiError(404, f"供应商不存在: {source_id}", code="not_found")
        raw_models = body.get("models")
        raw_requested = body.get("model_type")
        requested_type = str(raw_requested).strip().lower() if raw_requested is not None else "chat"
        if requested_type not in {"auto", "chat", "asr", "embedding", "rerank", "image"}:
            raise ApiError(
                422,
                "model_type 只能是 auto / chat / asr / embedding / rerank / image",
                code="validation_error",
            )
        if raw_models is None and body.get("model"):
            raw_models = [body.get("model")]
        if not isinstance(raw_models, list):
            raise ApiError(422, "models 必须是模型名列表", code="validation_error")
        catalog: dict[str, dict[str, Any]] = {}
        try:
            entries = await alice_app.provider_manager.list_source_models_catalog(source_id)
            catalog = {
                str(item.get("id")): item
                for item in entries
                if isinstance(item, dict) and item.get("id")
            }
        except Exception:
            catalog = {}

        def metadata_base_for(model_name: str, model_type: str) -> str:
            if model_type not in {"embedding", "asr", "rerank", "image"}:
                return ""
            meta = catalog.get(model_name) or {}
            bases = meta.get("api_bases") if isinstance(meta.get("api_bases"), dict) else {}
            base = str(bases.get(model_type) or "").strip()
            if base:
                return base
            if str(meta.get("type") or "") == model_type:
                return str(meta.get("api_base") or "").strip()
            return ""

        raw_type_map = body.get("model_types")
        type_map: dict[str, str] = {}
        if isinstance(raw_type_map, dict):
            for key, value in raw_type_map.items():
                clean_type = str(value or "auto").strip().lower()
                if clean_type not in {"auto", "chat", "asr", "embedding", "rerank", "image"}:
                    raise ApiError(
                        422,
                        f"model_types[{key}] 只能是 auto / chat / asr / embedding / rerank / image",
                        code="validation_error",
                    )
                type_map[str(key)] = clean_type
        existing_ids = {str(m.get("id")) for m in models}
        added: list[str] = []
        skipped: list[str] = []
        failed: list[dict[str, str]] = []
        detected_types: dict[str, str] = {}
        names: list[str] = []
        for item in raw_models:
            name = str(item or "").strip()
            if not name:
                continue
            model_id = f"{source_id}/{name}"
            if model_id in existing_ids:
                skipped.append(model_id)
                continue
            names.append(name)

        def requested_type_for(model_name: str) -> str:
            return type_map.get(model_name, requested_type)

        probe_results: dict[str, dict[str, Any]] = {}
        probe_names: list[str] = []
        for name in names:
            model_requested = requested_type_for(name)
            meta = catalog.get(name) or {}
            meta_type = str(meta.get("type") or "").strip().lower()
            if model_requested == "auto" and meta_type in {
                "chat",
                "asr",
                "embedding",
                "rerank",
                "image",
            }:
                probe_results[name] = {
                    "model_id": f"{source_id}/{name}",
                    "type": meta_type,
                    "available": True,
                    "latency_ms": 0,
                    "attempts": {},
                    "error": "",
                    "source": "models_metadata",
                    "api_base": metadata_base_for(name, meta_type),
                }
            elif model_requested == "auto":
                probe_names.append(name)
        if probe_names:
            semaphore = asyncio.Semaphore(4)

            async def probe_one(model_name: str) -> tuple[str, dict[str, Any]]:
                async with semaphore:
                    try:
                        outcome = await alice_app.provider_manager.probe_source_model_type(
                            source_id,
                            model_name,
                            timeout=10.0,
                            model_api_base=str(
                                (catalog.get(model_name) or {}).get("api_base") or ""
                            ),
                        )
                    except Exception as exc:  # noqa: BLE001
                        outcome = {
                            "model_id": f"{source_id}/{model_name}",
                            "type": "",
                            "available": False,
                            "attempts": {},
                            "error": str(exc),
                        }
                    return model_name, outcome

            for model_name, outcome in await asyncio.gather(
                *(probe_one(name) for name in probe_names)
            ):
                probe_results[model_name] = outcome
        for name in names:
            model_id = f"{source_id}/{name}"
            model_requested_type = requested_type_for(name)
            effective_type = model_requested_type
            if model_requested_type == "auto":
                outcome = probe_results.get(name) or {}
                detected = str(outcome.get("type") or "")
                if detected not in {"chat", "asr", "embedding", "rerank", "image"}:
                    failed.append(
                        {
                            "model_id": model_id,
                            "error": str(outcome.get("error") or "接口探测失败"),
                        }
                    )
                    continue
                effective_type = detected
            model_api_base = metadata_base_for(name, effective_type)
            if not model_api_base and effective_type in {"embedding", "asr", "rerank", "image"}:
                model_api_base = str((probe_results.get(name) or {}).get("api_base") or "").strip()
            lowered = name.lower()
            model_entry: dict[str, Any] = {
                "id": model_id,
                "provider_source_id": source_id,
                "model": name,
                "model_type": effective_type,
                "enable": True,
                "max_context_tokens": 128000,
                "reasoning": any(k in lowered for k in ("reason", "thinking", "r1")),
                "timeout": 0,
                "custom_extra_body": {},
            }
            if model_api_base:
                model_entry["api_base"] = model_api_base
            models.append(model_entry)
            existing_ids.add(model_id)
            added.append(model_id)
            detected_types[model_id] = effective_type
        if probe_names and not added and failed and not skipped:
            raise ApiError(
                422,
                "无法通过接口探测模型类型：" + "; ".join(item["error"] for item in failed[:3]),
                code="probe_failed",
                details={"failed": failed, "probes": probe_results},
            )
        patch: dict[str, Any] = {}
        if added:
            patch["models"] = models
            default_model = str(alice_app.config_manager.get("providers.default_model", "") or "")
            enabled_chat_ids = [
                str(m.get("id"))
                for m in models
                if m.get("enable", True)
                and m.get("id")
                and str(m.get("model_type") or "chat") == "chat"
            ]
            if default_model not in enabled_chat_ids and enabled_chat_ids:
                added_chat = next(
                    (model_id for model_id in added if detected_types.get(model_id) == "chat"),
                    "",
                )
                patch["default_model"] = added_chat or enabled_chat_ids[0]
        if patch:
            alice_app.config_manager.update_section("providers", patch)
        return ok(
            {
                "added": added,
                "skipped": skipped,
                "failed": failed,
                "models": models,
                "model_types": detected_types,
                "probes": {
                    key: {
                        "type": value.get("type", ""),
                        "available": value.get("available", False),
                        "latency_ms": value.get("latency_ms", 0),
                        "attempts": value.get("attempts", {}),
                        "error": value.get("error", ""),
                    }
                    for key, value in probe_results.items()
                }
                if probe_results
                else {},
            }
        )

    @app.get("/api/v1/providers/health")
    async def provider_health_list(_: str = Depends(current_admin)) -> JSONResponse:
        return ok(alice_app.provider_manager.health_snapshot())

    @app.post("/api/v1/providers/health/check")
    async def provider_health_check(_: str = Depends(current_admin)) -> JSONResponse:
        results = await alice_app.provider_manager.run_health_checks()
        return ok({"results": results, "health": alice_app.provider_manager.health_snapshot()})

    @app.post("/api/v1/providers/{model_id:path}/probe")
    async def provider_model_probe(model_id: str, _: str = Depends(current_admin)) -> JSONResponse:
        _, models, _ = _providers_plain()
        if not any(m.get("id") == model_id for m in models):
            raise ApiError(404, f"模型不存在: {model_id}", code="not_found")
        try:
            result = await alice_app.provider_manager.probe_model_type(model_id, timeout=10.0)
        except Exception as exc:  # noqa: BLE001
            raise ApiError(400, f"模型探测失败: {exc}", code="probe_failed") from exc
        return ok(result)

    @app.post("/api/v1/providers/health/reset")
    async def provider_health_reset(
        body: dict[str, Any] | None = None, _: str = Depends(current_admin)
    ) -> JSONResponse:
        payload = body or {}
        model_id = payload.get("model_id")
        alice_app.provider_manager.reset_health(str(model_id) if model_id else None)
        return ok({"health": alice_app.provider_manager.health_snapshot()})

    @app.get("/api/v1/providers")
    async def providers_list(_: str = Depends(current_admin)) -> JSONResponse:
        providers = alice_app.config_manager.get_masked("providers")
        return ok(
            {
                "models": providers.get("models", []),
                "default_model": providers.get("default_model", ""),
                "fallback_models": providers.get("fallback_models", []),
            }
        )

    @app.post("/api/v1/providers")
    async def provider_model_upsert(
        body: dict[str, Any], _: str = Depends(current_admin)
    ) -> JSONResponse:
        _, models, _ = _providers_plain()
        payload = dict(body or {})
        model_id = str(payload.get("id") or "").strip()
        if not model_id:
            raise ApiError(422, "模型 ID 必填", code="validation_error")
        existing = next((m for m in models if m.get("id") == model_id), None)
        defaults = {
            "id": model_id,
            "provider_source_id": str(payload.get("provider_source_id") or ""),
            "model": str(payload.get("model") or ""),
            "enable": True,
            "max_context_tokens": 128000,
            "reasoning": False,
            "timeout": 0,
            "custom_extra_body": {},
        }
        if existing is None:
            models.append({**defaults, **payload, "id": model_id})
        else:
            idx = models.index(existing)
            models[idx] = {**existing, **payload, "id": model_id}
        patch: dict[str, Any] = {"models": models}
        default_model = str(alice_app.config_manager.get("providers.default_model", "") or "")
        enabled_ids = [
            str(m.get("id"))
            for m in models
            if m.get("enable", True)
            and m.get("id")
            and str(m.get("model_type") or "chat") == "chat"
        ]
        if default_model not in enabled_ids and enabled_ids:
            patch["default_model"] = model_id if model_id in enabled_ids else enabled_ids[0]
        alice_app.config_manager.update_section("providers", patch)
        masked = alice_app.config_manager.get_masked("providers").get("models", [])
        return ok(next((m for m in masked if m.get("id") == model_id), {}))

    @app.delete("/api/v1/providers/{model_id:path}")
    async def provider_model_delete(model_id: str, _: str = Depends(current_admin)) -> JSONResponse:
        _, models, default_model = _providers_plain()
        new_models = [m for m in models if m.get("id") != model_id]
        if len(new_models) == len(models):
            raise ApiError(404, f"模型不存在: {model_id}", code="not_found")
        patch: dict[str, Any] = {"models": new_models}
        if default_model == model_id:
            patch["default_model"] = next(
                (
                    m.get("id")
                    for m in new_models
                    if m.get("enable", True) and str(m.get("model_type") or "chat") == "chat"
                ),
                "",
            )
        alice_app.config_manager.update_section("providers", patch)
        return ok({"deleted": model_id})

    @app.post("/api/v1/providers/{model_id:path}/test")
    async def provider_model_test(model_id: str, _: str = Depends(current_admin)) -> JSONResponse:
        _, models, _ = _providers_plain()
        if not any(m.get("id") == model_id for m in models):
            raise ApiError(404, f"模型不存在: {model_id}", code="not_found")
        result = await alice_app.provider_manager.test_model(model_id, timeout=45.0)
        return ok(result)

    @app.post("/api/v1/providers/test")
    async def providers_test(
        body: ProviderTestPayload, _: str = Depends(current_admin)
    ) -> JSONResponse:
        try:
            model_id = body.model_id or alice_app.config_manager.get("providers.default_model", "")
            result = await alice_app.provider_manager.test_model(str(model_id), timeout=45.0)
        except Exception as exc:  # noqa: BLE001
            return ok({"ok": False, "message": str(exc)})
        return ok({"ok": result["status"] == "available", **result})

    # ---- session aliases ------------------------------------------------
    @app.get("/api/v1/aliases")
    async def aliases_list(_: str = Depends(current_admin)) -> JSONResponse:
        return ok(alice_app.config_manager.get_umo_aliases())

    @app.put("/api/v1/aliases")
    async def alias_put(body: AliasPayload, _: str = Depends(current_admin)) -> JSONResponse:
        aliases = alice_app.config_manager.set_umo_alias(body.umo, body.alias)
        return ok(aliases)

    @app.delete("/api/v1/aliases")
    async def alias_delete(umo: str = Query(...), _: str = Depends(current_admin)) -> JSONResponse:
        aliases = alice_app.config_manager.set_umo_alias(umo, "")
        return ok(aliases)

    # ---- data management -------------------------------------------------
    @app.get("/api/v1/data/storage")
    async def data_storage(_: str = Depends(current_admin)) -> JSONResponse:
        from alice_agent.core.utils.data_transfer import storage_stats

        return ok(storage_stats(Path(alice_app.config_manager.data_dir)))

    @app.get("/api/v1/data/preview")
    async def data_preview(path: str = Query(...), _: str = Depends(current_admin)) -> JSONResponse:
        from alice_agent.core.utils.data_transfer import preview_file_content

        try:
            result = preview_file_content(Path(alice_app.config_manager.data_dir), path)
        except ValueError as exc:
            raise ApiError(422, str(exc), code="validation_error") from exc
        return ok(result)

    @app.get("/api/v1/data/export/options")
    async def data_export_options(_: str = Depends(current_admin)) -> JSONResponse:
        from alice_agent.core.utils.data_transfer import export_categories

        return ok(export_categories(Path(alice_app.config_manager.data_dir)))

    @app.get("/api/v1/data/cleanup/items")
    async def data_cleanup_items(
        limit: int = 2000, _: str = Depends(current_admin)
    ) -> JSONResponse:
        from alice_agent.core.utils.data_transfer import list_cleanup_items

        return ok(
            list_cleanup_items(
                Path(alice_app.config_manager.data_dir), limit=max(1, min(limit, 5000))
            )
        )

    @app.post("/api/v1/data/cleanup")
    async def data_cleanup(body: dict[str, Any], _: str = Depends(current_admin)) -> JSONResponse:
        from alice_agent.core.utils.data_transfer import cleanup_cache, cleanup_paths

        data_dir = Path(alice_app.config_manager.data_dir)
        paths = body.get("paths")
        try:
            if isinstance(paths, list):
                result = cleanup_paths(data_dir, [str(p) for p in paths])
            else:
                targets = body.get("targets") or []
                if not isinstance(targets, list):
                    raise ApiError(422, "targets 必须是数组", code="validation_error")
                result = cleanup_cache(data_dir, targets)
        except ValueError as exc:
            raise ApiError(422, str(exc), code="validation_error") from exc
        return ok(result)

    @app.get("/api/v1/data/export")
    async def data_export(categories: str | None = Query(None), _: str = Depends(current_admin)):
        import tempfile

        from starlette.background import BackgroundTask

        from alice_agent import __version__
        from alice_agent.core.utils.data_transfer import create_export_archive

        data_dir = Path(alice_app.config_manager.data_dir)
        snapshot_dir = Path(tempfile.mkdtemp(prefix="alice_db_snapshot_"))
        snapshot_path = snapshot_dir / "alice.db"
        await alice_app.store.backup_to(snapshot_path)
        selected = (
            [item.strip() for item in categories.split(",") if item.strip()] if categories else None
        )
        try:
            archive_path = create_export_archive(
                data_dir,
                app_version=__version__,
                db_snapshot=snapshot_path,
                selected=selected,
            )
        except ValueError as exc:
            shutil.rmtree(snapshot_dir, ignore_errors=True)
            raise ApiError(422, str(exc), code="validation_error") from exc
        filename = f"alice_agent_backup_{time.strftime('%Y%m%d_%H%M%S')}.zip"

        def _cleanup() -> None:
            archive_path.unlink(missing_ok=True)
            shutil.rmtree(snapshot_dir, ignore_errors=True)

        return FileResponse(
            archive_path,
            media_type="application/zip",
            filename=filename,
            background=BackgroundTask(_cleanup),
        )

    @app.post("/api/v1/data/import/preview")
    async def data_import_preview(
        request: Request, _: str = Depends(current_admin)
    ) -> JSONResponse:
        import tempfile

        from alice_agent.core.utils.data_transfer import inspect_import_archive

        body = await request.body()
        if not body:
            raise ApiError(422, "请求体为空，请上传 zip 数据包", code="validation_error")
        if len(body) > 500 * 1024 * 1024:
            raise ApiError(422, "数据包过大（超过 500MB）", code="validation_error")
        with tempfile.NamedTemporaryFile(
            prefix="alice_import_preview_", suffix=".zip", delete=False
        ) as tmp:
            tmp.write(body)
            preview_path = Path(tmp.name)
        try:
            return ok(inspect_import_archive(preview_path))
        except ValueError as exc:
            raise ApiError(422, str(exc), code="validation_error") from exc
        finally:
            preview_path.unlink(missing_ok=True)

    @app.post("/api/v1/data/import/preview-content")
    async def data_import_preview_content(
        request: Request,
        path: str = Query(...),
        _: str = Depends(current_admin),
    ) -> JSONResponse:
        import tempfile

        from alice_agent.core.utils.data_transfer import preview_archive_entry

        body = await request.body()
        if not body:
            raise ApiError(422, "请求体为空，请上传 zip 数据包", code="validation_error")
        with tempfile.NamedTemporaryFile(
            prefix="alice_import_preview_", suffix=".zip", delete=False
        ) as tmp:
            tmp.write(body)
            archive_path = Path(tmp.name)
        try:
            result = preview_archive_entry(archive_path, path)
        except ValueError as exc:
            raise ApiError(422, str(exc), code="validation_error") from exc
        finally:
            archive_path.unlink(missing_ok=True)
        return ok(result)

    @app.post("/api/v1/data/import")
    async def data_import(
        request: Request,
        categories: str | None = Query(None),
        _: str = Depends(current_admin),
    ) -> JSONResponse:
        import tempfile
        import uuid

        from alice_agent.core.utils.data_transfer import (
            apply_import_staging,
            create_export_archive,
            validate_and_extract_import,
        )

        if alice_app.bus._pending:
            raise ApiError(409, "当前还有任务正在执行，请等待完成后再导入", code="busy")
        body = await request.body()
        if not body:
            raise ApiError(422, "请求体为空，请上传 zip 数据包", code="validation_error")
        if len(body) > 500 * 1024 * 1024:
            raise ApiError(422, "数据包过大（超过 500MB）", code="validation_error")
        data_dir = Path(alice_app.config_manager.data_dir)
        backup_dir = data_dir / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            prefix="alice_import_", suffix=".zip", delete=False
        ) as tmp:
            upload_path = Path(tmp.name)
        staging_dir = data_dir / "import_staging" / uuid.uuid4().hex
        backup_path: Path | None = None
        try:
            upload_path.write_bytes(body)
            selected = (
                [item.strip() for item in categories.split(",") if item.strip()]
                if categories
                else None
            )
            manifest = validate_and_extract_import(
                upload_path, staging_dir, selected_categories=selected
            )
            # Backup current data before touching existing files.
            snapshot_dir = Path(tempfile.mkdtemp(prefix="alice_db_snapshot_"))
            snapshot_path = snapshot_dir / "alice.db"
            await alice_app.store.backup_to(snapshot_path)
            backup_archive = create_export_archive(
                data_dir, app_version=__version__, db_snapshot=snapshot_path
            )
            backup_path = backup_dir / f"pre_import_{time.strftime('%Y%m%d_%H%M%S')}.zip"
            shutil.move(str(backup_archive), backup_path)
            shutil.rmtree(snapshot_dir, ignore_errors=True)

            # Close DB before replacing files, then reopen from imported data.
            await alice_app.store.close()
            try:
                replaced = apply_import_staging(staging_dir, data_dir)
            finally:
                await alice_app.store.initialize()
            alice_app.config_manager.reload()
            if alice_app.hub is not None:
                alice_app.hub.publish("config_changed", {"section": "import"})
            return ok(
                {
                    "imported": True,
                    "manifest": manifest,
                    "replaced": replaced,
                    "backup_path": str(backup_path),
                    "restart_required": True,
                }
            )
        except ValueError as exc:
            raise ApiError(422, str(exc), code="validation_error") from exc
        finally:
            upload_path.unlink(missing_ok=True)
            shutil.rmtree(staging_dir, ignore_errors=True)
            try:
                staging_dir.parent.rmdir()
            except OSError:
                pass

    # ---- proactive push --------------------------------------------------
    @app.get("/api/v1/push/targets")
    async def push_targets(_: str = Depends(current_admin)) -> JSONResponse:
        sessions = await alice_app.store.list_sessions(limit=1000)
        aliases = alice_app.config_manager.get_umo_aliases()
        values: list[str] = []
        for session in sessions:
            umo = str(session.get("umo") or "")
            if umo and umo not in values:
                values.append(umo)
        for umo in aliases:
            if umo and umo not in values:
                values.append(umo)
        targets: list[dict[str, str]] = []
        for umo in values:
            parts = umo.split(":", 3)
            platform = parts[0] if len(parts) >= 4 else ""
            adapter_id = parts[1] if len(parts) >= 4 else ""
            session_type = parts[2] if len(parts) >= 4 else ""
            label = aliases.get(umo, "")
            if not label:
                label = f"{adapter_id} {session_type}".strip() or umo
            targets.append(
                {
                    "value": umo,
                    "title": label,
                    "subtitle": umo,
                    "platform": platform,
                    "adapter_id": adapter_id,
                    "session_type": session_type,
                }
            )
        return ok(targets)

    def _save_push_upload(data_url: str, filename_hint: str = "") -> dict[str, Any]:
        import mimetypes
        import uuid

        raw_data = str(data_url or "").strip()
        mime = "image/png"
        if raw_data.startswith("data:"):
            header, _, payload = raw_data.partition(",")
            if ";base64" not in header or not payload:
                raise ApiError(
                    422,
                    "图片数据格式无效，需为 data:image/...;base64,...",
                    code="validation_error",
                )
            mime = header[5:].split(";", 1)[0] or "image/png"
            raw_data = payload
        else:
            raise ApiError(
                422, "图片数据需使用 data:image/...;base64,... 格式", code="validation_error"
            )
        if not mime.startswith("image/"):
            raise ApiError(422, "只支持上传图片文件", code="validation_error")
        try:
            raw = base64.b64decode(raw_data, validate=True)
        except Exception as exc:  # noqa: BLE001
            raise ApiError(422, "图片 base64 解码失败", code="validation_error") from exc
        if not raw:
            raise ApiError(422, "图片内容为空", code="validation_error")
        if len(raw) > 10 * 1024 * 1024:
            raise ApiError(422, "图片过大（最多 10MB）", code="validation_error")
        ext = Path(filename_hint).suffix.lower()
        if not ext or len(ext) > 10 or not ext[1:].isalnum():
            ext = mimetypes.guess_extension(mime) or ".png"
        token = uuid.uuid4().hex
        safe_name = f"image{ext}"
        target_dir = Path(alice_app.config_manager.data_dir) / "public" / token
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / safe_name
        target.write_bytes(raw)
        return {
            "token": token,
            "filename": safe_name,
            "mime": mime,
            "raw_b64": base64.b64encode(raw).decode(),
            "public_path": f"/api/v1/media/public/{token}/{safe_name}",
        }

    @app.post("/api/v1/push")
    async def proactive_push(
        body: ProactivePushPayload,
        request: Request,
        _: str = Depends(current_admin),
    ) -> JSONResponse:
        import uuid

        from alice_agent.core.events.models import (
            Image,
            MessageChain,
            Plain,
            TemplateCard,
        )

        target_umo = body.target_umo.strip()
        msg_type = body.msg_type.strip().lower()
        if msg_type not in {"text", "markdown", "card"}:
            raise ApiError(422, "msg_type 只能是 text / markdown / card", code="validation_error")
        parts = target_umo.split(":", 3)
        if len(parts) < 4 or not all(parts[:3]):
            raise ApiError(
                422,
                "target_umo 格式应为 platform:adapter_id:type:session_id",
                code="validation_error",
            )
        platform, adapter_id, _, target_session = parts
        adapter = alice_app.platform_manager.get_adapter(adapter_id)
        if adapter is None:
            raise ApiError(404, f"机器人未运行或不存在: {adapter_id}", code="bot_not_running")
        if adapter.adapter_type != platform:
            raise ApiError(
                422, f"目标 UMO 平台 {platform} 与机器人类型不匹配", code="validation_error"
            )

        chain: list[Any] = []
        image_url = body.image_url.strip()
        upload = None
        if body.image_data.strip():
            upload = _save_push_upload(body.image_data, body.image_name)
        if msg_type in {"text", "markdown"}:
            content = body.content.strip()
            if not content:
                raise ApiError(422, "文本 / Markdown 内容不能为空", code="validation_error")
            if len(content.encode("utf-8")) > 20480:
                raise ApiError(
                    422, "内容超过企业微信 Markdown 20480 字节限制", code="validation_error"
                )
            if image_url and not image_url.startswith(("http://", "https://")):
                raise ApiError(422, "image_url 必须是 http(s) 地址", code="validation_error")
            chain.append(Plain(text=content))
            if upload:
                chain.append(Image(base64=upload["raw_b64"], mime_type=upload["mime"]))
            elif image_url:
                chain.append(Image(url=image_url, mime_type="image/png"))
        else:
            card_type = body.card_type.strip().lower()
            if card_type not in {"text_notice", "news_notice"}:
                raise ApiError(
                    422, "card_type 只能是 text_notice / news_notice", code="validation_error"
                )
            title = body.title.strip()
            if not title:
                raise ApiError(422, "模板卡片标题不能为空", code="validation_error")
            url = body.url.strip()
            if not url or not url.startswith(("http://", "https://")):
                raise ApiError(422, "模板卡片需要 http(s) 跳转链接 url", code="validation_error")
            if card_type == "news_notice" and not image_url and not upload:
                raise ApiError(
                    422, "news_notice 卡片需要封面图（URL 或本地上传）", code="validation_error"
                )
            if image_url and not image_url.startswith(("http://", "https://")):
                raise ApiError(422, "image_url 必须是 http(s) 地址", code="validation_error")
            card: dict[str, Any] = {
                "card_type": card_type,
                "main_title": {"title": title},
                "card_action": {"type": 1, "url": url},
            }
            if body.desc.strip():
                card["main_title"]["desc"] = body.desc.strip()
            if body.sub_title.strip():
                card["sub_title_text"] = body.sub_title.strip()
            if card_type == "news_notice":
                if upload:
                    base_url = str(
                        alice_app.config_manager.get("server.public_base_url", "") or ""
                    ).strip().rstrip("/") or str(request.base_url).rstrip("/")
                    image_url = f"{base_url}{upload['public_path']}"
                card["card_image"] = {"url": image_url, "aspect_ratio": 1.777}
            chain.append(TemplateCard(card=card))

        trace_id = f"push_{uuid.uuid4().hex[:16]}"
        pushed_session = await alice_app.store.get_or_create_session(
            target_umo,
            platform=platform,
            adapter_id=adapter_id,
            title=alice_app.config_manager.get_umo_alias(target_umo) or target_umo,
        )
        await alice_app.store.record_trace(
            trace_id,
            "push_start",
            {
                "umo": target_umo,
                "msg_type": msg_type,
                "has_image": bool(image_url),
            },
        )
        try:
            await adapter.send_by_session(
                {
                    "target_id": target_session,
                    "session_id": target_session,
                    "umo": target_umo,
                    "platform": platform,
                },
                MessageChain(chain=chain),
            )
        except Exception as exc:  # noqa: BLE001
            await alice_app.store.record_trace(
                trace_id, "push_error", {"umo": target_umo, "error": str(exc)}
            )
            raise ApiError(502, f"推送失败: {exc}", code="push_failed") from exc

        meta: dict[str, Any] = {
            "proactive": True,
            "push_type": msg_type,
            "exclude_from_context": True,
        }
        if msg_type == "card":
            assistant_text = str(body.title.strip())
            meta["cards"] = [{"type": "template_card", "card": chain[0].card}]
        else:
            assistant_text = body.content.strip()
            if upload:
                meta["images"] = [
                    {
                        "type": "image",
                        "url": upload["public_path"],
                        "mime_type": upload["mime"],
                    }
                ]
            elif image_url:
                meta["images"] = [{"type": "image", "url": image_url, "mime_type": "image/png"}]
        if image_url and msg_type == "card":
            meta["push_image_url"] = image_url
        await alice_app.store.add_message(
            pushed_session["id"],
            "assistant",
            assistant_text,
            trace_id=trace_id,
            meta=meta,
        )
        await alice_app.store.record_trace(
            trace_id,
            "push_sent",
            {"umo": target_umo, "msg_type": msg_type, "chars": len(assistant_text)},
        )
        return ok(
            {
                "ok": True,
                "trace_id": trace_id,
                "target_umo": target_umo,
                "msg_type": msg_type,
            }
        )

    # ---- commands --------------------------------------------------------
    @app.get("/api/v1/commands/options")
    async def commands_options(_: str = Depends(current_admin)) -> JSONResponse:
        aliases = alice_app.config_manager.get_umo_aliases()
        sessions = await alice_app.store.list_sessions(limit=1000)
        cfg = alice_app.config_manager.get("commands", {}) or {}
        options: list[dict[str, str]] = []
        seen: set[str] = set()

        def add(value: str, title: str, subtitle: str) -> None:
            value = value.strip()
            if not value or value in seen:
                return
            seen.add(value)
            options.append({"value": value, "title": title or value, "subtitle": subtitle})

        for umo, alias in aliases.items():
            if ":friend:" in umo:
                userid = umo.rsplit(":friend:", 1)[-1]
                add(umo, alias, f"用户 UMO · {umo} · userid={userid}")
        for session in sessions:
            umo = str(session.get("umo") or "")
            if ":friend:" not in umo:
                continue
            userid = umo.rsplit(":friend:", 1)[-1]
            add(umo, aliases.get(umo, userid), f"用户 UMO · {umo} · userid={userid}")
        for value in cfg.get("admin_user_ids") or []:
            item = str(value).strip()
            title = aliases.get(item, item)
            add(item, title, "当前已配置的管理员身份")
        return ok({"admin_users": options})

    @app.get("/api/v1/commands")
    async def commands_list(_: str = Depends(current_admin)) -> JSONResponse:
        from alice_agent.core.commands import command_registry

        cfg = alice_app.config_manager.get("commands", {}) or {}
        disabled = [str(item) for item in (cfg.get("disabled") or [])]
        items = []
        for spec in command_registry.unique_commands():
            data = spec.to_dict()
            data["enabled"] = not command_registry.resolve_disabled(spec.name, disabled)
            items.append(data)
        return ok({"commands": items, "disabled": disabled})

    # ---- plugins ---------------------------------------------------------
    @app.get("/api/v1/plugins")
    async def plugins_list(_: str = Depends(current_admin)) -> JSONResponse:
        return ok(alice_app.plugin_manager.status())

    @app.post("/api/v1/plugins/parse-zip")
    async def plugin_parse_zip(request: Request, _: str = Depends(current_admin)) -> JSONResponse:
        from alice_agent.core.plugins.importer import parse_zip_bytes, public_preview

        body = await request.body()
        if len(body) > 20 * 1024 * 1024:
            raise ApiError(422, "插件包过大（最多 20MB）", code="validation_error")
        try:
            parsed = parse_zip_bytes(body)
        except (ValueError, json.JSONDecodeError) as exc:
            raise ApiError(422, f"插件解析失败: {exc}", code="validation_error") from exc
        return ok(public_preview(parsed))

    @app.post("/api/v1/plugins/import-zip")
    async def plugin_import_zip(request: Request, _: str = Depends(current_admin)) -> JSONResponse:
        from alice_agent.core.plugins.importer import install_parsed, parse_zip_bytes

        body = await request.body()
        if len(body) > 20 * 1024 * 1024:
            raise ApiError(422, "插件包过大（最多 20MB）", code="validation_error")
        try:
            parsed = parse_zip_bytes(body)
            install_parsed(alice_app.plugin_manager.plugins_dir, parsed)
        except (ValueError, json.JSONDecodeError) as exc:
            raise ApiError(422, f"插件安装失败: {exc}", code="validation_error") from exc
        await alice_app.plugin_manager.reload()
        status = next(
            (p for p in alice_app.plugin_manager.status() if p["id"] == parsed["manifest"]["id"]),
            None,
        )
        return ok({"plugin": status, "manifest": parsed["manifest"]})

    @app.post("/api/v1/plugins/parse-folder")
    async def plugin_parse_folder(
        body: dict[str, Any], _: str = Depends(current_admin)
    ) -> JSONResponse:
        from alice_agent.core.plugins.importer import parse_folder_payload, public_preview

        try:
            parsed = parse_folder_payload(
                str(body.get("folder_name") or ""), list(body.get("files") or [])
            )
        except (ValueError, json.JSONDecodeError) as exc:
            raise ApiError(422, f"插件解析失败: {exc}", code="validation_error") from exc
        return ok(public_preview(parsed))

    @app.post("/api/v1/plugins/import-folder")
    async def plugin_import_folder(
        body: dict[str, Any], _: str = Depends(current_admin)
    ) -> JSONResponse:
        from alice_agent.core.plugins.importer import install_parsed, parse_folder_payload

        try:
            parsed = parse_folder_payload(
                str(body.get("folder_name") or ""), list(body.get("files") or [])
            )
            install_parsed(alice_app.plugin_manager.plugins_dir, parsed)
        except (ValueError, json.JSONDecodeError) as exc:
            raise ApiError(422, f"插件安装失败: {exc}", code="validation_error") from exc
        await alice_app.plugin_manager.reload()
        status = next(
            (p for p in alice_app.plugin_manager.status() if p["id"] == parsed["manifest"]["id"]),
            None,
        )
        return ok({"plugin": status, "manifest": parsed["manifest"]})

    @app.post("/api/v1/plugins/reload")
    async def plugins_reload(_: str = Depends(current_admin)) -> JSONResponse:
        await alice_app.plugin_manager.reload()
        return ok(alice_app.plugin_manager.status())

    @app.put("/api/v1/plugins/{plugin_id}/config")
    async def plugin_config_save(
        plugin_id: str, body: dict[str, Any], _: str = Depends(current_admin)
    ) -> JSONResponse:
        try:
            plugin = await alice_app.plugin_manager.update_config(plugin_id, body)
        except KeyError as exc:
            raise ApiError(404, "插件不存在", code="not_found") from exc
        except Exception as exc:  # noqa: BLE001
            raise ApiError(422, str(exc), code="validation_error") from exc
        return ok(plugin)

    @app.post("/api/v1/plugins/{plugin_id}/enable")
    async def plugin_enable(
        plugin_id: str, body: dict[str, Any], _: str = Depends(current_admin)
    ) -> JSONResponse:
        try:
            plugin = await alice_app.plugin_manager.set_enabled(
                plugin_id, bool(body.get("enabled", True))
            )
        except KeyError as exc:
            raise ApiError(404, "插件不存在", code="not_found") from exc
        return ok(plugin)

    @app.get("/api/v1/sessions/{session_id}/export")
    async def session_export(
        session_id: str, format: str = "jsonl", _: str = Depends(current_admin)
    ):
        import html as html_lib

        session = await alice_app.store.get_session(session_id)
        if session is None:
            raise ApiError(404, "会话不存在", code="not_found")
        messages = await alice_app.store.list_messages(session_id)
        alias = alice_app.config_manager.get_umo_alias(str(session.get("umo") or ""))
        fmt = format.strip().lower()
        headers = {"Content-Disposition": f'attachment; filename="session_{session_id}.{fmt}"'}
        if fmt == "jsonl":
            lines = [
                json.dumps(
                    {
                        "type": "session",
                        "id": session_id,
                        "umo": session.get("umo"),
                        "alias": alias,
                        "title": session.get("title"),
                    },
                    ensure_ascii=False,
                )
            ]
            for message in messages:
                lines.append(
                    json.dumps(
                        {
                            "type": "message",
                            "id": message.get("id"),
                            "role": message.get("role"),
                            "content": message.get("content"),
                            "trace_id": message.get("trace_id"),
                            "meta": message.get("meta"),
                            "created_at": message.get("created_at"),
                        },
                        ensure_ascii=False,
                        default=str,
                    )
                )
            return Response(
                "\n".join(lines) + "\n",
                media_type="application/x-ndjson; charset=utf-8",
                headers=headers,
            )
        if fmt == "html":
            title = alias or str(session.get("title") or session_id)
            parts = [
                "<!doctype html><html><head><meta charset='utf-8'>",
                f"<title>{html_lib.escape(title)}</title>",
                "<style>body{font-family:system-ui,sans-serif;max-width:860px;margin:32px auto;padding:0 16px;background:#0f172a;color:#e2e8f0}"
                ".msg{border:1px solid #334155;border-radius:12px;padding:12px 14px;margin:10px 0}"
                ".user{border-color:#38bdf8}.assistant{border-color:#34d399}.meta{font-size:11px;color:#94a3b8;margin-bottom:6px}"
                "pre{white-space:pre-wrap;word-break:break-word;margin:0;font-family:inherit}</style>",
                "</head><body>",
                f"<h1>{html_lib.escape(title)}</h1>",
                f"<p class='meta mono'>{html_lib.escape(str(session.get('umo') or ''))}</p>",
            ]
            for message in messages:
                role = str(message.get("role") or "")
                parts.append(
                    f"<div class='msg {html_lib.escape(role)}'><div class='meta'>"
                    f"#{message.get('id')} · {html_lib.escape(role)}</div>"
                    f"<pre>{html_lib.escape(str(message.get('content') or ''))}</pre></div>"
                )
            parts.append("</body></html>")
            return Response(
                "\n".join(parts),
                media_type="text/html; charset=utf-8",
                headers=headers,
            )
        raise ApiError(422, "format 只支持 jsonl 或 html", code="validation_error")

    # ---- prompt templates ------------------------------------------------
    @app.get("/api/v1/prompt-templates")
    async def prompt_templates_list(_: str = Depends(current_admin)) -> JSONResponse:
        from alice_agent.core.prompts.templates import list_prompt_templates

        return ok(list_prompt_templates(alice_app.config_manager.data_dir))

    @app.put("/api/v1/prompt-templates/{name}")
    async def prompt_template_save(
        name: str, body: dict[str, Any], _: str = Depends(current_admin)
    ) -> JSONResponse:
        from alice_agent.core.prompts.templates import save_prompt_template

        try:
            saved = save_prompt_template(
                alice_app.config_manager.data_dir,
                name,
                content=str(body.get("content") or ""),
                description=str(body.get("description") or ""),
                argument_hint=str(body.get("argument_hint") or ""),
            )
        except ValueError as exc:
            raise ApiError(422, str(exc), code="validation_error") from exc
        return ok(saved)

    @app.delete("/api/v1/prompt-templates/{name}")
    async def prompt_template_delete(name: str, _: str = Depends(current_admin)) -> JSONResponse:
        from alice_agent.core.prompts.templates import delete_prompt_template

        if not delete_prompt_template(alice_app.config_manager.data_dir, name):
            raise ApiError(404, "Prompt 模板不存在", code="not_found")
        return ok({"deleted": name})

    # ---- per-bot memory policy ------------------------------------------
    @app.get("/api/v1/bot-memory-policies")
    async def bot_memory_policies_list(_: str = Depends(current_admin)) -> JSONResponse:
        bots = []
        for bot in alice_app.config_manager.list_bots(masked=True):
            bot_id = str(bot.get("id") or "")
            effective = alice_app.config_manager.get_memory_config(bot_id)
            bots.append(
                {
                    "id": bot_id,
                    "name": str(bot.get("name") or bot_id),
                    "type": str(bot.get("type") or ""),
                    "enable": bool(bot.get("enable", True)),
                    "has_override": alice_app.config_manager.has_memory_agent_override(bot_id),
                    "approval_policy": str(effective.get("approval_policy") or "smart"),
                }
            )
        return ok({"bots": bots})

    @app.get("/api/v1/bot-memory-policies/{bot_id}")
    async def bot_memory_policy_get(bot_id: str, _: str = Depends(current_admin)) -> JSONResponse:
        bot = alice_app.config_manager.get_bot(bot_id, masked=True)
        if bot is None:
            raise ApiError(404, f"机器人不存在: {bot_id}", code="not_found")
        return ok(
            {
                "section": SECTIONS["memory"].to_dict(),
                "values": alice_app.config_manager.get_memory_config(bot_id),
                "has_override": alice_app.config_manager.has_memory_agent_override(bot_id),
                "bot": {"id": bot_id, "name": bot.get("name")},
            }
        )

    @app.put("/api/v1/bot-memory-policies/{bot_id}")
    async def bot_memory_policy_put(
        bot_id: str, body: dict[str, Any], _: str = Depends(current_admin)
    ) -> JSONResponse:
        if not isinstance(body, dict):
            raise ApiError(422, "请求体必须是对象", code="invalid_body")
        try:
            values = alice_app.config_manager.set_memory_agent_override(bot_id, body)
        except KeyError as exc:
            raise ApiError(404, f"机器人不存在: {bot_id}", code="not_found") from exc
        except ConfigValidationError as exc:
            raise ApiError(
                422, "配置校验失败", code="validation_error", details=exc.errors
            ) from exc
        if alice_app.hub is not None:
            alice_app.hub.publish("config_changed", {"section": "memory", "bot_id": bot_id})
        return ok(
            {
                "section": SECTIONS["memory"].to_dict(),
                "values": values,
                "has_override": True,
                "restart_required": False,
            }
        )

    @app.delete("/api/v1/bot-memory-policies/{bot_id}")
    async def bot_memory_policy_delete(
        bot_id: str, _: str = Depends(current_admin)
    ) -> JSONResponse:
        if alice_app.config_manager.get_bot(bot_id, masked=False) is None:
            raise ApiError(404, f"机器人不存在: {bot_id}", code="not_found")
        values = alice_app.config_manager.clear_memory_agent_override(bot_id)
        if alice_app.hub is not None:
            alice_app.hub.publish("config_changed", {"section": "memory", "bot_id": bot_id})
        return ok(
            {
                "section": SECTIONS["memory"].to_dict(),
                "values": values,
                "has_override": False,
                "restart_required": False,
            }
        )

    # ---- generic per-Agent section policies ----------------------------
    def _check_policy_section(section: str) -> None:
        if section not in AGENT_POLICY_SECTIONS:
            raise ApiError(404, f"该配置分区不支持 Agent 级覆盖: {section}", code="not_found")

    @app.get("/api/v1/bot-section-policies/{section}")
    async def bot_section_policies_list(
        section: str, _: str = Depends(current_admin)
    ) -> JSONResponse:
        _check_policy_section(section)
        bots = []
        for bot in alice_app.config_manager.list_bots(masked=True):
            bot_id = str(bot.get("id") or "")
            bots.append(
                {
                    "id": bot_id,
                    "name": str(bot.get("name") or bot_id),
                    "type": str(bot.get("type") or ""),
                    "enable": bool(bot.get("enable", True)),
                    "has_override": alice_app.config_manager.has_agent_section_override(
                        section, bot_id
                    ),
                }
            )
        return ok({"bots": bots})

    @app.get("/api/v1/bot-section-policies/{section}/{bot_id}")
    async def bot_section_policy_get(
        section: str, bot_id: str, _: str = Depends(current_admin)
    ) -> JSONResponse:
        _check_policy_section(section)
        bot = alice_app.config_manager.get_bot(bot_id, masked=True)
        if bot is None:
            raise ApiError(404, f"机器人不存在: {bot_id}", code="not_found")
        return ok(
            {
                "section": SECTIONS[section].to_dict(),
                "values": alice_app.config_manager.get_section_config(section, bot_id),
                "has_override": alice_app.config_manager.has_agent_section_override(
                    section, bot_id
                ),
                "bot": {"id": bot_id, "name": bot.get("name")},
            }
        )

    @app.put("/api/v1/bot-section-policies/{section}/{bot_id}")
    async def bot_section_policy_put(
        section: str,
        bot_id: str,
        body: dict[str, Any],
        _: str = Depends(current_admin),
    ) -> JSONResponse:
        _check_policy_section(section)
        if not isinstance(body, dict):
            raise ApiError(422, "请求体必须是对象", code="invalid_body")
        try:
            values = alice_app.config_manager.set_agent_section_override(section, bot_id, body)
        except KeyError as exc:
            raise ApiError(404, f"机器人不存在: {bot_id}", code="not_found") from exc
        except ConfigValidationError as exc:
            raise ApiError(
                422, "配置校验失败", code="validation_error", details=exc.errors
            ) from exc
        if alice_app.hub is not None:
            alice_app.hub.publish("config_changed", {"section": section, "bot_id": bot_id})
        return ok(
            {
                "section": SECTIONS[section].to_dict(),
                "values": values,
                "has_override": True,
                "restart_required": False,
            }
        )

    @app.delete("/api/v1/bot-section-policies/{section}/{bot_id}")
    async def bot_section_policy_delete(
        section: str, bot_id: str, _: str = Depends(current_admin)
    ) -> JSONResponse:
        _check_policy_section(section)
        if alice_app.config_manager.get_bot(bot_id, masked=False) is None:
            raise ApiError(404, f"机器人不存在: {bot_id}", code="not_found")
        values = alice_app.config_manager.clear_agent_section_override(section, bot_id)
        if alice_app.hub is not None:
            alice_app.hub.publish("config_changed", {"section": section, "bot_id": bot_id})
        return ok(
            {
                "section": SECTIONS[section].to_dict(),
                "values": values,
                "has_override": False,
                "restart_required": False,
            }
        )

    # ---- per-bot group chat policy --------------------------------------
    @app.get("/api/v1/bot-group-chat-policies")
    async def bot_group_chat_policies_list(_: str = Depends(current_admin)) -> JSONResponse:
        bots = []
        for bot in alice_app.config_manager.list_bots(masked=True):
            bot_id = str(bot.get("id") or "")
            effective = alice_app.config_manager.get_agent_group_chat_config(bot_id)
            bots.append(
                {
                    "id": bot_id,
                    "name": str(bot.get("name") or bot_id),
                    "type": str(bot.get("type") or ""),
                    "enable": bool(bot.get("enable", True)),
                    "has_override": alice_app.config_manager.has_group_chat_agent_override(bot_id),
                    "reply_mode": str(effective.get("reply_mode") or "all"),
                }
            )
        return ok({"bots": bots})

    @app.get("/api/v1/bot-group-chat-policies/{bot_id}")
    async def bot_group_chat_policy_get(
        bot_id: str, _: str = Depends(current_admin)
    ) -> JSONResponse:
        bot = alice_app.config_manager.get_bot(bot_id, masked=True)
        if bot is None:
            raise ApiError(404, f"机器人不存在: {bot_id}", code="not_found")
        return ok(
            {
                "section": SECTIONS["group_chat"].to_dict(),
                "values": alice_app.config_manager.get_agent_group_chat_config(bot_id),
                "has_override": alice_app.config_manager.has_group_chat_agent_override(bot_id),
                "bot": {"id": bot_id, "name": bot.get("name")},
            }
        )

    @app.put("/api/v1/bot-group-chat-policies/{bot_id}")
    async def bot_group_chat_policy_put(
        bot_id: str, body: dict[str, Any], _: str = Depends(current_admin)
    ) -> JSONResponse:
        if not isinstance(body, dict):
            raise ApiError(422, "请求体必须是对象", code="invalid_body")
        try:
            values = alice_app.config_manager.set_group_chat_agent_override(bot_id, body)
        except KeyError as exc:
            raise ApiError(404, f"机器人不存在: {bot_id}", code="not_found") from exc
        except ConfigValidationError as exc:
            raise ApiError(
                422, "配置校验失败", code="validation_error", details=exc.errors
            ) from exc
        if alice_app.hub is not None:
            alice_app.hub.publish("config_changed", {"section": "group_chat", "bot_id": bot_id})
        return ok(
            {
                "section": SECTIONS["group_chat"].to_dict(),
                "values": values,
                "has_override": True,
                "restart_required": False,
            }
        )

    @app.delete("/api/v1/bot-group-chat-policies/{bot_id}")
    async def bot_group_chat_policy_delete(
        bot_id: str, _: str = Depends(current_admin)
    ) -> JSONResponse:
        if alice_app.config_manager.get_bot(bot_id, masked=False) is None:
            raise ApiError(404, f"机器人不存在: {bot_id}", code="not_found")
        values = alice_app.config_manager.clear_group_chat_agent_override(bot_id)
        if alice_app.hub is not None:
            alice_app.hub.publish("config_changed", {"section": "group_chat", "bot_id": bot_id})
        return ok(
            {
                "section": SECTIONS["group_chat"].to_dict(),
                "values": values,
                "has_override": False,
                "restart_required": False,
            }
        )

    # ---- group chat overrides -------------------------------------------
    @app.get("/api/v1/group-chat/overrides")
    async def group_chat_overrides_list(_: str = Depends(current_admin)) -> JSONResponse:
        return ok(alice_app.config_manager.get_group_chat_overrides())

    @app.post("/api/v1/group-chat/overrides")
    async def group_chat_override_create(
        body: dict[str, Any], _: str = Depends(current_admin)
    ) -> JSONResponse:
        if not isinstance(body, dict):
            raise ApiError(422, "请求体必须是对象", code="invalid_body")
        override = alice_app.config_manager.upsert_group_chat_override(body)
        if alice_app.hub is not None:
            alice_app.hub.publish(
                "config_changed", {"section": "group_chat", "override_id": override["id"]}
            )
        return ok(override)

    @app.put("/api/v1/group-chat/overrides/{override_id}")
    async def group_chat_override_update(
        override_id: str, body: dict[str, Any], _: str = Depends(current_admin)
    ) -> JSONResponse:
        existing = next(
            (
                item
                for item in alice_app.config_manager.get_group_chat_overrides()
                if str(item.get("id") or "") == override_id
            ),
            None,
        )
        if existing is None:
            raise ApiError(404, f"群配置不存在: {override_id}", code="not_found")
        if not isinstance(body, dict):
            raise ApiError(422, "请求体必须是对象", code="invalid_body")
        merged = {**existing, **body, "id": override_id}
        override = alice_app.config_manager.upsert_group_chat_override(merged)
        if alice_app.hub is not None:
            alice_app.hub.publish(
                "config_changed", {"section": "group_chat", "override_id": override_id}
            )
        return ok(override)

    @app.delete("/api/v1/group-chat/overrides/{override_id}")
    async def group_chat_override_delete(
        override_id: str, _: str = Depends(current_admin)
    ) -> JSONResponse:
        if not alice_app.config_manager.delete_group_chat_override(override_id):
            raise ApiError(404, f"群配置不存在: {override_id}", code="not_found")
        if alice_app.hub is not None:
            alice_app.hub.publish(
                "config_changed", {"section": "group_chat", "override_id": override_id}
            )
        return ok({"deleted": override_id})

    # ---- memories --------------------------------------------------------
    @app.get("/api/v1/memories/scope-options")
    async def memory_scope_options(_: str = Depends(current_admin)) -> JSONResponse:
        sessions = await alice_app.store.list_sessions(limit=1000)
        aliases = alice_app.config_manager.get_umo_aliases()

        def option(value: str, label: str, subtitle: str = "") -> dict[str, Any]:
            return {"value": value, "title": label, "subtitle": subtitle}

        global_options = [option("global", "全局", "作用于所有会话与消息的长期/短期记忆")]

        session_values: list[str] = []
        for session in sessions:
            value = str(session.get("umo") or "")
            if value and value not in session_values:
                session_values.append(value)
        for umo in aliases:
            if umo and umo not in session_values:
                session_values.append(umo)
        for row in await alice_app.store.memory_scope_ids("session"):
            value = str(row.get("scope_id") or "")
            if value and value not in session_values:
                session_values.append(value)
        session_options = []
        for value in session_values:
            label = aliases.get(value, "")
            session_options.append(
                option(value, label or value, f"会话 UMO · {value}" if label else "会话 UMO")
            )

        return ok({"global": global_options, "session": session_options})

    @app.get("/api/v1/memories")
    async def memories_list(
        scope: str | None = None,
        scope_id: str | None = None,
        status: str | None = None,
        memory_type: str | None = None,
        query: str | None = None,
        limit: int = 200,
        _: str = Depends(current_admin),
    ) -> JSONResponse:
        if scope:
            scope = "global" if scope in {"user", "agent"} else scope
        if scope and scope not in {"session", "global"}:
            raise ApiError(422, "scope 只能是 session / global", code="validation_error")
        if status and status not in {"pending", "active", "rejected", "archived"}:
            raise ApiError(422, "无效的记忆状态", code="validation_error")
        if memory_type and memory_type not in {"short_term", "long_term"}:
            raise ApiError(
                422, "memory_type 只能是 short_term / long_term", code="validation_error"
            )
        rows = await alice_app.store.list_memories(
            scope=scope or None,
            scope_id=scope_id or None,
            status=status or None,
            memory_type=memory_type or None,
            query=query or None,
            limit=limit,
        )
        return ok(rows)

    @app.post("/api/v1/memories")
    async def memory_create(body: MemoryPayload, _: str = Depends(current_admin)) -> JSONResponse:
        scope = body.scope.strip().lower()
        if scope in {"user", "agent"}:
            scope = "global"
        category = body.category.strip().lower()
        status = body.status.strip().lower()
        memory_type = body.memory_type.strip().lower() or "long_term"
        content = body.content.strip()
        scope_id = body.scope_id.strip()
        if scope not in {"session", "global"}:
            raise ApiError(422, "scope 只能是 session / global", code="validation_error")
        if scope == "global":
            scope_id = "global"
        if not scope_id:
            raise ApiError(422, "scope_id 必填", code="validation_error")
        if not content or len(content) > 2000:
            raise ApiError(422, "content 必填且最多 2000 字符", code="validation_error")
        if category not in {"preference", "rule", "fact", "workflow", "correction"}:
            raise ApiError(422, "无效的 category", code="validation_error")
        if status not in {"pending", "active", "rejected", "archived"}:
            raise ApiError(422, "无效的 status", code="validation_error")
        if memory_type not in {"short_term", "long_term"}:
            raise ApiError(
                422, "memory_type 只能是 short_term / long_term", code="validation_error"
            )
        memory_cfg = alice_app.config_manager.get("memory", {}) or {}
        memory = await alice_app.store.add_memory(
            scope,
            scope_id,
            content,
            category=category,
            source=body.source.strip() or "manual",
            status=status,
            confidence=max(0.0, min(float(body.confidence), 1.0)),
            source_trace_id=body.source_trace_id.strip(),
            expires_at=memory_expires_at(memory_cfg, memory_type),
            memory_type=memory_type,
            approval_reason=body.approval_reason.strip(),
        )
        return ok(memory)

    @app.patch("/api/v1/memories/{memory_id}")
    async def memory_update(
        memory_id: int, body: MemoryUpdatePayload, _: str = Depends(current_admin)
    ) -> JSONResponse:
        updates: dict[str, Any] = {}
        if body.content is not None:
            content = body.content.strip()
            if not content or len(content) > 2000:
                raise ApiError(422, "content 必填且最多 2000 字符", code="validation_error")
            updates["content"] = content
        if body.category is not None:
            category = body.category.strip().lower()
            if category not in {"preference", "rule", "fact", "workflow", "correction"}:
                raise ApiError(422, "无效的 category", code="validation_error")
            updates["category"] = category
        if body.status is not None:
            status = body.status.strip().lower()
            if status not in {"pending", "active", "rejected", "archived"}:
                raise ApiError(422, "无效的 status", code="validation_error")
            updates["status"] = status
        if body.confidence is not None:
            updates["confidence"] = max(0.0, min(float(body.confidence), 1.0))
        if body.memory_type is not None:
            memory_type = body.memory_type.strip().lower()
            if memory_type not in {"short_term", "long_term"}:
                raise ApiError(
                    422, "memory_type 只能是 short_term / long_term", code="validation_error"
                )
            updates["memory_type"] = memory_type
            if memory_type == "long_term" and body.expires_at is None:
                updates["expires_at"] = None
            elif memory_type == "short_term" and body.expires_at is None:
                memory_cfg = alice_app.config_manager.get("memory", {}) or {}
                updates["expires_at"] = memory_expires_at(memory_cfg, "short_term")
        if body.approval_reason is not None:
            updates["approval_reason"] = body.approval_reason.strip()
        if body.expires_at is not None:
            updates["expires_at"] = body.expires_at
        updated = await alice_app.store.update_memory(memory_id, **updates)
        if updated is None:
            raise ApiError(404, "记忆不存在", code="not_found")
        return ok(updated)

    @app.delete("/api/v1/memories/{memory_id}")
    async def memory_delete(memory_id: int, _: str = Depends(current_admin)) -> JSONResponse:
        deleted = await alice_app.store.delete_memory(memory_id)
        if not deleted:
            raise ApiError(404, "记忆不存在", code="not_found")
        return ok({"deleted": memory_id})

    @app.get("/api/v1/chat/agents")
    async def chat_agents(_: str = Depends(current_admin)) -> JSONResponse:
        agent_cfg = alice_app.config_manager.get("agent", {}) or {}
        default_model = str(alice_app.config_manager.get("providers.default_model", "") or "")
        result = [
            {
                "id": "default",
                "name": str(agent_cfg.get("name") or "Alice"),
                "description": "默认 Agent（全局 Agent 配置）",
                "model_id": default_model,
                "is_default": True,
                "enabled": True,
            }
        ]
        for profile in alice_app.config_manager.get("agents.profiles", []) or []:
            if not isinstance(profile, dict):
                continue
            pid = str(profile.get("id") or "").strip()
            if not pid:
                continue
            result.append(
                {
                    "id": pid,
                    "name": str(profile.get("name") or pid),
                    "description": str(profile.get("description") or ""),
                    "model_id": str(profile.get("model_id") or ""),
                    "is_default": False,
                    "enabled": bool(profile.get("enabled", True)),
                }
            )
        return ok(result)

    # ---- knowledge bases -------------------------------------------------
    @app.get("/api/v1/knowledge-bases")
    async def knowledge_bases_list(_: str = Depends(current_admin)) -> JSONResponse:
        return ok(await alice_app.knowledge_manager.list_builtin_async())

    @app.post("/api/v1/knowledge-bases")
    async def knowledge_bases_create(
        body: KnowledgeBasePayload, _: str = Depends(current_admin)
    ) -> JSONResponse:
        try:
            kb = await alice_app.knowledge_manager.create_builtin(
                body.model_dump(exclude_none=True)
            )
        except ValueError as exc:
            raise ApiError(422, str(exc), code="validation_error") from exc
        return ok({**kb, "document_count": 0, "chunk_count": 0})

    @app.get("/api/v1/knowledge-bases/{kb_id}")
    async def knowledge_base_detail(kb_id: str, _: str = Depends(current_admin)) -> JSONResponse:
        kb = await alice_app.store.get_knowledge_base(kb_id)
        if kb is None:
            raise ApiError(404, "知识库不存在", code="not_found")
        return ok(kb)

    @app.patch("/api/v1/knowledge-bases/{kb_id}")
    async def knowledge_base_update(
        kb_id: str, body: KnowledgeBasePayload, _: str = Depends(current_admin)
    ) -> JSONResponse:
        try:
            kb = await alice_app.knowledge_manager.update_builtin(
                kb_id, body.model_dump(exclude_none=True)
            )
        except ValueError as exc:
            raise ApiError(422, str(exc), code="validation_error") from exc
        if kb is None:
            raise ApiError(404, "知识库不存在", code="not_found")
        return ok(kb)

    @app.delete("/api/v1/knowledge-bases/{kb_id}")
    async def knowledge_base_delete(kb_id: str, _: str = Depends(current_admin)) -> JSONResponse:
        deleted = await alice_app.store.delete_knowledge_base(kb_id)
        if not deleted:
            raise ApiError(404, "知识库不存在", code="not_found")
        return ok({"deleted": kb_id})

    @app.get("/api/v1/knowledge-bases/{kb_id}/documents")
    async def knowledge_documents_list(kb_id: str, _: str = Depends(current_admin)) -> JSONResponse:
        kb = await alice_app.store.get_knowledge_base(kb_id)
        if kb is None:
            raise ApiError(404, "知识库不存在", code="not_found")
        docs = await alice_app.store.list_knowledge_documents(kb_id)
        return ok([{key: value for key, value in doc.items() if key != "content"} for doc in docs])

    @app.post("/api/v1/knowledge-bases/{kb_id}/documents")
    async def knowledge_document_create(
        kb_id: str,
        body: KnowledgeDocumentPayload,
        _: str = Depends(current_admin),
    ) -> JSONResponse:
        content = body.content
        if content is None and body.content_base64:
            try:
                raw = base64.b64decode(body.content_base64)
            except Exception as exc:  # noqa: BLE001
                raise ApiError(422, f"文档内容解码失败: {exc}", code="validation_error") from exc
            try:
                content = alice_app.knowledge_manager.extract_upload_text(
                    str(body.filename or ""), raw
                )
            except ValueError as exc:
                raise ApiError(422, str(exc), code="validation_error") from exc
        try:
            document = await alice_app_add_knowledge_document(
                kb_id,
                title=str(body.title or body.filename or "未命名文档"),
                filename=str(body.filename or ""),
                content=str(content or ""),
            )
        except ValueError as exc:
            raise ApiError(422, str(exc), code="validation_error") from exc
        return ok({key: value for key, value in document.items() if key != "content"})

    @app.delete("/api/v1/knowledge-bases/{kb_id}/documents/{doc_id}")
    async def knowledge_document_delete(
        kb_id: str, doc_id: str, _: str = Depends(current_admin)
    ) -> JSONResponse:
        deleted = await alice_app.knowledge_manager.delete_document(kb_id, doc_id)
        if not deleted:
            raise ApiError(404, "文档不存在", code="not_found")
        return ok({"deleted": doc_id})

    @app.post("/api/v1/knowledge-bases/{kb_id}/reindex")
    async def knowledge_base_reindex(kb_id: str, _: str = Depends(current_admin)) -> JSONResponse:
        try:
            result = await alice_app.knowledge_manager.reindex_kb(kb_id)
        except ValueError as exc:
            raise ApiError(422, str(exc), code="validation_error") from exc
        return ok(result)

    @app.post("/api/v1/knowledge-bases/{kb_id}/search")
    async def knowledge_base_search(
        kb_id: str, body: KnowledgeSearchPayload, _: str = Depends(current_admin)
    ) -> JSONResponse:
        kb = await alice_app.store.get_knowledge_base(kb_id)
        if kb is None:
            raise ApiError(404, "知识库不存在", code="not_found")
        cfg = alice_app.config_manager.get("knowledge", {}) or {}
        target_top_k = max(
            1,
            min(int(body.top_k or kb.get("top_k") or cfg.get("top_k") or 5), 20),
        )
        candidate_top_k = min(20, max(target_top_k * 4, target_top_k))
        hits = await alice_app.knowledge_manager.search_builtin(
            body.query,
            kb_ids=[kb_id],
            top_k=candidate_top_k,
            threshold=body.threshold,
        )
        hits = await alice_app.knowledge_manager._rerank_hits(
            body.query, hits, target_top_k
        )
        return ok(hits)

    @app.get("/api/v1/knowledge/external")
    async def knowledge_external_list(_: str = Depends(current_admin)) -> JSONResponse:
        masked = alice_app.config_manager.get_masked("knowledge")
        return ok(masked.get("external_providers", []))

    @app.post("/api/v1/knowledge/external")
    async def knowledge_external_upsert(
        body: dict[str, Any], _: str = Depends(current_admin)
    ) -> JSONResponse:
        providers = list(
            alice_app.config_manager.get_plain("knowledge").get("external_providers") or []
        )
        payload = dict(body or {})
        provider_id = str(payload.get("id") or "").strip()
        if not provider_id:
            raise ApiError(422, "外部知识库 ID 必填", code="validation_error")
        if not re.fullmatch(r"[\w.\-]{1,80}", provider_id):
            raise ApiError(
                422, "外部知识库 ID 只能包含字母、数字、下划线、点或短横线", code="validation_error"
            )
        existing = next(
            (
                item
                for item in providers
                if isinstance(item, dict) and str(item.get("id") or "") == provider_id
            ),
            None,
        )
        merged = {**(existing or {}), **payload}
        provider_type = str(merged.get("type") or "weknora").strip().lower()
        if provider_type not in {
            "weknora",
            "dify",
            "ragflow",
            "anythingllm",
            "generic_openapi",
        }:
            raise ApiError(422, f"不支持的外部知识库类型: {provider_type}", code="validation_error")
        api_base = str(merged.get("api_base") or "").strip()
        if not api_base:
            raise ApiError(422, "API Base 不能为空", code="validation_error")
        auth_type = str(merged.get("auth_type") or "auto").strip().lower()
        if auth_type not in {"auto", "bearer", "x_api_key", "none"}:
            raise ApiError(422, "认证方式无效", code="validation_error")
        headers = merged.get("headers")
        if headers is None:
            headers = {}
        if not isinstance(headers, dict):
            raise ApiError(422, "额外 Headers 必须是对象", code="validation_error")
        options = merged.get("options")
        if options is None:
            options = {}
        if not isinstance(options, dict):
            raise ApiError(422, "扩展参数必须是对象", code="validation_error")
        old_headers = (
            (existing or {}).get("headers")
            if isinstance((existing or {}).get("headers"), dict)
            else {}
        )
        clean_headers: dict[str, str] = {}
        for key, value in headers.items():
            clean_key = str(key)
            clean_value = str(value)
            if clean_value == MASK and clean_key in old_headers:
                clean_value = str(old_headers[clean_key])
            clean_headers[clean_key] = clean_value
        api_key = merged.get("api_key")
        if api_key is None:
            api_key = ""
        api_key = str(api_key)
        if existing and api_key == MASK:
            api_key = str(existing.get("api_key") or "")
        try:
            timeout = max(1, min(int(merged.get("timeout") or 30), 300))
        except (TypeError, ValueError):
            timeout = 30
        provider = {
            "id": provider_id,
            "name": str(merged.get("name") or "").strip(),
            "type": provider_type,
            "api_base": api_base,
            "api_key": api_key,
            "auth_type": auth_type,
            "dataset_id": str(merged.get("dataset_id") or "").strip(),
            "headers": clean_headers,
            "options": options,
            "timeout": timeout,
            "enabled": bool(merged.get("enabled", True)),
        }
        if existing is not None:
            providers = [
                provider
                if isinstance(item, dict) and str(item.get("id") or "") == provider_id
                else item
                for item in providers
            ]
        else:
            providers.append(provider)
        alice_app.config_manager.update_section("knowledge", {"external_providers": providers})
        masked = alice_app.config_manager.get_masked("knowledge").get("external_providers", [])
        saved = next(
            (item for item in masked if isinstance(item, dict) and item.get("id") == provider_id),
            {},
        )
        return ok(saved)

    @app.delete("/api/v1/knowledge/external/{provider_id}")
    async def knowledge_external_delete(
        provider_id: str, _: str = Depends(current_admin)
    ) -> JSONResponse:
        providers = list(
            alice_app.config_manager.get_plain("knowledge").get("external_providers") or []
        )
        new_providers = [
            item
            for item in providers
            if not (isinstance(item, dict) and str(item.get("id") or "") == provider_id)
        ]
        if len(new_providers) == len(providers):
            raise ApiError(404, f"外部知识库不存在: {provider_id}", code="not_found")
        alice_app.config_manager.update_section("knowledge", {"external_providers": new_providers})
        return ok({"deleted": provider_id})

    @app.post("/api/v1/knowledge/external/test")
    async def knowledge_external_test(
        body: KnowledgeExternalTestPayload, _: str = Depends(current_admin)
    ) -> JSONResponse:
        provider: dict[str, Any] | None = None
        stored = alice_app.config_manager.get_plain("knowledge").get("external_providers") or []
        if body.provider_id:
            provider = next(
                (
                    dict(item)
                    for item in stored
                    if isinstance(item, dict) and str(item.get("id")) == body.provider_id
                ),
                None,
            )
            if provider is None:
                raise ApiError(404, "外部知识库不存在", code="not_found")
        elif body.provider:
            provider = dict(body.provider)
            existing = next(
                (
                    item
                    for item in stored
                    if isinstance(item, dict)
                    and str(item.get("id")) == str(provider.get("id") or "")
                ),
                None,
            )
            if existing and provider.get("api_key") == MASK:
                provider["api_key"] = existing.get("api_key", "")
            if existing and isinstance(provider.get("headers"), dict):
                headers = dict(provider["headers"])
                old_headers = existing.get("headers") or {}
                for key, value in list(headers.items()):
                    if value == MASK and key in old_headers:
                        headers[key] = old_headers[key]
                provider["headers"] = headers
        else:
            raise ApiError(422, "需要提供 provider_id 或 provider 配置", code="validation_error")
        try:
            result = await alice_app.knowledge_manager.test_external_provider(provider)
        except ValueError as exc:
            raise ApiError(422, str(exc), code="external_error") from exc
        except Exception as exc:  # noqa: BLE001
            raise ApiError(502, f"外部知识库测试失败: {exc}", code="external_error") from exc
        return ok(result)

    async def alice_app_add_knowledge_document(
        kb_id: str, *, title: str, filename: str, content: str
    ) -> dict[str, Any]:
        return await alice_app.knowledge_manager.add_document(
            kb_id, title=title, filename=filename, content=content
        )

    # ---- chat projects ---------------------------------------------------
    def _resolve_project_workspace(project: dict[str, Any], *, require_exists: bool = True) -> Path:
        raw = str(project.get("workspace_dir") or "").strip()
        root = Path(alice_app.config_manager.root).resolve()
        if not raw:
            path = root
        else:
            candidate = Path(raw).expanduser()
            if not candidate.is_absolute():
                candidate = root / candidate
            path = candidate.resolve()
        if require_exists and not path.is_dir():
            raise ApiError(422, f"项目工作目录不存在: {path}", code="validation_error")
        return path

    def _project_public(
        project: dict[str, Any], *, session_count: int | None = None
    ) -> dict[str, Any]:
        data = dict(project)
        try:
            data["workspace_path"] = str(_resolve_project_workspace(project, require_exists=False))
        except Exception:
            data["workspace_path"] = str(project.get("workspace_dir") or "")
        if session_count is not None:
            data["session_count"] = session_count
        return data

    def _validate_project_payload(payload: dict[str, Any]) -> dict[str, Any]:
        clean = {k: v for k, v in payload.items() if v is not None}
        if "name" in clean:
            clean["name"] = str(clean["name"]).strip()
            if not clean["name"]:
                raise ApiError(422, "项目名称不能为空", code="validation_error")
        if "workspace_dir" in clean:
            clean["workspace_dir"] = str(clean["workspace_dir"]).strip()
            if clean["workspace_dir"]:
                root = Path(alice_app.config_manager.root).resolve()
                candidate = Path(clean["workspace_dir"]).expanduser()
                if not candidate.is_absolute():
                    candidate = root / candidate
                if not candidate.resolve().is_dir():
                    raise ApiError(
                        422, f"项目工作目录不存在: {candidate.resolve()}", code="validation_error"
                    )
        if clean.get("model_id"):
            model_id = str(clean["model_id"]).strip()
            model_ids = {str(m.get("id")) for m in alice_app.provider_manager.list_models()}
            if model_id and model_id not in model_ids:
                raise ApiError(422, f"模型不存在: {model_id}", code="validation_error")
            clean["model_id"] = model_id
        return clean

    @app.get("/api/v1/chat-projects")
    async def projects_list(_: str = Depends(current_admin)) -> JSONResponse:
        projects = await alice_app.store.list_projects()
        result = []
        for project in projects:
            sessions = await alice_app.store.list_sessions_for_project(str(project["id"]))
            result.append(_project_public(project, session_count=len(sessions)))
        return ok(result)

    @app.post("/api/v1/chat-projects")
    async def projects_create(
        body: ProjectPayload, username: str = Depends(current_admin)
    ) -> JSONResponse:
        clean = _validate_project_payload(body.model_dump(exclude_none=True))
        if not clean.get("name"):
            raise ApiError(422, "项目名称不能为空", code="validation_error")
        project = await alice_app.store.create_project(
            str(clean["name"]),
            description=str(clean.get("description") or ""),
            workspace_dir=str(clean.get("workspace_dir") or ""),
            system_prompt=str(clean.get("system_prompt") or ""),
            model_id=str(clean.get("model_id") or ""),
            created_by=f"web:{username}",
        )
        return ok(_project_public(project, session_count=0))

    @app.get("/api/v1/chat-projects/{project_id}")
    async def projects_detail(project_id: str, _: str = Depends(current_admin)) -> JSONResponse:
        project = await alice_app.store.get_project(project_id)
        if project is None:
            raise ApiError(404, "项目不存在", code="not_found")
        sessions = await alice_app.store.list_sessions_for_project(project_id)
        return ok(_project_public(project, session_count=len(sessions)))

    @app.patch("/api/v1/chat-projects/{project_id}")
    async def projects_update(
        project_id: str, body: ProjectPayload, _: str = Depends(current_admin)
    ) -> JSONResponse:
        project = await alice_app.store.get_project(project_id)
        if project is None:
            raise ApiError(404, "项目不存在", code="not_found")
        clean = _validate_project_payload(body.model_dump(exclude_none=True))
        updated = await alice_app.store.update_project(project_id, **clean)
        if updated is None:
            raise ApiError(404, "项目不存在", code="not_found")
        sessions = await alice_app.store.list_sessions_for_project(project_id)
        return ok(_project_public(updated, session_count=len(sessions)))

    @app.delete("/api/v1/chat-projects/{project_id}")
    async def projects_delete(project_id: str, _: str = Depends(current_admin)) -> JSONResponse:
        deleted = await alice_app.store.delete_project(project_id)
        if not deleted:
            raise ApiError(404, "项目不存在", code="not_found")
        return ok({"deleted": project_id})

    @app.get("/api/v1/chat-projects/{project_id}/sessions")
    async def project_sessions(project_id: str, _: str = Depends(current_admin)) -> JSONResponse:
        project = await alice_app.store.get_project(project_id)
        if project is None:
            raise ApiError(404, "项目不存在", code="not_found")
        sessions = await alice_app.store.list_sessions_for_project(project_id)
        return ok([_session_with_alias(s) for s in sessions])

    @app.post("/api/v1/chat-projects/{project_id}/sessions")
    async def project_session_create(
        project_id: str, _: str = Depends(current_admin)
    ) -> JSONResponse:
        project = await alice_app.store.get_project(project_id)
        if project is None:
            raise ApiError(404, "项目不存在", code="not_found")
        token = uuid.uuid4().hex
        umo = f"webchat:webchat:friend:{token}"
        session = await alice_app.store.get_or_create_session(
            umo, platform="webchat", adapter_id="webchat", title="新对话"
        )
        await alice_app.store.set_session_project(str(session["id"]), project_id)
        fresh = await alice_app.store.get_session(str(session["id"])) or session
        return ok(_session_with_alias(fresh))

    async def _resolve_project_file(
        project_id: str, relative: str
    ) -> tuple[dict[str, Any], Path, Path, str]:
        project = await alice_app.store.get_project(project_id)
        if project is None:
            raise ApiError(404, "项目不存在", code="not_found")
        workspace = _resolve_project_workspace(project)
        rel = str(relative or "").replace("\\", "/").strip().lstrip("/")
        if ".." in Path(rel).parts:
            raise ApiError(422, "无效的文件路径", code="validation_error")
        target = (workspace / rel).resolve() if rel else workspace
        if not target.is_relative_to(workspace):
            raise ApiError(422, "无效的文件路径", code="validation_error")
        return project, workspace, target, rel

    @app.get("/api/v1/chat-projects/{project_id}/files")
    async def project_files(
        project_id: str, path: str = "", _: str = Depends(current_admin)
    ) -> JSONResponse:
        _project, workspace, target, rel = await _resolve_project_file(project_id, path)
        if not target.is_dir():
            raise ApiError(404, "目录不存在", code="not_found")
        skip_dirs = {".git", "node_modules", ".venv", "__pycache__"}
        entries: list[dict[str, Any]] = []
        try:
            children = sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except OSError as exc:
            raise ApiError(400, f"读取目录失败: {exc}", code="read_failed") from exc
        for child in children[:500]:
            if child.is_dir() and child.name in skip_dirs:
                continue
            try:
                stat = child.stat()
            except OSError:
                continue
            entries.append(
                {
                    "name": child.name,
                    "path": child.relative_to(workspace).as_posix(),
                    "is_dir": child.is_dir(),
                    "size": stat.st_size if child.is_file() else 0,
                    "modified": stat.st_mtime,
                }
            )
        return ok({"path": rel, "workspace": str(workspace), "entries": entries})

    @app.get("/api/v1/chat-projects/{project_id}/file")
    async def project_file_preview(
        project_id: str, path: str = Query(...), _: str = Depends(current_admin)
    ) -> JSONResponse:
        _project, _workspace, target, rel = await _resolve_project_file(project_id, path)
        if not target.is_file():
            raise ApiError(404, "文件不存在", code="not_found")
        size = target.stat().st_size
        mime = __import__("mimetypes").guess_type(target.name)[0] or "application/octet-stream"
        if mime.startswith("image/") and size <= 2_000_000:
            raw = base64.b64encode(target.read_bytes()).decode()
            return ok(
                {
                    "path": rel,
                    "size": size,
                    "mime": mime,
                    "kind": "image",
                    "content": f"data:{mime};base64,{raw}",
                }
            )
        if size <= 1_000_000:
            try:
                text = target.read_text(encoding="utf-8")
                return ok(
                    {"path": rel, "size": size, "mime": mime, "kind": "text", "content": text}
                )
            except (UnicodeDecodeError, OSError):
                pass
        return ok({"path": rel, "size": size, "mime": mime, "kind": "binary", "content": ""})

    @app.get("/api/v1/chat-projects/{project_id}/download")
    async def project_file_download(
        project_id: str, path: str = Query(...), _: str = Depends(current_admin)
    ) -> FileResponse:
        _project, _workspace, target, _rel = await _resolve_project_file(project_id, path)
        if not target.is_file():
            raise ApiError(404, "文件不存在", code="not_found")
        return FileResponse(target, filename=target.name)

    # ---- Open API --------------------------------------------------------
    @app.get("/api/v1/open/me")
    async def open_me(principal: dict[str, Any] = Depends(require_scope(None))) -> JSONResponse:
        return ok(
            {
                "username": principal.get("username"),
                "via": principal.get("via"),
                "scopes": principal.get("scopes"),
            }
        )

    @app.get("/api/v1/open/health")
    async def open_health(
        _principal: dict[str, Any] = Depends(require_scope("system")),
    ) -> JSONResponse:
        return ok({"status": "ok", "version": __version__})

    @app.post("/api/v1/open/chat")
    async def open_chat(
        body: OpenChatPayload, principal: dict[str, Any] = Depends(require_scope("chat"))
    ):
        async def stream_events():
            try:
                async for event in alice_app.chat_service.stream_turn(
                    body.message,
                    session_id=body.session_id,
                    project_id=body.project_id,
                    model_id=body.model_id,
                    agent_id=body.agent_id,
                    sender_id=str(principal.get("username") or "api"),
                    sender_name=str(principal.get("username") or "api"),
                    is_admin=(
                        principal.get("via") == "session" or "*" in (principal.get("scopes") or [])
                    ),
                ):
                    yield f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"
            except ChatServiceError as exc:
                yield f"data: {json.dumps({'type': 'error', 'message': str(exc)}, ensure_ascii=False)}\n\n"
            except Exception as exc:  # noqa: BLE001
                yield f"data: {json.dumps({'type': 'error', 'message': str(exc)}, ensure_ascii=False)}\n\n"

        if body.stream:
            return StreamingResponse(
                stream_events(),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
            )
        done: dict[str, Any] = {}
        error = ""
        try:
            async for event in alice_app.chat_service.stream_turn(
                body.message,
                session_id=body.session_id,
                project_id=body.project_id,
                model_id=body.model_id,
                agent_id=body.agent_id,
                sender_id=str(principal.get("username") or "api"),
                sender_name=str(principal.get("username") or "api"),
                is_admin=(
                    principal.get("via") == "session" or "*" in (principal.get("scopes") or [])
                ),
            ):
                if event.get("type") == "done":
                    done = event
                elif event.get("type") == "error" and not error:
                    error = str(event.get("message") or "")
        except ChatServiceError as exc:
            raise ApiError(422, str(exc), code="validation_error") from exc
        return ok(
            {
                "reply": str(done.get("text") or ""),
                "session_id": str(done.get("session_id") or ""),
                "trace_id": str(done.get("trace_id") or ""),
                "usage": done.get("usage") or {},
                "attachments": done.get("attachments") or {},
                "error": str(done.get("error") or error),
            }
        )

    @app.get("/api/v1/open/sessions")
    async def open_sessions(
        limit: int = 100, principal: dict[str, Any] = Depends(require_scope("sessions"))
    ) -> JSONResponse:
        sessions = await alice_app.store.list_sessions(limit=max(1, min(limit, 500)))
        return ok([_session_with_alias(s) for s in sessions])

    @app.get("/api/v1/open/sessions/{session_id}/messages")
    async def open_session_messages(
        session_id: str,
        limit: int = 200,
        _principal: dict[str, Any] = Depends(require_scope("sessions")),
    ) -> JSONResponse:
        session = await alice_app.store.get_session(session_id)
        if session is None:
            raise ApiError(404, "会话不存在", code="not_found")
        messages = await alice_app.store.list_messages(session_id, limit=max(1, min(limit, 1000)))
        return ok(
            {
                "session": _session_with_alias(session),
                "messages": _messages_with_sender_alias(session, messages),
            }
        )

    @app.get("/api/v1/open/projects")
    async def open_projects(
        _principal: dict[str, Any] = Depends(require_scope("projects")),
    ) -> JSONResponse:
        projects = await alice_app.store.list_projects()
        return ok([_project_public(project) for project in projects])

    @app.get("/api/v1/open/projects/{project_id}/sessions")
    async def open_project_sessions(
        project_id: str,
        _principal: dict[str, Any] = Depends(require_scope("projects")),
    ) -> JSONResponse:
        project = await alice_app.store.get_project(project_id)
        if project is None:
            raise ApiError(404, "项目不存在", code="not_found")
        sessions = await alice_app.store.list_sessions_for_project(project_id)
        return ok([_session_with_alias(s) for s in sessions])

    @app.post("/api/v1/open/push")
    async def open_push(
        body: dict[str, Any],
        request: Request,
        principal: dict[str, Any] = Depends(require_scope("im")),
    ):
        try:
            payload = ProactivePushPayload(**body)
        except Exception as exc:  # noqa: BLE001
            raise ApiError(422, f"请求参数无效: {exc}", code="validation_error") from exc
        return await proactive_push(payload, request, str(principal.get("username") or "api"))

    # ---- cron jobs -------------------------------------------------------
    def _normalize_cron_job_payload(
        body: dict[str, Any], existing: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        from alice_agent.core.cron.manager import normalize_cron_job_payload

        try:
            return normalize_cron_job_payload(body, existing)
        except ValueError as exc:
            raise ApiError(422, str(exc), code="validation_error") from exc

    @app.get("/api/v1/cron/jobs")
    async def cron_jobs_list(_: str = Depends(current_admin)) -> JSONResponse:
        jobs = await alice_app.store.list_cron_jobs()
        aliases = alice_app.config_manager.get_umo_aliases()

        def creator_label(raw: str) -> str:
            value = str(raw or "").strip()
            if not value:
                return "未记录"
            if value.startswith("web:"):
                return f"Web 管理员 · {value[4:]}"
            for umo, alias in aliases.items():
                if umo.endswith(f":friend:{value}") or umo.rsplit(":", 1)[-1] == value:
                    return f"{alias}（{value}）"
            return value

        result = []
        for job in jobs:
            created_by = str(job.get("created_by") or "")
            result.append(
                {
                    **job,
                    "target_alias": aliases.get(str(job.get("target_umo") or ""), ""),
                    "created_by_label": creator_label(created_by),
                }
            )
        return ok(result)

    @app.post("/api/v1/cron/jobs")
    async def cron_jobs_create(
        body: CronJobPayload, username: str = Depends(current_admin)
    ) -> JSONResponse:
        clean = _normalize_cron_job_payload(body.model_dump(exclude_none=True))
        clean["created_by"] = f"web:{username}"
        job = await alice_app.store.create_cron_job(clean)
        return ok({**job, "enabled": bool(job.get("enabled"))})

    @app.patch("/api/v1/cron/jobs/{job_id}")
    async def cron_jobs_update(
        job_id: str, body: CronJobPayload, _: str = Depends(current_admin)
    ) -> JSONResponse:
        existing = await alice_app.store.get_cron_job(job_id)
        if existing is None:
            raise ApiError(404, "定时任务不存在", code="not_found")
        patch = body.model_dump(exclude_none=True)
        clean = _normalize_cron_job_payload(patch, existing)
        updated = await alice_app.store.update_cron_job(job_id, **clean)
        return ok(updated)

    @app.delete("/api/v1/cron/jobs/{job_id}")
    async def cron_jobs_delete(job_id: str, _: str = Depends(current_admin)) -> JSONResponse:
        deleted = await alice_app.store.delete_cron_job(job_id)
        if not deleted:
            raise ApiError(404, "定时任务不存在", code="not_found")
        return ok({"deleted": job_id})

    @app.post("/api/v1/cron/jobs/{job_id}/run")
    async def cron_jobs_run(job_id: str, _: str = Depends(current_admin)) -> JSONResponse:
        try:
            result = await alice_app.cron_manager.run_job_now(job_id)
        except KeyError as exc:
            raise ApiError(404, "定时任务不存在", code="not_found") from exc
        return ok(result)

    # ---- sessions / traces / logs / stats -------------------------------
    def _session_with_alias(session: dict[str, Any]) -> dict[str, Any]:
        aliases = alice_app.config_manager.get_umo_aliases()
        alias = aliases.get(str(session.get("umo") or ""), "")
        return {**session, "alias": alias, "display_name": alias or session.get("umo") or ""}

    def _messages_with_sender_alias(
        session: dict[str, Any], messages: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        aliases = alice_app.config_manager.get_umo_aliases()
        platform = str(session.get("platform") or "")
        adapter_id = str(session.get("adapter_id") or "")
        for message in messages:
            if message.get("role") != "user":
                continue
            meta = message.get("meta")
            meta = dict(meta) if isinstance(meta, dict) else {}
            sender_id = str(meta.get("sender_id") or "")
            sender_umo = str(meta.get("sender_umo") or "")
            if not sender_umo and sender_id and ":group:" in str(session.get("umo") or ""):
                sender_umo = f"{platform}:{adapter_id}:friend:{sender_id}"
            sender_alias = aliases.get(sender_umo, "") if sender_umo else ""
            sender_label = sender_alias or str(meta.get("sender_name") or sender_id or "")
            if sender_umo:
                meta["sender_umo"] = sender_umo
            if sender_alias:
                meta["sender_alias"] = sender_alias
            if sender_label:
                meta["sender_label"] = sender_label
            message["meta"] = meta
        return messages

    @app.get("/api/v1/sessions")
    async def sessions_list(
        q: str = "", _: str = Depends(current_admin)
    ) -> JSONResponse:
        query = q.strip()
        if query:
            sessions = await alice_app.store.search_sessions(query, limit=200)
        else:
            sessions = await alice_app.store.list_sessions()
        return ok([_session_with_alias(s) for s in sessions])

    @app.get("/api/v1/sessions/{session_id}/messages")
    async def sessions_messages(session_id: str, _: str = Depends(current_admin)) -> JSONResponse:
        session = await alice_app.store.get_session(session_id)
        if session is None:
            raise ApiError(404, "会话不存在", code="not_found")
        compaction = await alice_app.store.get_latest_compaction(session_id)
        messages = await alice_app.store.list_messages(session_id)
        messages = expand_truncated_tool_messages(messages, alice_app.config_manager.data_dir)
        enriched_session = _session_with_alias(session)
        return ok(
            {
                "session": enriched_session,
                "messages": _messages_with_sender_alias(enriched_session, messages),
                "compaction": compaction,
            }
        )

    @app.get("/api/v1/media/incoming/{filename}")
    async def incoming_media(
        filename: str, download: bool = False, _: str = Depends(current_admin)
    ) -> FileResponse:
        safe_name = Path(filename).name
        if not safe_name or safe_name != filename or safe_name in {".", ".."}:
            raise ApiError(404, "文件不存在", code="not_found")
        base_dir = (Path(alice_app.config_manager.data_dir) / "incoming").resolve()
        path = (base_dir / safe_name).resolve()
        if not path.is_relative_to(base_dir) or not path.is_file():
            raise ApiError(404, "文件不存在", code="not_found")
        return FileResponse(path, filename=safe_name if download else None)

    @app.get("/api/v1/media/public/{token}/{filename}")
    async def public_media(token: str, filename: str) -> FileResponse:
        safe_token = Path(token).name
        safe_name = Path(filename).name
        if (
            not safe_token
            or not safe_name
            or safe_token != token
            or safe_name != filename
            or safe_name in {".", ".."}
        ):
            raise ApiError(404, "文件不存在", code="not_found")
        base_dir = (Path(alice_app.config_manager.data_dir) / "public").resolve()
        path = (base_dir / safe_token / safe_name).resolve()
        if not path.is_relative_to(base_dir) or not path.is_file():
            raise ApiError(404, "文件不存在", code="not_found")
        return FileResponse(path)

    @app.get("/api/v1/sessions/{session_id}/branches")
    async def session_branches(session_id: str, _: str = Depends(current_admin)) -> JSONResponse:
        session = await alice_app.store.get_session(session_id)
        if session is None:
            raise ApiError(404, "会话不存在", code="not_found")
        umo = str(session.get("umo") or "")
        rows = await alice_app.store.list_sessions_for_umo(umo)
        active_id = await alice_app.store.get_active_session_id(umo)
        alias = alice_app.config_manager.get_umo_alias(umo)
        result = []
        for idx, row in enumerate(rows):
            result.append(
                {
                    **row,
                    "alias": alias,
                    "is_active": str(row.get("id")) == active_id or (not active_id and idx == 0),
                    "is_viewing": str(row.get("id")) == session_id,
                }
            )
        return ok(result)

    @app.post("/api/v1/sessions/{session_id}/activate")
    async def session_activate(session_id: str, _: str = Depends(current_admin)) -> JSONResponse:
        session = await alice_app.store.get_session(session_id)
        if session is None:
            raise ApiError(404, "会话不存在", code="not_found")
        await alice_app.store.set_active_session(str(session.get("umo") or ""), session_id)
        return ok({"active_session_id": session_id})

    @app.delete("/api/v1/sessions/{session_id}")
    async def sessions_delete(session_id: str, _: str = Depends(current_admin)) -> JSONResponse:
        await alice_app.store.delete_session(session_id)
        return ok({"deleted": session_id})

    @app.get("/api/v1/traces")
    async def traces_list(limit: int = 50, _: str = Depends(current_admin)) -> JSONResponse:
        traces = await alice_app.store.list_traces(limit=min(limit, 200))
        aliases = alice_app.config_manager.get_umo_aliases()
        enriched: list[dict[str, Any]] = []
        for trace in traces:
            events = await alice_app.store.get_trace(trace["trace_id"])
            by_name: dict[str, list[dict[str, Any]]] = {}
            for event in events:
                by_name.setdefault(str(event.get("event") or ""), []).append(event)
            start_data = (by_name.get("agent_start") or [{}])[0].get("data") or {}
            end_data = (by_name.get("agent_end") or [{}])[0].get("data") or {}
            pipeline_end = (by_name.get("pipeline_end") or [{}])[0].get("data") or {}
            response = (by_name.get("response_sent") or [{}])[0].get("data") or {}
            umo = str(start_data.get("umo") or "")
            error_event = (by_name.get("pipeline_error") or by_name.get("agent_error") or [{}])[0]
            error_data = error_event.get("data") or {}
            status = str(pipeline_end.get("status") or "")
            if not status:
                status = "error" if error_event else "completed"
            enriched.append(
                {
                    **trace,
                    "umo": umo,
                    "alias": aliases.get(umo, ""),
                    "message": str(start_data.get("message") or ""),
                    "model": str(start_data.get("model") or ""),
                    "status": status,
                    "ttft_ms": start_data.get("ttft_ms")
                    or end_data.get("ttft_ms")
                    or (by_name.get("first_token") or [{}])[0].get("data", {}).get("ttft_ms", 0),
                    "duration_ms": end_data.get("duration_ms")
                    or pipeline_end.get("duration_ms")
                    or round((trace["ended_at"] - trace["started_at"]) * 1000, 2),
                    "reply_chars": end_data.get("reply_chars") or response.get("chars") or 0,
                    "tool_calls": len(by_name.get("agent_tool_call") or []),
                    "error": str(error_data.get("error") or ""),
                }
            )
        return ok(enriched)

    @app.get("/api/v1/traces/{trace_id}")
    async def traces_detail(trace_id: str, _: str = Depends(current_admin)) -> JSONResponse:
        return ok(await alice_app.store.get_trace(trace_id))

    def _mcp_plain_servers() -> list[dict[str, Any]]:
        cfg = alice_app.config_manager.get_plain("mcp")
        return list(cfg.get("servers") or [])

    def _normalize_mcp_server_payload(
        payload: dict[str, Any], existing: dict[str, Any] | None
    ) -> dict[str, Any]:
        server = dict(payload or {})
        server_id = str(server.get("id") or "").strip()
        if not server_id:
            raise ApiError(422, "MCP Server ID 必填", code="validation_error")
        transport = str(server.get("transport") or "stdio").strip().lower().replace("-", "_")
        if transport == "streamablehttp":
            transport = "streamable_http"
        if transport not in {"stdio", "streamable_http", "http", "sse"}:
            raise ApiError(422, f"不支持的 MCP transport: {transport}", code="validation_error")
        server["id"] = server_id
        server["transport"] = (
            "streamable_http" if transport in {"http", "streamable_http"} else transport
        )
        defaults: dict[str, Any] = {
            "id": server_id,
            "name": server_id,
            "transport": "stdio",
            "command": "",
            "args": [],
            "env": {},
            "url": "",
            "headers": {},
            "enabled": True,
            "timeout": 30,
        }
        if existing is not None:
            merged = {**existing, **server}
        else:
            merged = {**defaults, **server}
        if merged["transport"] == "stdio":
            if not str(merged.get("command") or "").strip():
                raise ApiError(422, "stdio 模式需要填写命令（command）", code="validation_error")
        else:
            if not str(merged.get("url") or "").strip():
                raise ApiError(422, "HTTP/SSE 模式需要填写 URL", code="validation_error")
        headers = merged.get("headers") or {}
        if isinstance(headers, dict) and existing is None:
            for key, value in headers.items():
                if value == MASK:
                    raise ApiError(
                        422,
                        f"Header {key} 不能保存掩码，请填写真实值",
                        code="validation_error",
                    )
        return merged

    @app.get("/api/v1/mcp/servers")
    async def mcp_servers_list(_: str = Depends(current_admin)) -> JSONResponse:
        masked = alice_app.config_manager.get_masked("mcp").get("servers", [])
        return ok(masked)

    @app.post("/api/v1/mcp/servers")
    async def mcp_server_upsert(
        body: dict[str, Any], _: str = Depends(current_admin)
    ) -> JSONResponse:
        servers = _mcp_plain_servers()
        payload = dict(body or {})
        server_id = str(payload.get("id") or "").strip()
        if not server_id:
            raise ApiError(422, "MCP Server ID 必填", code="validation_error")
        existing = next((s for s in servers if s.get("id") == server_id), None)
        merged = _normalize_mcp_server_payload(payload, existing)
        # Preserve masked header secrets from existing config
        old_headers = (existing or {}).get("headers") if isinstance(existing, dict) else {}
        if isinstance(merged.get("headers"), dict) and isinstance(old_headers, dict):
            for key, value in list(merged["headers"].items()):
                if value == MASK and key in old_headers:
                    merged["headers"][key] = old_headers[key]
        if existing is None:
            servers.append(merged)
        else:
            idx = servers.index(existing)
            servers[idx] = merged
        alice_app.config_manager.update_section("mcp", {"servers": servers})
        await alice_app.mcp_manager.sync_server(server_id)
        masked = alice_app.config_manager.get_masked("mcp").get("servers", [])
        server = next((s for s in masked if s.get("id") == server_id), {})
        status = next((s for s in alice_app.mcp_manager.status() if s.get("id") == server_id), None)
        return ok({"server": server, "status": status})

    @app.delete("/api/v1/mcp/servers/{server_id:path}")
    async def mcp_server_delete(server_id: str, _: str = Depends(current_admin)) -> JSONResponse:
        servers = _mcp_plain_servers()
        new_servers = [s for s in servers if s.get("id") != server_id]
        if len(new_servers) == len(servers):
            raise ApiError(404, f"MCP Server 不存在: {server_id}", code="not_found")
        alice_app.config_manager.update_section("mcp", {"servers": new_servers})
        await alice_app.mcp_manager.sync_server(server_id, wait=False)
        return ok({"deleted": server_id})

    @app.get("/api/v1/mcp/status")
    async def mcp_status(_: str = Depends(current_admin)) -> JSONResponse:
        return ok(alice_app.mcp_manager.status())

    @app.post("/api/v1/mcp/refresh")
    async def mcp_refresh(_: str = Depends(current_admin)) -> JSONResponse:
        # Pick up manual YAML edits before restarting MCP workers.
        alice_app.config_manager.reload()
        await alice_app.mcp_manager.reload()
        return ok(alice_app.mcp_manager.status())

    @app.post("/api/v1/mcp/test")
    async def mcp_test(body: McpTestPayload, _: str = Depends(current_admin)) -> JSONResponse:
        server_cfg = body.server
        if server_cfg is None:
            if not body.server_id:
                raise ApiError(422, "需要提供 server 或 server_id", code="invalid_request")
            server_cfg = alice_app.mcp_manager.get_server_config(body.server_id)
            if server_cfg is None:
                raise ApiError(404, f"MCP Server 不存在: {body.server_id}", code="not_found")
        result = await test_mcp_server(server_cfg, timeout=min(max(body.timeout, 1.0), 60.0))
        return ok(result)

    @app.post("/api/v1/config/reload")
    async def config_reload(_: str = Depends(current_admin)) -> JSONResponse:
        alice_app.config_manager.reload()
        await alice_app.mcp_manager.reload(wait=False)
        return ok({"reloaded": True})

    @app.get("/api/v1/tools")
    async def tools_list(_: str = Depends(current_admin)) -> JSONResponse:
        from alice_agent.core.agent.tools.base import ToolContext

        ctx = ToolContext(
            config_manager=alice_app.config_manager, workspace=alice_app.config_manager.root
        )
        return ok(
            {
                "tools": alice_app.tool_manager.list_tool_entries(ctx),
                "mcp_servers": alice_app.mcp_manager.status(),
            }
        )

    # ---- managed context files (AGENTS.md / SOUL.md / ...) ---------------
    def _context_store(bot_id: str | None = None) -> ContextFileStore:
        if bot_id:
            if alice_app.config_manager.get_bot(bot_id, masked=False) is None:
                raise ApiError(404, f"机器人不存在: {bot_id}", code="not_found")
            try:
                return ContextFileStore(alice_app.config_manager.data_dir, bot_id=bot_id)
            except ValueError as exc:
                raise ApiError(422, str(exc), code="validation_error") from exc
        return ContextFileStore(alice_app.config_manager.data_dir)

    @app.get("/api/v1/meta/context-file-types")
    async def meta_context_file_types(_: str = Depends(current_admin)) -> JSONResponse:
        return ok(CONTEXT_FILE_TYPES)

    @app.get("/api/v1/bot-agents")
    async def bot_agents_list(_: str = Depends(current_admin)) -> JSONResponse:
        bots = []
        for bot in alice_app.config_manager.list_bots(masked=True):
            bot_id = str(bot.get("id") or "")
            effective = alice_app.config_manager.get_agent_config(bot_id)
            if bot_id:
                try:
                    ensure_bot_context_files(alice_app.config_manager.data_dir, bot_id)
                except (OSError, ValueError):
                    pass
            files = _context_store(bot_id).list_files() if bot_id else []
            bots.append(
                {
                    "id": bot_id,
                    "name": str(bot.get("name") or bot_id),
                    "type": str(bot.get("type") or ""),
                    "enable": bool(bot.get("enable", True)),
                    "has_override": alice_app.config_manager.has_bot_agent_override(bot_id),
                    "agent_name": str(effective.get("name") or "Alice"),
                    "model_id": str(effective.get("model_id") or ""),
                    "context_file_count": len(files),
                }
            )
        global_cfg = alice_app.config_manager.get("agent", {}) or {}
        return ok(
            {
                "global": {
                    "name": str(global_cfg.get("name") or "Alice"),
                    "model_id": str(global_cfg.get("model_id") or ""),
                    "context_file_count": len(_context_store().list_files()),
                },
                "bots": bots,
            }
        )

    @app.get("/api/v1/bot-agents/{bot_id}/config")
    async def bot_agent_config_get(bot_id: str, _: str = Depends(current_admin)) -> JSONResponse:
        bot = alice_app.config_manager.get_bot(bot_id, masked=True)
        if bot is None:
            raise ApiError(404, f"机器人不存在: {bot_id}", code="not_found")
        return ok(
            {
                "section": SECTIONS["agent"].to_dict(),
                "values": alice_app.config_manager.get_agent_config(bot_id),
                "has_override": alice_app.config_manager.has_bot_agent_override(bot_id),
                "bot": {"id": bot_id, "name": bot.get("name")},
            }
        )

    @app.put("/api/v1/bot-agents/{bot_id}/config")
    async def bot_agent_config_put(
        bot_id: str, body: dict[str, Any], _: str = Depends(current_admin)
    ) -> JSONResponse:
        if not isinstance(body, dict):
            raise ApiError(422, "请求体必须是对象", code="invalid_body")
        try:
            values = alice_app.config_manager.set_bot_agent_override(bot_id, body)
        except KeyError as exc:
            raise ApiError(404, f"机器人不存在: {bot_id}", code="not_found") from exc
        except ConfigValidationError as exc:
            raise ApiError(
                422,
                "配置校验失败",
                code="validation_error",
                details=exc.errors,
            ) from exc
        if alice_app.hub is not None:
            alice_app.hub.publish("config_changed", {"section": "agent", "bot_id": bot_id})
        return ok(
            {
                "section": SECTIONS["agent"].to_dict(),
                "values": values,
                "has_override": True,
                "restart_required": False,
            }
        )

    @app.delete("/api/v1/bot-agents/{bot_id}/config")
    async def bot_agent_config_delete(bot_id: str, _: str = Depends(current_admin)) -> JSONResponse:
        if alice_app.config_manager.get_bot(bot_id, masked=False) is None:
            raise ApiError(404, f"机器人不存在: {bot_id}", code="not_found")
        values = alice_app.config_manager.clear_bot_agent_override(bot_id)
        if alice_app.hub is not None:
            alice_app.hub.publish("config_changed", {"section": "agent", "bot_id": bot_id})
        return ok(
            {
                "section": SECTIONS["agent"].to_dict(),
                "values": values,
                "has_override": False,
                "restart_required": False,
            }
        )

    @app.get("/api/v1/context-files")
    async def context_files_list(
        bot_id: str | None = Query(None), _: str = Depends(current_admin)
    ) -> JSONResponse:
        return ok(_context_store(bot_id).list_files())

    @app.get("/api/v1/context-files/{name}")
    async def context_file_get(
        name: str, bot_id: str | None = Query(None), _: str = Depends(current_admin)
    ) -> JSONResponse:
        try:
            return ok(_context_store(bot_id).read(name))
        except FileNotFoundError as exc:
            raise ApiError(404, f"上下文文件不存在: {name}", code="not_found") from exc
        except ValueError as exc:
            raise ApiError(422, str(exc), code="validation_error") from exc

    @app.put("/api/v1/context-files/{name}")
    async def context_file_put(
        name: str,
        body: ContextFilePayload,
        bot_id: str | None = Query(None),
        _: str = Depends(current_admin),
    ) -> JSONResponse:
        try:
            saved = _context_store(bot_id).write(name, body.content)
        except ValueError as exc:
            raise ApiError(422, str(exc), code="validation_error") from exc
        return ok(saved)

    @app.delete("/api/v1/context-files/{name}")
    async def context_file_delete(
        name: str, bot_id: str | None = Query(None), _: str = Depends(current_admin)
    ) -> JSONResponse:
        try:
            _context_store(bot_id).delete(name)
        except FileNotFoundError as exc:
            raise ApiError(404, f"上下文文件不存在: {name}", code="not_found") from exc
        except ValueError as exc:
            raise ApiError(422, str(exc), code="validation_error") from exc
        return ok({"deleted": name})

    @app.get("/api/v1/skills")
    async def skills_list(_: str = Depends(current_admin)) -> JSONResponse:
        skills_cfg = alice_app.config_manager.get("skills", {}) or {}
        skills = discover_skills(alice_app.config_manager.root, skills_cfg.get("directories") or [])
        return ok([skill.to_dict() for skill in skills])

    @app.post("/api/v1/skills/import-folder")
    async def skills_import_folder(
        body: SkillImportPayload, _: str = Depends(current_admin)
    ) -> JSONResponse:
        folder_name = str(body.folder_name or "").strip()
        if not folder_name or len(folder_name) > 80 or not re.fullmatch(r"[\w.\- ]+", folder_name):
            raise ApiError(422, "无效的文件夹名称", code="validation_error")
        if ".." in folder_name or "/" in folder_name or "\\" in folder_name:
            raise ApiError(422, "无效的文件夹名称", code="validation_error")
        if not body.files:
            raise ApiError(422, "所选文件夹为空或没有可导入的文件", code="validation_error")
        if len(body.files) > 300:
            raise ApiError(422, "文件数量过多（最多 300 个）", code="validation_error")

        skills_root = (alice_app.config_manager.data_dir / "skills").resolve()
        target_dir = (skills_root / folder_name).resolve()
        if not target_dir.is_relative_to(skills_root):
            raise ApiError(422, "无效的导入目录", code="validation_error")

        decoded: list[tuple[Path, bytes]] = []
        total_bytes = 0
        for item in body.files:
            rel = str(item.path or "").replace("\\", "/").strip("/")
            if not rel or rel.startswith("/") or ".." in Path(rel).parts:
                raise ApiError(422, f"无效的文件路径: {item.path}", code="validation_error")
            try:
                data = base64.b64decode(item.content_base64, validate=False)
            except Exception as exc:  # noqa: BLE001
                raise ApiError(
                    422, f"文件内容解码失败: {item.path}", code="validation_error"
                ) from exc
            if len(data) > 2_000_000:
                raise ApiError(
                    422, f"单个文件过大（最多 2MB）: {item.path}", code="validation_error"
                )
            total_bytes += len(data)
            dest = (target_dir / rel).resolve()
            if not dest.is_relative_to(target_dir):
                raise ApiError(422, f"无效的文件路径: {item.path}", code="validation_error")
            decoded.append((dest, data))
        if total_bytes > 20_000_000:
            raise ApiError(422, "文件总大小过大（最多 20MB）", code="validation_error")

        try:
            if target_dir.exists():
                shutil.rmtree(target_dir)
            target_dir.mkdir(parents=True, exist_ok=True)
            for dest, data in decoded:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
        except OSError as exc:
            raise ApiError(500, f"写入 Skills 文件失败: {exc}", code="write_failed") from exc

        root = Path(alice_app.config_manager.root).resolve()
        try:
            config_path = str(target_dir.relative_to(root))
        except ValueError:
            config_path = str(target_dir)
        skills_cfg = alice_app.config_manager.get_plain("skills")
        directories = list(skills_cfg.get("directories") or [])
        if config_path not in directories:
            directories.append(config_path)
            alice_app.config_manager.update_section("skills", {"directories": directories})
        return ok(
            {
                "folder_name": folder_name,
                "path": config_path,
                "files": len(decoded),
                "directories": directories,
            }
        )

    @app.get("/api/v1/skills/{skill_name}")
    async def skills_detail(skill_name: str, _: str = Depends(current_admin)) -> JSONResponse:
        skills_cfg = alice_app.config_manager.get("skills", {}) or {}
        skills = discover_skills(alice_app.config_manager.root, skills_cfg.get("directories") or [])
        skill = next((s for s in skills if s.name == skill_name), None)
        if skill is None:
            raise ApiError(404, f"Skill 不存在: {skill_name}", code="not_found")
        try:
            content = read_skill_file(skill, "SKILL.md")
        except (OSError, ValueError) as exc:
            raise ApiError(400, f"读取 Skill 失败: {exc}", code="read_failed") from exc
        return ok({**skill.to_dict(), "content": content, "files": list_skill_files(skill)})

    @app.get("/api/v1/skills/{skill_name}/file")
    async def skills_file_detail(
        skill_name: str, path: str = Query(...), _: str = Depends(current_admin)
    ) -> JSONResponse:
        skills_cfg = alice_app.config_manager.get("skills", {}) or {}
        skills = discover_skills(alice_app.config_manager.root, skills_cfg.get("directories") or [])
        skill = next((s for s in skills if s.name == skill_name), None)
        if skill is None:
            raise ApiError(404, f"Skill 不存在: {skill_name}", code="not_found")
        try:
            content = read_skill_file(skill, path)
        except FileNotFoundError as exc:
            raise ApiError(404, f"文件不存在: {path}", code="not_found") from exc
        except (OSError, ValueError) as exc:
            raise ApiError(422, str(exc), code="validation_error") from exc
        return ok({"skill": skill.name, "path": path, "content": content})

    @app.get("/api/v1/audit")
    async def audit_list(
        limit: int = 200,
        action: str = "",
        q: str = "",
        _: str = Depends(current_admin),
    ) -> JSONResponse:
        rows = await alice_app.store.list_audit_logs(limit=limit, action=action, q=q)
        return ok({"items": rows, "total": len(rows)})

    @app.get("/api/v1/logs")
    async def logs_list(limit: int = 200, _: str = Depends(current_admin)) -> JSONResponse:
        logs = alice_app.hub.recent_logs()
        return ok(logs[-min(limit, 500) :])

    @app.get("/api/v1/stats/overview")
    async def stats_overview(_: str = Depends(current_admin)) -> JSONResponse:
        bots = alice_app.platform_manager.list_status()
        usage = await alice_app.store.usage_summary()
        metrics = await alice_app.store.overview_metrics()

        state_counts: dict[str, int] = {}
        for bot in bots:
            state = str(bot.get("status", {}).get("state") or "stopped")
            state_counts[state] = state_counts.get(state, 0) + 1

        mcp_items = alice_app.mcp_manager.status()
        mcp_ready = sum(1 for item in mcp_items if item.get("state") == "ready")
        mcp_error = sum(1 for item in mcp_items if item.get("state") == "error")

        builtin_kbs: list[dict[str, Any]] = []
        try:
            builtin_kbs = await alice_app.knowledge_manager.list_builtin_async()
        except Exception:
            builtin_kbs = []
        external_kbs = alice_app.knowledge_manager.external_providers(enabled_only=False)

        providers_cfg = alice_app.config_manager.get_masked("providers") or {}
        provider_models = [
            model
            for model in (providers_cfg.get("models") or [])
            if isinstance(model, dict) and model.get("enable", True)
        ]
        chat_models = [
            model for model in provider_models if str(model.get("model_type") or "chat") == "chat"
        ]
        health_items = alice_app.provider_manager.health_snapshot()
        health_open = sum(1 for item in health_items if item.get("state") == "open")
        health_half_open = sum(1 for item in health_items if item.get("state") == "half_open")

        skills_count = 0
        try:
            skills_cfg = alice_app.config_manager.get("skills", {}) or {}
            skills_count = len(
                discover_skills(
                    alice_app.config_manager.root,
                    skills_cfg.get("directories") or [],
                )
            )
        except Exception:
            skills_count = 0

        now = time.time()
        started_at = float(getattr(alice_app, "started_at", 0) or 0)
        aliases = alice_app.config_manager.get_umo_aliases()
        recent_sessions: list[dict[str, Any]] = []
        for session in metrics.get("recent_sessions") or []:
            umo = str(session.get("umo") or "")
            alias = aliases.get(umo, "")
            latest = " ".join(str(session.get("last_user_message") or "").split())
            recent_sessions.append(
                {
                    **session,
                    "alias": alias,
                    "display_name": alias or session.get("title") or umo,
                    "last_user_message": latest[:500],
                }
            )
        return ok(
            {
                "bots_total": len(bots),
                "bots_online": state_counts.get("connected", 0),
                "bots_connecting": state_counts.get("connecting", 0),
                "bots_error": state_counts.get("error", 0),
                "bots_stopped": state_counts.get("stopped", 0) + state_counts.get("disabled", 0),
                "sessions": int(metrics["sessions"].get("total") or 0),
                "sessions_active_24h": int(metrics["sessions"].get("active_24h") or 0),
                "messages_total": int(metrics["messages"].get("total") or 0),
                "messages_24h": int(metrics["messages"].get("last_24h") or 0),
                "assistant_messages_24h": int(metrics["messages"].get("assistant_24h") or 0),
                "errors_24h": int(metrics.get("errors_24h") or 0),
                "last_activity_at": float(metrics.get("last_activity_at") or 0),
                "usage": usage,
                "usage_24h": metrics.get("usage_24h") or {},
                "models": metrics.get("models") or [],
                "recent_sessions": recent_sessions,
                "providers": {
                    "sources": len(providers_cfg.get("sources") or []),
                    "models_total": len(provider_models),
                    "chat_models": len(chat_models),
                    "default_model": str(providers_cfg.get("default_model") or ""),
                    "circuit_open": health_open,
                    "circuit_half_open": health_half_open,
                },
                "mcp": {
                    "total": len(mcp_items),
                    "ready": mcp_ready,
                    "error": mcp_error,
                },
                "knowledge": {
                    "builtin": len(builtin_kbs),
                    "external": len(external_kbs),
                    "documents": sum(int(kb.get("document_count") or 0) for kb in builtin_kbs),
                    "chunks": sum(int(kb.get("chunk_count") or 0) for kb in builtin_kbs),
                },
                "cron": {
                    "total": int(metrics["cron"].get("total") or 0),
                    "enabled": int(metrics["cron"].get("enabled") or 0),
                    "next_run_at": metrics["cron"].get("next_run_at"),
                },
                "memory": {
                    "total": int(metrics["memories"].get("total") or 0),
                    "active": int(metrics["memories"].get("active") or 0),
                    "pending": int(metrics["memories"].get("pending") or 0),
                },
                "skills_count": skills_count,
                "runtime": {
                    "version": __version__,
                    "started_at": started_at,
                    "uptime_seconds": max(0.0, now - started_at) if started_at else 0.0,
                    "server_time": now,
                },
            }
        )

    @app.get("/api/v1/stats/trends")
    async def stats_trends(
        hours: int = 24,
        buckets: int = 24,
        _: str = Depends(current_admin),
    ) -> JSONResponse:
        return ok(await alice_app.store.usage_trends(hours=hours, buckets=buckets))

    @app.get("/api/v1/stats/usage")
    async def stats_usage(
        hours: int = 24,
        buckets: int = 24,
        limit: int = 10,
        _: str = Depends(current_admin),
    ) -> JSONResponse:
        hours = max(1, min(int(hours), 24 * 365))
        buckets = max(1, min(int(buckets), 96))
        limit = max(1, min(int(limit), 50))
        details = await alice_app.store.usage_details(hours=hours, limit=limit)
        trends = await alice_app.store.usage_trends(hours=hours, buckets=buckets)
        aliases = alice_app.config_manager.get_umo_aliases()
        sessions: list[dict[str, Any]] = []
        for row in details.get("sessions") or []:
            umo = str(row.get("umo") or "")
            title = str(row.get("title") or "")
            session_id = str(row.get("session_id") or "")
            alias = aliases.get(umo, "")
            sessions.append(
                {
                    **row,
                    "alias": alias,
                    "display_name": alias or title or umo or session_id,
                }
            )
        return ok(
            {
                "hours": hours,
                "since": details.get("since"),
                "until": details.get("until"),
                "summary": details.get("summary") or {},
                "models": details.get("models") or [],
                "sessions": sessions,
                "buckets": trends.get("buckets") or [],
            }
        )

    @app.get("/api/v1/stats/usage/export")
    async def stats_usage_export(
        hours: int = 24,
        format: str = "csv",
        _: str = Depends(current_admin),
    ) -> Response:
        import csv
        import io

        hours = max(1, min(int(hours), 24 * 365))
        details = await alice_app.store.usage_details(hours=hours, limit=50)
        trends = await alice_app.store.usage_trends(hours=hours, buckets=48)
        aliases = alice_app.config_manager.get_umo_aliases()
        rows: list[dict[str, Any]] = []
        summary = details.get("summary") or {}
        rows.append(
            {
                "type": "summary",
                "key": f"last_{hours}h",
                "display_name": "汇总",
                "requests": summary.get("requests", 0),
                "prompt_tokens": summary.get("prompt_tokens", 0),
                "completion_tokens": summary.get("completion_tokens", 0),
                "total_tokens": summary.get("total_tokens", 0),
                "avg_ttft_ms": summary.get("avg_ttft_ms", 0),
                "avg_duration_ms": summary.get("avg_duration_ms", 0),
            }
        )
        for bucket in trends.get("buckets") or []:
            rows.append(
                {
                    "type": "bucket",
                    "key": bucket.get("start") or "",
                    "display_name": "时间分桶",
                    "requests": bucket.get("requests", 0),
                    "prompt_tokens": bucket.get("prompt_tokens", 0),
                    "completion_tokens": bucket.get("completion_tokens", 0),
                    "total_tokens": bucket.get("total_tokens", 0),
                    "avg_ttft_ms": bucket.get("avg_ttft_ms", 0),
                    "avg_duration_ms": bucket.get("avg_duration_ms", 0),
                }
            )
        for model in details.get("models") or []:
            rows.append(
                {
                    "type": "model",
                    "key": model.get("model") or "",
                    "display_name": model.get("model") or "",
                    "requests": model.get("requests", 0),
                    "prompt_tokens": model.get("prompt_tokens", 0),
                    "completion_tokens": model.get("completion_tokens", 0),
                    "total_tokens": model.get("total_tokens", 0),
                    "avg_ttft_ms": model.get("avg_ttft_ms", 0),
                    "avg_duration_ms": model.get("avg_duration_ms", 0),
                }
            )
        for session in details.get("sessions") or []:
            umo = str(session.get("umo") or "")
            session_id = str(session.get("session_id") or "")
            display = (
                aliases.get(umo, "")
                or str(session.get("title") or "")
                or umo
                or session_id
            )
            rows.append(
                {
                    "type": "session",
                    "key": session_id,
                    "display_name": display,
                    "requests": session.get("requests", 0),
                    "prompt_tokens": session.get("prompt_tokens", 0),
                    "completion_tokens": session.get("completion_tokens", 0),
                    "total_tokens": session.get("total_tokens", 0),
                    "avg_ttft_ms": session.get("avg_ttft_ms", 0),
                    "avg_duration_ms": session.get("avg_duration_ms", 0),
                }
            )
        if format.lower() == "json":
            return Response(
                content=json.dumps(
                    {"hours": hours, "exported_at": int(time.time()), "rows": rows},
                    ensure_ascii=False,
                    indent=2,
                ),
                media_type="application/json",
                headers={
                    "Content-Disposition": f'attachment; filename="alice-usage-{hours}h.json"'
                },
            )
        buffer = io.StringIO()
        fieldnames = [
            "type",
            "key",
            "display_name",
            "requests",
            "prompt_tokens",
            "completion_tokens",
            "total_tokens",
            "avg_ttft_ms",
            "avg_duration_ms",
        ]
        writer = csv.DictWriter(buffer, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
        return Response(
            content=buffer.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="alice-usage-{hours}h.csv"'
            },
        )

    @app.get("/api/v1/card-events")
    async def card_events(limit: int = 50, _: str = Depends(current_admin)) -> JSONResponse:
        path = Path(alice_app.config_manager.data_dir) / "card_events.jsonl"
        if not path.is_file():
            return ok([])
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return ok([])
        events: list[dict[str, Any]] = []
        for line in reversed(lines[-max(1, min(limit, 200)) :]):
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return ok(events)

    # ---- JSON-RPC -------------------------------------------------------
    RPC_METHODS = {
        "system.describe",
        "health",
        "bots.list",
        "bots.start",
        "bots.stop",
        "sessions.list",
        "sessions.messages",
        "traces.list",
        "traces.get",
        "providers.list",
        "providers.health",
        "providers.health.reset",
        "skills.list",
        "tools.list",
        "memories.list",
        "audit.list",
        "config.get",
    }

    @app.post("/api/v1/rpc")
    async def rpc_call(
        body: dict[str, Any], request: Request, _: str = Depends(current_admin)
    ) -> JSONResponse:
        req_id = body.get("id")
        method = str(body.get("method") or "")
        params = body.get("params") or {}
        if not isinstance(params, dict):
            return JSONResponse(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32602, "message": "params must be an object"},
                }
            )
        if method not in RPC_METHODS:
            return JSONResponse(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                }
            )
        try:
            if method == "system.describe":
                result: Any = {
                    "name": "Alice_Agent",
                    "version": __version__,
                    "methods": sorted(RPC_METHODS),
                }
            elif method == "health":
                result = {"status": "ok", "version": __version__}
            elif method == "bots.list":
                result = alice_app.platform_manager.list_status()
            elif method in {"bots.start", "bots.stop"}:
                bot_id = str(params.get("bot_id") or "").strip()
                if not bot_id:
                    return JSONResponse(
                        {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "error": {"code": -32602, "message": "bot_id is required"},
                        }
                    )
                if method == "bots.start":
                    await alice_app.platform_manager.start_bot(bot_id)
                else:
                    await alice_app.platform_manager.stop_bot(bot_id)
                result = _bot_status(alice_app, bot_id)
            elif method == "sessions.list":
                result = await alice_app.store.list_sessions(
                    limit=max(1, min(int(params.get("limit") or 100), 1000))
                )
            elif method == "sessions.messages":
                session_id = str(params.get("session_id") or "").strip()
                if not session_id:
                    return JSONResponse(
                        {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "error": {"code": -32602, "message": "session_id is required"},
                        }
                    )
                result = await alice_app.store.list_messages(
                    session_id, limit=max(1, min(int(params.get("limit") or 200), 1000))
                )
            elif method == "traces.list":
                result = await alice_app.store.list_traces(
                    limit=max(1, min(int(params.get("limit") or 50), 500))
                )
            elif method == "traces.get":
                trace_id = str(params.get("trace_id") or "").strip()
                if not trace_id:
                    return JSONResponse(
                        {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "error": {"code": -32602, "message": "trace_id is required"},
                        }
                    )
                result = await alice_app.store.get_trace(trace_id)
            elif method == "providers.list":
                providers = alice_app.config_manager.get_masked("providers")
                result = {
                    "sources": providers.get("sources", []),
                    "models": providers.get("models", []),
                    "default_model": providers.get("default_model", ""),
                    "health": alice_app.provider_manager.health_snapshot(),
                }
            elif method == "providers.health":
                result = alice_app.provider_manager.health_snapshot()
            elif method == "providers.health.reset":
                model_id = params.get("model_id")
                alice_app.provider_manager.reset_health(str(model_id) if model_id else None)
                result = alice_app.provider_manager.health_snapshot()
            elif method == "skills.list":
                skills_cfg = alice_app.config_manager.get("skills", {}) or {}
                skills = discover_skills(
                    alice_app.config_manager.root, skills_cfg.get("directories") or []
                )
                result = [skill.to_dict() for skill in skills]
            elif method == "tools.list":
                result = [
                    {"name": tool.name, "description": tool.description}
                    for tool in alice_app.tool_manager.list_tools()
                ]
            elif method == "memories.list":
                result = await alice_app.store.list_memories(
                    limit=max(1, min(int(params.get("limit") or 100), 500))
                )
            elif method == "audit.list":
                result = await alice_app.store.list_audit_logs(
                    limit=max(1, min(int(params.get("limit") or 200), 1000)),
                    action=str(params.get("action") or ""),
                    q=str(params.get("q") or ""),
                )
            else:  # config.get
                section = str(params.get("section") or "")
                if section not in SECTIONS:
                    return JSONResponse(
                        {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "error": {"code": -32602, "message": f"Unknown section: {section}"},
                        }
                    )
                result = alice_app.config_manager.get_masked(section)
        except KeyError as exc:
            return JSONResponse(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32004, "message": str(exc)},
                }
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("RPC method %s failed", method)
            return JSONResponse(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32000, "message": str(exc)},
                }
            )
        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": result})

    def _save_webchat_attachments(raw_items: Any) -> list[dict[str, Any]]:
        if not isinstance(raw_items, list) or not raw_items:
            return []
        target_dir = Path(alice_app.config_manager.data_dir) / "incoming"
        target_dir.mkdir(parents=True, exist_ok=True)
        root = Path(alice_app.config_manager.root).resolve()
        saved: list[dict[str, Any]] = []
        for raw_item in raw_items[:10]:
            if not isinstance(raw_item, dict):
                continue
            kind = "image" if str(raw_item.get("kind") or "").lower() == "image" else "file"
            name = Path(str(raw_item.get("name") or "").strip()).name
            if not name:
                name = "附件"
            mime_type = str(raw_item.get("mime_type") or "").strip()
            payload = str(raw_item.get("data") or "")
            if payload.startswith("data:"):
                header, _, payload = payload.partition(",")
                if not mime_type and ";" in header:
                    mime_type = header[5:].split(";", 1)[0]
            if not payload:
                continue
            try:
                content = base64.b64decode(payload, validate=True)
            except Exception as exc:  # noqa: BLE001
                raise ChatServiceError(f"附件编码无效: {name}") from exc
            if not content:
                continue
            if len(content) > 20_000_000:
                raise ChatServiceError(f"附件过大（最多 20MB）: {name}")
            suffix = Path(name).suffix.lower()
            if not (suffix and len(suffix) <= 10 and suffix[1:].isalnum()):
                suffix = ".png" if kind == "image" else ".bin"
            target = target_dir / f"{uuid.uuid4().hex}{suffix}"
            try:
                target.write_bytes(content)
            except OSError as exc:
                raise ChatServiceError(f"保存附件失败: {exc}") from exc
            try:
                file_ref = target.resolve().relative_to(root).as_posix()
            except ValueError:
                file_ref = str(target.resolve())
            if not mime_type:
                mime_type = mimetypes.guess_type(name)[0] or (
                    "image/png" if kind == "image" else "application/octet-stream"
                )
            saved.append(
                {
                    "kind": kind,
                    "file": file_ref,
                    "name": name,
                    "mime_type": mime_type,
                }
            )
        return saved

    # ---- Live Chat WebSocket --------------------------------------------
    @app.websocket("/api/v1/live-chat/ws")
    async def live_chat_ws(websocket: WebSocket) -> None:
        await websocket.accept()
        token = websocket.cookies.get(COOKIE_NAME)
        payload = auth.tokens.verify(token or "") if token else None
        if not payload:
            await websocket.send_json({"type": "error", "message": "未登录"})
            await websocket.close(code=4401)
            return
        username = str(payload.get("sub") or "admin")
        send_lock = asyncio.Lock()

        async def send(payload_data: dict[str, Any]) -> None:
            async with send_lock:
                await websocket.send_json(payload_data)

        await send({"type": "ready", "username": username})
        active_task: asyncio.Task[Any] | None = None

        async def run_chat(data: dict[str, Any]) -> None:
            async def on_title(session_id: str, title: str) -> None:
                await send({"type": "session_title", "session_id": session_id, "title": title})

            try:
                attachments = _save_webchat_attachments(data.get("attachments"))
                async for event in alice_app.chat_service.stream_turn(
                    str(data.get("message") or ""),
                    session_id=data.get("session_id") or None,
                    project_id=data.get("project_id") or None,
                    model_id=data.get("model_id") or None,
                    agent_id=data.get("agent_id") or None,
                    sender_id=username,
                    sender_name=username,
                    is_admin=True,
                    on_title=on_title,
                    attachments=attachments,
                ):
                    await send(event)
            except ChatServiceError as exc:
                await send({"type": "error", "message": str(exc)})
            except asyncio.CancelledError:
                try:
                    await send({"type": "cancelled"})
                except Exception:  # noqa: BLE001
                    pass
                raise
            except Exception as exc:  # noqa: BLE001
                logger.exception("Live chat failed")
                try:
                    await send({"type": "error", "message": str(exc)})
                except Exception:  # noqa: BLE001
                    pass

        try:
            while True:
                data = await websocket.receive_json()
                msg_type = str(data.get("type") or "")
                if msg_type == "ping":
                    await send({"type": "pong"})
                elif msg_type == "cancel":
                    if active_task is not None and not active_task.done():
                        active_task.cancel()
                elif msg_type == "chat":
                    if active_task is not None and not active_task.done():
                        await send(
                            {"type": "error", "message": "当前回复尚未结束，请先停止或等待完成"}
                        )
                        continue
                    active_task = asyncio.create_task(run_chat(data))
                else:
                    await send({"type": "error", "message": f"未知消息类型: {msg_type}"})
        except WebSocketDisconnect:
            pass
        except Exception:  # noqa: BLE001
            logger.debug("Live chat WebSocket closed", exc_info=True)
        finally:
            if active_task is not None and not active_task.done():
                active_task.cancel()
                try:
                    await active_task
                except (asyncio.CancelledError, Exception):  # noqa: BLE001
                    pass

    # ---- SSE ------------------------------------------------------------
    @app.get("/api/v1/stream/events")
    async def stream_events(_: str = Depends(current_admin)) -> StreamingResponse:
        async def gen():
            async for event in alice_app.hub.stream():
                yield f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"

        return StreamingResponse(
            gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # ---- WeCom webhook callbacks (public) ------------------------------
    @app.get("/webhooks/wecom/{key}")
    async def wecom_webhook_verify(key: str, request: Request) -> PlainTextResponse:
        adapter = alice_app.platform_manager.find_webhook_adapter(key)
        if adapter is None:
            return PlainTextResponse("not found", status_code=404)
        q = request.query_params
        content, status = adapter.verify_webhook(
            q.get("msg_signature", ""),
            q.get("timestamp", ""),
            q.get("nonce", ""),
            q.get("echostr", ""),
        )
        return PlainTextResponse(content, status_code=status)

    @app.post("/webhooks/wecom/{key}")
    async def wecom_webhook_callback(key: str, request: Request) -> PlainTextResponse:
        adapter = alice_app.platform_manager.find_webhook_adapter(key)
        if adapter is None:
            return PlainTextResponse("not found", status_code=404)
        q = request.query_params
        body = await request.body()
        content, status = await adapter.handle_webhook_post(
            body,
            msg_signature=q.get("msg_signature", ""),
            timestamp=q.get("timestamp", ""),
            nonce=q.get("nonce", ""),
        )
        return PlainTextResponse(content, status_code=status)

    # ---- static frontend -----------------------------------------------
    @app.api_route(
        "/{full_path:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
    )
    async def spa(full_path: str, request: Request):
        if full_path.startswith("api/") or full_path.startswith("webhooks/"):
            return fail(404, "Not found", "not_found")
        if request.method != "GET":
            return fail(405, "Method Not Allowed", "method_not_allowed")
        if dist_dir.is_dir():
            candidate = (dist_dir / full_path).resolve()
            if full_path and candidate.is_file() and candidate.is_relative_to(dist_dir.resolve()):
                return FileResponse(candidate)
            index = dist_dir / "index.html"
            if index.is_file():
                return FileResponse(index)
        return HTMLResponse(
            "<h1>Alice_Agent</h1><p>前端尚未构建。请在 dashboard/ 目录执行 <code>npm install && npm run build</code>。</p>",
            status_code=200,
        )

    return app


def _bot_status(alice_app: Any, bot_id: str) -> dict[str, Any]:
    for item in alice_app.platform_manager.list_status():
        if item["id"] == bot_id:
            return item
    raise ApiError(404, f"机器人不存在: {bot_id}", code="not_found")
