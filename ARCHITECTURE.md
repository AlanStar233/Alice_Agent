# Alice Agent 架构设计

本文描述 Alice Agent 当前实现的系统架构与关键设计决策。产品定位与使用方式见 [README.md](./README.md)，需求基线见 [PRD.md](./PRD.md)。

## 1. 设计目标

Alice Agent 是一个可自托管的模块化 AI Agent 底座，核心目标：

1. **平台差异收敛在 Adapter**：WeCom、Telegram、WebChat 等渠道通过统一消息事件接入，核心 Pipeline、Agent 与 Provider 不感知平台细节。
2. **流式优先、发送与生成解耦**：模型生成不等待网络 ACK；发送端按窗口合并文本并保证最终帧顺序，尽可能降低首字延迟。
3. **配置 Schema 单一来源**：配置项在后端定义一次，Web 表单、校验、CLI 与文档共用同一份 Schema。
4. **能力可插拔**：Provider、Adapter、工具、MCP、Skills、插件各自独立扩展，新增能力不需要修改核心流程。
5. **默认安全与可观测**：单管理员、最小权限、路径与命令边界、审计日志、Trace 与 Usage 全链路可追踪。
6. **配置分层可覆盖**：全局 → 人格/用户策略（Profile）→ 机器人实例覆盖；群聊与策略配置支持全局 + Agent（+ 群）级别覆盖。

## 2. 总体架构

```text
┌──────────────────────────── Web 管理台（Vue 3 + Vuetify + Pinia）────────────────────────────┐
│ 概览 / 实时聊天 / 会话 / 项目 / 机器人 / 群聊 / 模型与供应商 / 开放接口 / Agent 配置 /           │
│ 人格与用户策略 / 子代理 / 知识库 / 记忆 / 指令 / MCP / 工具 / Skills / 插件 / 定时任务 /          │
│ 主动推送 / 内容安全 / 安全与审计 / 日志 / Trace / 数据管理 / 系统设置                            │
└───────────────▲───────────────────────────────▲─────────────────────────────────────────────┘
                │ REST /api/v1/*                │ SSE /api/v1/stream/events · WS live-chat
┌───────────────┴───────────────────────────────┴─────────────────────────────────────────────┐
│                         FastAPI Dashboard / API 层（单管理员鉴权）                            │
│  Auth · Config API · Bot/Provider/MCP/Skills/Plugin/Cron/Knowledge API · Open API + API Keys │
│  JSON-RPC 2.0 · Webhook 路由 · 静态资源托管（dashboard/dist）                                  │
└───────────────────────────────────────────────┬─────────────────────────────────────────────┘
                                                │ 同一 Service / Manager 层（CLI 与 SDK 复用）
┌───────────────────────────────────────────────▼─────────────────────────────────────────────┐
│                                   AliceApp（应用生命周期）                                    │
│ ConfigManager → SessionStore → ProviderManager → ToolManager / PluginManager →              │
│ KnowledgeManager / CronManager → AgentRuntime → PipelineScheduler → PlatformManager          │
└───────┬───────────────────────────────┬───────────────────────────────┬─────────────────────┘
        │ 入站事件                       │ Agent 回合                     │ 出站消息
┌───────▼──────────────────────┐ ┌──────▼───────────────────────┐ ┌─────▼──────────────────────┐
│ Platform Adapters（多实例）   │ │ Pipeline Stages（顺序执行）   │ │ Adapter 发送 / StreamSender │
│ - wecom_ai_bot（长连接/Webhook）│ │ Waking → Whitelist → RateLimit│ │ - WeCom 合并窗口 + 最终帧重试 │
│ - telegram（Bot API 长轮询）   │ │ → ProfileRoute → Command      │ │ - Telegram sendMessage/媒体   │
│ - webchat（ChatService / WS）  │ │ → ContentSafety → GroupContext│ │ - WebChat SSE / WS            │
│ - mock（仅测试内部使用）       │ │ → GroupChatPolicy → Process   │ │                               │
│                                │ │ → Respond                     │ │                               │
└────────────────────────────────┘ └──────┬───────────────────────┘ └──────────────────────────────┘
                                          │
┌─────────────────────────────────────────▼───────────────────────────────────────────────────┐
│                                     Agent Runtime                                          │
│ PromptBuilder（稳定前缀 / 上下文文件 / Skills / 记忆 / 知识注入） · ContextCompactor         │
│ ToolLoop（多步工具调用 / 超时 / 权限 / 结果截断） · 多模态历史图片回传 · 子代理委派            │
│ Streaming Events（text / reasoning / progress / tool_started / tool_finished）              │
└───────┬──────────────────────┬──────────────────────┬──────────────────────┬────────────────┘
        │                      │                      │                      │
┌───────▼────────┐  ┌──────────▼─────────┐  ┌─────────▼──────────┐  ┌────────▼───────────────┐
│ ProviderManager│  │ ToolManager        │  │ KnowledgeManager   │  │ SessionStore（SQLite）   │
│ chat/asr/      │  │ 内置工具 / MCP /    │  │ 内置 RAG + Rerank  │  │ 会话 / 消息 / 压缩 /      │
│ embedding/     │  │ 插件工具 / codemode │  │ 外部知识库适配器    │  │ Trace / Usage / 记忆 /    │
│ rerank/image   │  │ search_tools       │  │                   │  │ 审计 / 项目 / Cron / KB   │
└───────┬────────┘  └──────────┬─────────┘  └─────────┬──────────┘  └────────────────────────┘
        │                      │                      │
┌───────▼──────────────────────┴──────────────────────▼──────────────────────────────────────┐
│ 外部服务：OpenAI-compatible API（对话/ASR/Embedding/Rerank/Image） · MCP Server · 知识库服务   │
└─────────────────────────────────────────────────────────────────────────────────────────────┘
```

