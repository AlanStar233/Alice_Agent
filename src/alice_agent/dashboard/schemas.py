"""Pydantic request payload models for the dashboard/Open API."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class AuthBody(BaseModel):
    username: str | None = None
    password: str


class BotPayload(BaseModel):
    id: str | None = None
    type: str | None = None
    name: str | None = None
    enable: bool | None = None
    config: dict[str, Any] | None = None


class SimulatePayload(BaseModel):
    text: str
    user_id: str = "local"
    group_id: str | None = None


class ProviderTestPayload(BaseModel):
    model_id: str | None = None


class ContextFilePayload(BaseModel):
    content: str


class SkillImportFile(BaseModel):
    path: str
    content_base64: str


class SkillImportPayload(BaseModel):
    folder_name: str
    files: list[SkillImportFile]


class AliasPayload(BaseModel):
    umo: str
    alias: str


class MemoryPayload(BaseModel):
    scope: str = "session"
    scope_id: str = ""
    content: str
    category: str = "preference"
    status: str = "active"
    confidence: float = 1.0
    source: str = "manual"
    source_trace_id: str = ""
    memory_type: str = "long_term"
    approval_reason: str = ""


class MemoryUpdatePayload(BaseModel):
    content: str | None = None
    category: str | None = None
    status: str | None = None
    confidence: float | None = None
    memory_type: str | None = None
    approval_reason: str | None = None
    expires_at: float | None = None


class ProactivePushPayload(BaseModel):
    target_umo: str
    msg_type: str = "text"  # text | markdown | card
    content: str = ""
    image_url: str = ""
    image_data: str = ""
    image_name: str = ""
    card_type: str = "text_notice"
    title: str = ""
    desc: str = ""
    sub_title: str = ""
    url: str = ""


class McpTestPayload(BaseModel):
    server_id: str | None = None
    server: dict[str, Any] | None = None
    timeout: float = 10.0


class ApiKeyPayload(BaseModel):
    name: str
    scopes: list[str] = ["chat"]


class ProjectPayload(BaseModel):
    name: str | None = None
    description: str | None = None
    workspace_dir: str | None = None
    system_prompt: str | None = None
    model_id: str | None = None


class CronJobPayload(BaseModel):
    name: str | None = None
    schedule_type: str | None = None
    cron_expr: str | None = None
    interval_seconds: int | None = None
    run_at: float | None = None
    target_umo: str | None = None
    prompt: str | None = None
    enabled: bool | None = None


class KnowledgeBasePayload(BaseModel):
    name: str | None = None
    description: str | None = None
    embedding_model_id: str | None = None
    chunk_size: int | None = None
    chunk_overlap: int | None = None
    top_k: int | None = None
    score_threshold: float | None = None


class KnowledgeDocumentPayload(BaseModel):
    title: str | None = None
    filename: str | None = None
    content: str | None = None
    content_base64: str | None = None


class KnowledgeSearchPayload(BaseModel):
    query: str
    top_k: int | None = None
    threshold: float | None = None


class KnowledgeExternalTestPayload(BaseModel):
    provider_id: str | None = None
    provider: dict[str, Any] | None = None


class OpenChatPayload(BaseModel):
    message: str
    session_id: str | None = None
    project_id: str | None = None
    model_id: str | None = None
    agent_id: str | None = None
    stream: bool = False


class OnboardingModelPayload(BaseModel):
    source_id: str = "openai"
    api_base: str
    api_key: str = ""
    headers: dict[str, str] | None = None
    model: str
    context_tokens: int = 128000


class OnboardingDefaultModelPayload(BaseModel):
    model_id: str


class OnboardingBotPayload(BaseModel):
    id: str
    name: str = ""
    bot_id: str
    secret: str
    enable: bool = True


class OnboardingProviderModelsPayload(BaseModel):
    source_id: str = "openai"
    api_base: str
    api_key: str = ""
    headers: dict[str, str] | None = None
