<p align="center">
  <img src="./dashboard/public/favicon-256.png" width="96" alt="Alice Agent logo" />
</p>

<h1 align="center">Alice Agent</h1>

<p align="center">面向企业与社区的模块化 AI Agent 平台：多 IM Adapter、低延迟流式 Agent Runtime、可扩展工具生态与 Schema 驱动 Web 管理台。</p>

<p align="center">
  <a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/Python-3.12+-3776AB?logo=python&logoColor=white" alt="Python"></a>
  <a href="https://vuejs.org/"><img src="https://img.shields.io/badge/Vue-3-42b883?logo=vue.js&logoColor=white" alt="Vue"></a>
  <a href="https://fastapi.tiangolo.com/"><img src="https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white" alt="FastAPI"></a>
  <a href="./LICENSE"><img src="https://img.shields.io/badge/License-MITNC--1.1-red.svg" alt="License"></a>
</p>

<p align="center">
  <a href="#快速开始">快速开始</a> ·
  <a href="#核心特性">核心特性</a> ·
  <a href="#支持的平台">支持的平台</a> ·
  <a href="#支持的模型服务">模型服务</a> ·
  <a href="#配置说明">配置</a> ·
  <a href="#开发与测试">开发</a> ·
  <a href="#贡献指南">贡献</a>
</p>

---

Alice Agent 是一个可自托管的 AI Agent 底座。它把「消息渠道接入」「Agent 运行」「模型与工具能力」「管理与观测」拆成独立层，适合用来搭建企业微信智能机器人、Telegram Bot 或浏览器内的 Web Chat，也可以作为内部 AI 自动化平台的 Agent 内核。

- 架构设计：[ARCHITECTURE.md](./ARCHITECTURE.md)
- 产品需求：[PRD.md](./PRD.md)
- 初始化向导与桌面版：[docs/onboarding-and-desktop.md](./docs/onboarding-and-desktop.md)
- 示例插件：[examples/README.md](./examples/README.md)

> 这个项目是开发者首次通过纯 Vibe Coding 的方式与 Coding Agent 进行交互开发，目前已经实现了大多数对话型 Agent 的基本能力，由于个人精力有限，测试覆盖面没有那么大，所以应该会有一些小 bug 没有被发现。同样的，这个项目只是在构想层面做了个 MVP 版本，能力也没有市面上的 IM Agent 那么全，如果有机会，后面会考虑补上的。
>
> 开发者先前在使用 AstrBot 的时候发现，这个项目似乎比较沉重，体感有很多的上下文注入导致了 Agent 的回复速度比较偏慢，恰好最近在用 Pi，于是去探究了一下这个项目响应速度快的原因。在了解到是因为渐进式披露这个思路后，动手开始了尝试，没想到真的成了。于是想着分享给大家。

## 核心特性

- **多平台接入**：企业微信智能机器人（长连接 + Webhook）、Telegram Bot（长轮询）、内置 WebChat；支持多机器人实例隔离、会话别名、群聊上下文缓存与群聊回复策略。
- **Agent Runtime**：流式回复与思考过程控制、工具循环、上下文压缩、`AGENTS.md` / `SOUL.md` / `USER.md` 等上下文文件、Skills 渐进披露。
- **记忆与人格**：短期/长期记忆与智能审批、人格与用户策略路由（按机器人/群聊/用户/UMO 匹配）、多 Agent 子代理与实时会话监看。
- **模型与多模态**：OpenAI-compatible Provider，支持对话/视觉输入、ASR、Embedding、Rerank 与图像生成；模型调用顺序、fallback、熔断与健康检查。
- **工具与扩展**：内置安全文件、媒体、卡片、记忆、项目、定时任务与管理工具；支持 `codemode`、`search_tools`、MCP（stdio / Streamable-HTTP / SSE）与本地插件。
- **知识库**：SQLite 混合检索 RAG（Embedding + 关键词 + Rerank）、PDF 文本提取；支持 WeKnora、Dify、RAGFlow、AnythingLLM 与通用 OpenAPI 外部知识库，可按机器人限定范围。
- **Web 管理台**：Vue 3 + Vuetify + Pinia；覆盖概览、实时聊天、会话、项目、机器人、模型、Agent/人格/子代理、知识库、记忆、指令、MCP、工具、Skills、插件、定时任务、主动推送、内容安全、安全审计、日志、Trace 与数据管理。
- **开放能力**：Open API + API Keys + Scopes、JSON-RPC 2.0、Python SDK、CLI 与机器可读 JSON 输出。
- **安全与运维**：单管理员鉴权、白名单、限流、内容安全、审计日志、路径穿越保护、项目信任、工具权限控制；SQLite 自动迁移并备份；支持 Docker 与 Electron 桌面端。