## 3. 目录结构

```text
Alice_Agent/
├── src/alice_agent/
│   ├── app.py                 # 应用生命周期与依赖装配
│   ├── cli.py                 # init / run / desktop / check / password / trust / rpc
│   ├── desktop.py             # 本地桌面启动器（本机服务 + 可选原生控制窗口 + 浏览器）
│   ├── sdk.py                 # Python SDK（REST + JSON-RPC）
│   ├── core/
│   │   ├── agent/             # AgentRuntime、Prompt、压缩、记忆、上下文文件、子代理
│   │   │   └── tools/         # 内置工具、ToolManager、内存/项目/Cron/知识库工具
│   │   ├── chat/              # WebChat 服务（附件、历史、流式事件）
│   │   ├── commands/          # 指令注册、解析与内置指令
│   │   ├── config/            # 配置 Schema、Manager、校验与分层覆盖
│   │   ├── cron/              # Cron/Interval/Once 调度
│   │   ├── events/            # 统一事件模型与异步 EventBus
│   │   ├── group/             # 群聊上下文缓存
│   │   ├── knowledge/         # 内置 RAG、分块、Embedding、Rerank、外部适配器
│   │   ├── mcp/               # MCP 客户端（stdio / Streamable-HTTP / SSE）
│   │   ├── pipeline/          # 顺序 Pipeline 与各 Stage
│   │   ├── platform/          # PlatformAdapter 抽象、Registry、Manager、adapters/
│   │   ├── plugins/           # 轻量插件系统（plugin.json + setup(api)）
│   │   ├── prompts/           # Prompt 模板
│   │   ├── provider/          # Provider 抽象、Manager、OpenAI-compatible / mock 源
│   │   ├── safety/            # 内容安全管理
│   │   ├── session/           # SQLite 存储与版本化迁移
│   │   ├── skills/            # SKILL.md 发现与读取
│   │   └── utils/             # 日志、事件 Hub、权限、信任、标识符、解析等
│   └── dashboard/             # FastAPI 应用、鉴权、路由、Schema 与辅助函数
├── dashboard/                 # Vue 3 + Vite + Vuetify + Pinia 管理台
├── desktop/                   # Electron 壳（窗口、托盘、单实例、Profile、更新检查）
├── packaging/                 # PyInstaller 后端 sidecar 打包配置
├── scripts/                   # Electron 构建脚本
├── docs/                      # 初始化向导与桌面端说明
├── examples/                  # 示例插件
├── tests/                     # 单元测试与集成测试
├── config/                    # 配置示例
├── Dockerfile / docker-compose.yml
└── pyproject.toml
```

## 4. 消息处理链路

1. Adapter 接收平台原始事件，转换为统一 `IncomingMessage` / `AstrMessageEvent`。
2. `EventBus` 按会话 UMO 调度任务并支持取消当前会话生成；`/stop` 与 WebChat 停止共用取消机制。
3. `PipelineScheduler` 顺序执行 Stage：
   - `WakingCheckStage`：唤醒条件与 @/唤醒词判断。
   - `WhitelistCheckStage`：按机器人配置检查用户/群白名单。
   - `RateLimitStage`：按会话 UMO 滑动窗口限流。
   - `ProfileRouteStage`：按机器人、UMO、会话类型、发送者、群组等路由人格/用户策略，记录 `profile_routed` Trace。
   - `CommandStage`：解析前缀指令，支持权限、禁用、内置指令、自定义指令、Prompt 模板与 `/skill:<name>`。
   - `ContentSafetyStage`：关键词/正则/长度/模型审核，执行拦截或告警，记录 Trace 与审计。
   - `GroupContextStage`：缓存群聊上下文并注入后续回合。
   - `GroupChatPolicyStage`：按 all / mention / keyword / smart / disabled 策略决定是否回复；支持按群/Agent 覆盖与积极性概率门控。
   - `ProcessStage`：调用 `AgentRuntime.run_turn()` 执行对话。
   - `RespondStage`：将回复交给 Adapter 的普通或流式发送逻辑。
4. 每个阶段与关键动作写入 `trace_events`，Usage 写入 `usage` 表，并通过 `EventHub` 实时推送到管理台。

### 4.1 流式发送

- WeCom 长连接使用 `StreamSender`：生成器只更新最新累计文本；后台发送协程按合并窗口发送快照，最终帧保序并支持重试；工具/思考进度通过占位文本展示，答案开始后自动替换。
- WebChat 通过 WebSocket 推送 `start / delta / reasoning / progress / tool / session_title / done / error / cancelled` 事件。
- Telegram 等不支持原生流式的 Adapter 使用基类回退：收集完整回复后分段发送。
- 模板卡片、图片、文件等出站组件由 Adapter 按自身能力映射或降级。

## 5. 平台 Adapter 层

- `PlatformAdapter` 定义生命周期（`start` / `stop`）、`convert_message`、`create_event`、`send`、`send_streaming`、`send_by_session`。
- `registry` 注册内置 Adapter，`PlatformManager` 管理多机器人实例生命周期、热重启与状态上报；单个实例启动失败不影响其他实例。
- 当前内置 Adapter：
  - `wecom_ai_bot`：官方 SDK 长连接与 Webhook 回调，支持验签/AES 解密、图片/文件/语音、模板卡片与事件持久化。
  - `telegram`：Bot API 长轮询，支持私聊/群聊、白名单、文本与图片/文件收发、主动推送。
  - `webchat`：由 `ChatService` 提供浏览器会话服务，与 IM 共用会话、Trace、Usage 与记忆体系。
  - `mock`：仅用于测试，不在生产 Adapter 列表中暴露。

## 6. Agent Runtime 与上下文工程

- **Prompt 分区**：角色与全局规则、上下文文件、Skills 摘要、记忆、知识库片段、运行时信息等按稳定前缀优先排列，动态信息后置。
- **上下文文件**：`AGENTS.md` / `SOUL.md` / `USER.md` / `CLAUDE.md` 与自定义文件，按全局模板与 `data/context_files/bots/<bot_id>/` 实例副本管理；不自动修改用户文件。
- **Skills**：发现 `SKILL.md`（工作区、`.alice/skills`、`skills`、`~/.alice/skills`），只注入名称/描述/路径，按需通过 `read_skill` 读取正文与配套文件。
- **工具循环**：支持多步调用、步数/超时限制、工具结果截断到临时文件并保留预览；`tools.allow/deny`、`protected_paths` 与调用上下文权限共同约束。
- **上下文压缩**：按 token 预算触发，生成结构化摘要并保留最近窗口，避开 turn 边界，支持上下文溢出后恢复；历史图片按 `agent.history_image_limit` 回传为多模态内容。
- **记忆**：SQLite 存储，作用域 `session` / `global`，类型 `short_term` / `long_term`；支持 smart / manual / auto 审批策略与强制审批关键词；Agent 可通过工具或 `/remember` 写入。
- **人格与用户策略**：`profiles` + `rules` 按优先级匹配机器人、UMO 前缀/精确值、会话类型、发送者、群组；支持 Agent 名称、模型、Prompt、推理展示、压缩等覆盖。
- **子代理**：`delegate_to_subagent` 创建独立上下文、模型、工具权限与临时会话；默认 `max_depth=1`，子代理固定禁用再次委派、记忆写入与会话别名修改，会话标记 `platform=subagent` 并可实时监看。
- **知识注入**：每轮按机器人知识库范围检索，按字符预算注入 Prompt，并要求回答带 `[来源: 知识库 / 文档]` 引用。
- **模型自操作工具**：Cron、项目、文件写入等工具受管理员/创建者权限与工作区路径约束；受限路径自动校验与审计。

## 7. Provider 与模型能力