## 支持的平台

| 平台 | 类型 | 说明 |
| --- | --- | --- |
| 企业微信智能机器人 | `wecom_ai_bot` | 官方 SDK 长连接 / Webhook 回调；支持流式回复、图片、文件与模板卡片 |
| Telegram | `telegram` | Bot API 长轮询；支持私聊、群聊、图片与文件 |
| WebChat | 内置 | 浏览器实时聊天；支持流式回复、附件、预览、语音输入与朗读 |
| 更多平台 | 规划中 | 飞书、钉钉、Slack、QQ 等 |

## 支持的模型服务

所有模型统一通过 Provider 管理，默认使用 OpenAI-compatible 接口，可在 Web「模型与供应商」中配置模板或自定义网关。模型类型必须通过真实接口探测或由管理员手动指定。

| 能力 | 模型类型 | 接口 / 说明 |
| --- | --- | --- |
| 对话与视觉输入 | `chat` | `/chat/completions`，支持 SSE 流式、tool call、usage、多模态图片 |
| 语音识别 | `asr` | `/audio/transcriptions`，用于入站语音转写 |
| 向量 | `embedding` | `/embeddings`，用于内置知识库检索 |
| 重排 | `rerank` | `/rerank`，用于知识库检索重排 |
| 图像生成 | `image` | `/images/generations`，用于 `generate_image` 工具与 Web Chat 生成图片 |

内置 Provider 模板包括 OpenAI、DeepSeek、阿里云百炼 / DashScope、Moonshot / Kimi、OpenRouter、Ollama 与自定义 OpenAI-compatible 网关。

## 快速开始

### 环境要求