- `ProviderManager` 管理 Provider 源、模型列表、默认模型、fallback/调用顺序、重试、健康检查与熔断。
- `OpenAICompatibleProvider` 支持：
  - `chat_stream`：SSE 流式、tool call 聚合、usage、reasoning 开关、模型级 `api_base` 覆盖与 `custom_extra_body`。
  - `embed`：`/embeddings`。
  - `transcribe`：`/audio/transcriptions`。
  - `rerank`：`/rerank`。
  - `generate_image`：`/images/generations`，返回图片字节并转为 data URL。
- 模型类型：`chat`、`asr`、`embedding`、`rerank`、`image`。模型类型必须通过真实接口探测或管理员手动指定，不按模型名猜测。
- 熔断器按模型状态统计连续失败，支持冷却、半开探测与 Trace 记录；后台健康检查可通过 `providers.health_check` 开启。
- Provider 支持 before/after hooks，可由插件扩展请求与响应处理。

## 8. 工具、MCP、插件与知识库

### 8.1 工具系统

- `ToolManager` 聚合内置工具、MCP 工具与插件工具，执行时统一处理权限、超时、错误与结果截断。
- 内置工具覆盖文件读取/搜索、Skills 读取、图片/文件/卡片附件、视频下载与转写、图像生成、记忆工具、知识库工具、项目/Cron 管理、管理员文件写入等。
- MCP 工具命名 `mcp__<server>__<tool>`，默认延迟暴露，可通过 `search_tools` 与 `codemode` 激活，减少 Prompt token 占用。

### 8.2 MCP

- `McpManager` 支持 stdio、Streamable-HTTP 与 SSE；启动时后台连接，单个服务失败不阻塞主应用；支持热重载、状态轮询、连通性测试与工具列表查看。

### 8.3 插件

- 自建轻量协议：插件目录包含 `plugin.json` 与入口 Python 文件，入口定义 `setup(api)`。
- `PluginAPI` 支持注册工具、指令、Prompt 模板、工具前后 hook 与 Provider hook；支持配置 Schema、启停与热重载。
- 插件配置中的 secret 字段脱敏存储与展示；插件异常被隔离，不影响主流程。
- 不兼容 AstrBot 插件 API，仅借鉴其模块化思想。

### 8.4 知识库

- 内置 RAG：SQLite 存储知识库、文档与分块；文本分块后使用配置的 Embedding 模型生成向量。
- 检索：关键词稀疏评分与向量 cosine 混合（`sparse * 0.4 + dense * 0.6`），支持分数阈值与 Top K；可选 Rerank（本地启发式或调用 `rerank` 类型模型）。
- 外部知识库适配器：WeKnora、Dify、RAGFlow、AnythingLLM 与通用 OpenAPI；支持单独测试连接与统一检索。
- 机器人可通过 `knowledge_mode` / `knowledge_scope` 限定可访问知识库范围；外部检索失败自动降级/记录日志。

## 9. 存储与数据迁移

SQLite 数据库位于 `data/alice.db`，当前 Schema 版本 **v6**。启动时自动执行增量迁移，迁移前备份到 `data/backups/pre_migrate_to_v*_*.db`。

主要数据表：

| 表 | 说明 |
| --- | --- |
| `sessions` / `messages` | 会话与消息（含 meta、项目归属、分支） |
| `compactions` | 上下文压缩摘要记录 |
| `trace_events` | Trace 事件流 |
| `usage` | 模型请求 Token、TTFT、耗时与用量明细 |
| `kv_store` | 会话分支等键值状态 |
| `memories` | 记忆内容、类型、作用域、审批状态与过期时间 |
| `audit_logs` | 管理操作与安全事件审计 |
| `chat_projects` | 项目、工作目录、项目指令与模型 |
| `api_keys` | Open API Key（哈希存储）与 Scopes |
| `cron_jobs` | 定时任务、调度与执行记录 |
| `knowledge_bases` / `knowledge_documents` / `knowledge_chunks` | 内置知识库与向量分块 |

所有 SQLite 异步访问基于线程执行并加锁，保证同一进程内并发读写安全。

## 10. Web 管理台与开放接口

- **前端**：Vue 3 + Vite + TypeScript + Pinia + Vuetify；路由守卫处理登录与初始化向导；`meta` store 缓存后端 Schema 与 Adapter 元数据；SSE 用于实时日志/Trace/事件，WebSocket 用于实时聊天。
- **REST API**：`/api/v1/*`，统一响应 `{ data, error }`；`/api/v1/meta/*` 导出配置 Schema、Adapter 与模板；OpenAPI 由 FastAPI 生成。
- **实时事件**：`/api/v1/stream/events`（SSE）、`/api/v1/live-chat/ws`（WebSocket）。
- **Open API**：`/api/v1/open/*`，通过 API Key（Bearer / X-API-Key）与 Scope 鉴权，支持 `chat`、`sessions`、`projects`、`im`、`system`、`*`。
- **JSON-RPC**：`POST /api/v1/rpc`，支持健康检查、机器人列表/启停、会话/消息、Trace、Provider 健康、工具/Skills/记忆/审计/配置查询等方法。
- **Python SDK**：`alice_agent.sdk.AliceClient` 封装登录、REST 与 JSON-RPC 调用。
- **CLI**：`alice-agent init / run / desktop / check / password / trust / rpc`，支持 `--json` 输出供自动化使用。
- **Webhook**：`/webhooks/wecom/<webhook_uuid 或 bot_id>` 支持 GET/POST 回调验签与解密。