- Python 3.12+
- [uv](https://docs.astral.sh/uv/)
- Node.js 20+（前端开发/构建需要）
- 可选：Docker / Docker Compose

### 源码启动

下载或克隆本仓库后，在项目根目录执行：

```bash
# 安装后端依赖
uv sync

# 启动服务与 Web 管理台（首次启动会自动初始化配置与数据目录）
uv run alice-agent run
```

打开 <http://localhost:6185>，首次访问会设置管理员密码并进入初始化向导。如需提前初始化配置，也可以先执行 `uv run alice-agent init`（支持 `--admin-password`）：

1. **管理员账户**：设置管理员密码。
2. **模型服务**：填写供应商源 ID、API Base、API Key、模型名，或从接口拉取的模型列表中选择；保存后设为默认对话模型。
3. **消息渠道**：WebChat 已可直接使用；企业微信智能机器人可在此快速创建，也可稍后在「机器人」页面配置。

### 前端开发

```bash
cd dashboard
npm install
npm run dev      # http://localhost:5173，/api 与 /webhooks 代理到 6185
npm run build    # 输出 dashboard/dist，由后端同端口托管
```

### Docker 部署

```bash
docker compose up -d --build
# 访问 http://localhost:6185
# 数据目录：./alice-data，工作区：./workspace
```

### 桌面端

Electron 桌面壳会启动内置 Python 后端并提供原生窗口与系统托盘，默认把数据写入用户目录：

```bash
uv run --with pyinstaller python scripts/build_electron.py
# 输出：desktop/release/
```

开发模式：

```bash
# 后端 + 原生桌面启动器
uv run alice-agent desktop

# 或直接调试 Electron 壳（使用本地虚拟环境后端）
cd desktop
npm install
npm start
```

支持 `--profile=<名称>` 启动多实例隔离数据目录。推送 `v*` 标签或手动运行 GitHub Actions 中的 **Build and Release Desktop** 工作流，会自动构建 macOS（`.dmg` / `.zip`）与 Windows（NSIS 安装包 / 便携版 `.exe`）产物；标签触发时会自动创建 GitHub Release。更多说明见 [desktop/README.md](./desktop/README.md)。

## 配置说明

配置文件位于 `data/config/config.yaml`，首次启动或执行 `alice-agent init` 时自动生成。支持 `${ENV_VAR}` 环境变量引用，密钥字段在 Web 中只显示掩码，不回显明文；`config/config.example.yaml` 提供完整示例。

配置项由 Schema 统一驱动，Web 管理台、校验逻辑与 CLI 复用同一份定义。主要配置段包括：

| 配置段 | 说明 |
| --- | --- |
| `server` / `display` / `streaming` | 监听地址、界面显示、日志级别与流式发送策略 |
| `providers` / `agent` / `agents` | 供应商与模型、Agent 默认行为、自定义 Agent |
| `profiles` / `subagents` | 人格与用户策略路由、多 Agent 子代理 |
| `commands` / `skills` / `tools` / `mcp` | 指令、Skills、工具权限、MCP Server |
| `memory` / `group_chat` / `content_safety` / `rate_limit` | 记忆审批、群聊策略、内容安全、限流 |
| `knowledge` / `projects` / `security` / `aliases` | 知识库、项目工作区、安全策略、会话别名 |

常用环境变量：

| 变量 | 说明 |
| --- | --- |
| `ALICE_AGENT_DATA_DIR` | 指定数据目录（默认 `<root>/data`） |
| `ALICE_AGENT_ROOT` | 指定工作区根目录 |
| `ALICE_AGENT_STATIC_DIR` | 指定前端构建产物目录 |
| `ALICE_AGENT_DESKTOP_HOME` | 桌面端用户数据根目录 |

SQLite Schema 当前为 **v6**，启动时自动执行版本化迁移，并在迁移前备份到 `data/backups/pre_migrate_to_v*.db`。数据目录通常包含：

```text
data/
├── config/config.yaml      # 配置
├── alice.db                # SQLite 数据库
├── context_files/          # 上下文文件（AGENTS.md / SOUL.md 等）
├── skills/                 # Skills
├── plugins/                # 插件
├── incoming/               # 入站媒体与文件
├── prompts/                # Prompt 模板
├── backups/                # 数据库迁移备份
└── card_events.jsonl       # 模板卡片事件
```

### 接入企业微信智能机器人

在 Web「机器人」中创建 `企业微信智能机器人` 实例：

- **长连接（推荐）**：填写 BotID / Secret，保存后自动连接，依赖官方 `wecom-aibot-python-sdk`。
- **Webhook 回调**：填写 Token / EncodingAESKey，可设置 `webhook_uuid`（留空使用机器人 ID），回调地址为：
  - `GET/POST https://<你的域名>/webhooks/wecom/<webhook_uuid 或 bot_id>`
  - 建议通过反向代理把统一入口转发到管理台端口。

### 工具、MCP、Skills 与插件

- **内置工具**：默认不提供本地命令执行；文件读写受工作区与 `tools.protected_paths` 约束，写操作仅管理员可用；媒体工具支持图片、文件、模板卡片、视频下载、音频转写与图像生成。
- **MCP**：支持 stdio、Streamable-HTTP 与 SSE；工具以 `mcp__<server>__<tool>` 命名，默认延迟暴露，可通过 `search_tools` / `codemode` 激活。
- **Skills**：从 `.alice/skills`、`skills`、`~/.alice/skills` 发现 `SKILL.md`，只注入名称/描述/路径，按需通过 `read_skill` 读取完整内容，也支持 `/skill:<name>` 显式调用。
- **插件**：自建轻量协议 `plugin.json + plugin.py setup(api)`，支持工具、指令、Prompt 模板、hook 与配置 Schema；示例见 [examples/plugins/demo_greeter](./examples/plugins/demo_greeter)。

### 开放接口与自动化

- **Open API**：在「开放接口」页面创建 API Key（明文仅展示一次），通过 `Authorization: Bearer <key>` 或 `X-API-Key` 调用 `/api/v1/open/*`，权限范围包括 `chat`、`sessions`、`projects`、`im`、`system` 与 `*`。
- **JSON-RPC**：`POST /api/v1/rpc`，支持 `health`、`bots.list/start/stop`、`sessions.list/messages`、`traces.list/get`、`providers.list/health`、`skills.list`、`tools.list`、`memories.list`、`audit.list`、`config.get` 等方法。
- **Python SDK**：

  ```python
  from alice_agent.sdk import AliceClient

  client = AliceClient("http://127.0.0.1:6185", password="your-password")
  print(client.health())
  ```

- **CLI**：

  ```bash
  alice-agent init                 # 初始化配置与数据目录
  alice-agent run                  # 启动服务与 Web 管理台
  alice-agent check --json         # 校验配置
  alice-agent password --password  # 设置/重置管理员密码
  alice-agent trust --list         # 查看受信任工作区
  alice-agent desktop              # 桌面模式
  alice-agent rpc bots.list --url http://127.0.0.1:6185 --password 'your-password'
  ```

## 项目结构

```text
Alice_Agent/
├── src/alice_agent/
│   ├── app.py / cli.py / desktop.py / sdk.py
│   ├── core/
│   │   ├── agent/        # Agent Runtime、压缩、记忆、子代理、工具
│   │   ├── chat/         # WebChat 服务
│   │   ├── commands/     # 指令系统
│   │   ├── config/       # 配置 Schema 与 Manager
│   │   ├── events/       # 事件模型与总线
│   │   ├── group/        # 群聊上下文
│   │   ├── knowledge/    # 内置 RAG 与外部知识库
│   │   ├── mcp/          # MCP 客户端与管理
│   │   ├── pipeline/     # 消息处理 Stage
│   │   ├── platform/     # Adapter 抽象、Manager、wecom_ai_bot / telegram / mock
│   │   ├── plugins/      # 插件加载与注册
│   │   ├── provider/     # Provider 抽象与 OpenAI-compatible 实现
│   │   ├── safety/       # 内容安全
│   │   ├── session/      # SQLite 存储与迁移
│   │   ├── skills/       # Skills 发现与读取
│   │   └── utils/        # 通用工具
│   └── dashboard/        # FastAPI 管理台 API 与鉴权
├── dashboard/            # Vue 3 + Vuetify + Pinia 管理台
├── desktop/              # Electron 桌面壳
├── packaging/ / scripts/ # 桌面后端与发布构建
├── docs/                 # 初始化与桌面说明
├── examples/             # 示例插件与配置
└── tests/                # 单元测试与集成测试
```

## 开发与测试

```bash
# 后端检查
uv run ruff format --check src tests
uv run ruff check src tests
uv run pytest -q

# 前端构建（包含 vue-tsc 类型检查）
cd dashboard
npm ci
npm run build
```

GitHub Actions 会在每次 push / pull request 时运行后端与前端检查。涉及后端 API、Schema 或前端页面变更时，请同步更新相关测试、类型与文档。

## 后续路线

- 告警与通知中心、插件市场与插件配置完善
- 多管理员 / 角色权限 / TOTP
- 更多 IM Adapter（飞书、钉钉、Slack、QQ 等）
- 知识库扫描 PDF OCR / 外部知识库同步
- 桌面签名与自动安装更新、i18n 与更多运营报表

## 常见问题

### 连接企业微信长连接报 `connecting through a SOCKS proxy requires python-socks`

`websockets`（企业微信 SDK 底层）会读取 `HTTP_PROXY` / `HTTPS_PROXY` / `ALL_PROXY` 环境变量。当系统配置了 SOCKS 代理（如 `ALL_PROXY=socks5://127.0.0.1:7890`）时，需要安装 `python-socks`。

- 当前 `pyproject.toml` 已包含 `python-socks[asyncio]`，重新执行 `uv sync` 即可。
- 如果不需要走代理访问企业微信，可设置 `NO_PROXY=openws.work.weixin.qq.com` 绕过。

### 忘记了管理员密码

在项目根目录执行：

```bash
uv run alice-agent password --password 'new-password'
```

### 首次启动后如何配置模型？

登录后系统会进入初始化向导；也可以随时从右上角账户菜单重新进入。按照向导添加供应商源（ID 需自行填写）、API Base、API Key 与模型名，保存后即可使用 WebChat、企业微信或 Telegram 对话。

## 鸣谢

Alice Agent 的设计与实现受益于以下项目与工具：

- [AstrBot](https://github.com/AstrBotDevs/AstrBot)：参考了项目架构与前端风格。
- [Pi](https://github.com/earendil-works/pi)：低延迟交互能力实现与渐进式披露机制给了开发者很大的启发。
- [OpenCode](https://opencode.ai/)：开发过程中使用的编程工具。
- [DeepSeek](https://www.deepseek.com/)：开发过程中使用的模型。

感谢上述项目及其贡献者。

## License

本项目采用 **MIT + No Capture License (MITNC-1.1)**，完整条款见 [LICENSE](./LICENSE)。

- 如你在自己的 fork 中再分发，请保留 `LICENSE`、版权声明与 SPDX 标识，并遵守其中条款。