### 10.1 配置分层

- `ConfigManager` 加载 `data/config/config.yaml`，支持 `${ENV_VAR}` 引用、Schema 校验、脱敏输出与热更新。
- Agent 配置合并顺序：全局 → Profile（人格/用户策略）→ 机器人实例覆盖（`bot_overrides`）。
- 策略配置（内容安全、限流、知识库、工具权限等）支持全局与 Agent 级覆盖；群聊支持全局 → Agent → 群级别覆盖。
- 配置项通过 `schema.py` 定义，字段包含类型、默认值、选项、条件显示、校验范围、是否热生效与占位提示。

## 11. 安全与权限

- 单管理员登录（密码哈希存储、会话 Cookie），首次初始化可通过登录页或 CLI 完成。
- 所有变更类管理 API 写入 `audit_logs`；白名单拒绝、限流、指令越权、内容安全拦截等安全事件同步审计。
- 路径安全：项目/工作区/上下文文件/知识库文件均进行路径规范化与穿越校验；管理员文件写入受 `tools.protected_paths` 限制。
- 项目信任：开启 `security.require_workspace_trust` 后，未受信任工作区不加载工作区 `AGENTS.md` 与 Skills。
- 内容安全：支持拦截/告警、关键词/正则/长度/模型审核、豁免规则与失败放行策略。
- Agent 自操作权限：Cron 与项目记录创建者，普通用户只能管理自己的资源；`write_file` / `edit_file` 等仅管理员可用。
- 密钥仅存配置/环境变量，Web 读取时脱敏显示，编辑时可用掩码占位保留原值。

## 12. 配置与部署

- 数据目录与工作区分离：`ALICE_AGENT_DATA_DIR`、`ALICE_AGENT_ROOT`；静态资源可指定 `ALICE_AGENT_STATIC_DIR`。
- Docker：多阶段构建（Node 22 构建管理台、Python 3.12 运行后端），`docker compose up -d --build` 暴露 6185。
- 桌面端：
  - Electron 壳（`desktop/`）作为主分发方案，打包 Python 后端 sidecar 与前端构建产物；`scripts/build_electron.py` 驱动 PyInstaller + electron-builder。
  - 支持多实例 `--profile=<name>`、托盘/单实例、自动端口、日志定位与 GitHub Release 更新检查（`ALICE_AGENT_UPDATE_REPO`）。
  - CI 工作流 `.github/workflows/build-desktop.yml` 在 macOS / Windows 构建安装包，并在推送 `v*` 标签或手动触发时自动创建 GitHub Release；默认未签名，签名与公证配置见 `desktop/README.md`。
  - Python 桌面启动器 `alice-agent desktop` 用于开发或轻量本地使用，支持控制窗口、自动打开浏览器与复用已运行实例。

## 13. 测试与质量保障

- 后端：`pytest` + `pytest-asyncio`，覆盖配置、Provider、Tool、Agent、Adapter、Dashboard、MCP、WCS 加密与端到端 Mock Pipeline。
- 前端：`vue-tsc --noEmit` 类型检查 + Vite 构建。
- 代码质量：Ruff 格式化与 Lint，CI 在 push/PR 上运行后端与前端检查。
- 测试内部使用 `tests/conftest.py` 注入的 Mock Provider/Adapter；生产默认配置不包含 Mock 源。

## 14. 扩展点

- **新增 IM 平台**：继承 `PlatformAdapter` 并注册到 `registry`，实现消息转换与发送接口；在 Schema 中补充 Adapter 字段与元数据。
- **新增 Provider 能力**：在 Provider 类实现对应方法并在 `ProviderManager` 中按模型类型调度。
- **新增工具**：实现 `FunctionTool` 并注册到内置工具列表，或通过 MCP Server / 插件提供。
- **新增知识库适配器**：实现外部检索适配器并在 `knowledge.external_providers` 类型中声明。
- **新增配置项**：在 `core/config/schema.py` 的对应 Section 添加字段并补充默认配置；Web 表单自动生成。
