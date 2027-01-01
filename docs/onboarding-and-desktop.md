# 初始化向导与桌面版

本文说明 Alice Agent 首次启动引导、模型配置流程，以及桌面端（Electron 与本地桌面启动器）的使用方式。整体部署与配置说明见 [README.md](../README.md)。

## 1. 初始化流程

首次启动且尚未设置管理员密码时，系统会引导完成最小可用配置：

1. **管理员账户**
   - 打开 Web 管理台（默认 <http://localhost:6185>），在登录页设置管理员密码。
   - 也可以通过 CLI 提前设置：`uv run alice-agent init --admin-password 'your-password'`。
2. **配置对话模型**
   - 登录后若尚无可用默认对话模型，会自动进入 `/setup` 初始化向导。
   - 选择服务模板只会填充 API Base（例如 OpenAI / DeepSeek / DashScope / Moonshot / OpenRouter / Ollama / 自定义）；**供应商源 ID 需要自行填写**。
   - 填写 API Base、API Key、模型名与上下文窗口；支持添加自定义请求头。
   - 支持「获取模型列表」后从下拉列表选择，也支持手动输入模型名。
   - 保存后自动写入供应商源与模型，并设为默认对话模型。
   - 如果已有可用模型但没有默认模型，可直接选择已有模型设为默认。
3. **接入消息渠道**
   - 内置 WebChat 已可直接使用，模型就绪即可开始对话。
   - 可选快速创建企业微信智能机器人（长连接模式），填写实例 ID、显示名称、BotID 与 Secret。
   - 可跳过此步，稍后在「机器人」页面配置企业微信、Telegram 或其他渠道。
4. **完成**
   - 展示就绪检查清单，可进入「实时聊天」或「概览」继续使用。

最小可用标准：**管理员已初始化 + 存在可用默认对话模型**（WebChat 可用）。

后续可随时从右上角账户菜单重新进入初始化向导。相关接口：

- `GET /api/v1/onboarding/status`
- `GET /api/v1/onboarding/provider-models`
- `POST /api/v1/onboarding/model`
- `POST /api/v1/onboarding/default-model`
- `POST /api/v1/onboarding/bot`

## 2. 本地桌面启动器（Python）

适合开发调试或轻量本地使用：

```bash
uv run alice-agent desktop
```

行为：

- 启动本地后端（默认监听 `127.0.0.1`，自动寻找可用端口，从 6185 开始）。
- 若目标端口已有 Alice Agent 服务运行，会复用已有地址并直接打开浏览器。
- 打开浏览器访问管理台，并显示原生控制窗口（无桌面环境可用 `--no-window` 关闭）。
- 可选参数：
  - `--port 6185`：指定本地端口
  - `--no-browser`：不自动打开浏览器
  - `--no-window`：不显示控制窗口
  - `--root` / `--data-dir`：指定工作区与数据目录

## 3. Electron 桌面应用（推荐）

`desktop/` 提供 Electron 桌面壳，将 Python 后端作为 sidecar 可执行文件打包，双击即可启动。

- Electron 主进程负责窗口、系统托盘、单实例锁、日志与生命周期。
- 启动内置 Python 后端并通过 `127.0.0.1` 本地端口加载 Web 管理台。
- 自动寻找可用端口，不会占用已有的其他 Alice Agent 服务。
- 支持多实例 Profile、更新检查、打开数据目录与重启本地服务。
- 打包产物：
  - macOS：`.dmg` + `.zip`
  - Windows：NSIS 安装包 + 便携版 `.exe`
  - Linux：`.AppImage`
- 默认使用系统应用数据目录保存 `workspace/` 与 `data/`，不会写入安装目录。

### 3.1 构建

```bash
cd dashboard && npm install && npm run build && cd ..
uv sync
uv run --with pyinstaller python scripts/build_electron.py
```

输出路径：`desktop/release/`。仓库的 GitHub Actions 工作流 **Build and Release Desktop** 会在 macOS 与 Windows 上构建未签名安装包，并在推送 `v*` 标签时自动发布 GitHub Release（也可在 Actions 页面手动运行并填写发布标签）。正式分发所需的签名、公证与更新配置见 [desktop/README.md](../desktop/README.md)。

开发模式调试 Electron 壳（使用仓库虚拟环境中的后端）：

```bash
cd desktop
npm install
npm start
```

### 3.2 多实例 Profile

通过 `--profile=<名称>` 启动相互隔离的实例：

```bash
Alice\ Agent --profile=work
```

每个 Profile 使用独立的用户数据目录（位于默认用户数据目录下的 `profiles/<profile>/`），包含自己的 `workspace/` 与 `data/`。

### 3.3 数据目录

- **Electron 桌面端**：使用 Electron `app.getPath('userData')`，默认目录随系统：
  - macOS：`~/Library/Application Support/alice-agent-desktop/`
  - Windows：`%APPDATA%\alice-agent-desktop\`
  - Linux：`~/.config/alice-agent-desktop/`
  - 目录内包含 `workspace/`、`data/` 与 `logs/`；后端日志写入 `logs/backend.log`。
- **Python 桌面启动器（冻结打包时）**：默认使用 `_desktop_home` 目录：
  - Windows：`%LOCALAPPDATA%\AliceAgent\`
  - macOS：`~/Library/Application Support/AliceAgent/`
  - Linux：`~/.local/share/alice-agent/`
  - 日志写入 `data/logs/desktop.log`。

可通过环境变量覆盖数据位置：

| 变量 | 说明 |
| --- | --- |
| `ALICE_AGENT_DESKTOP_HOME` | 桌面端用户数据根目录 |
| `ALICE_AGENT_ROOT` | 工作区根目录 |
| `ALICE_AGENT_DATA_DIR` | 数据目录 |
| `ALICE_AGENT_STATIC_DIR` | 前端构建产物目录 |

### 3.4 更新检查与签名

- 托盘/菜单中的「检查更新」会在设置环境变量 `ALICE_AGENT_UPDATE_REPO=owner/repo` 后查询 GitHub Releases 最新版本，并打开下载页面。
- CI 默认关闭代码签名（`CSC_IDENTITY_AUTO_DISCOVERY=false`）。macOS 未签名应用首次打开需右键「打开」；正式发布建议配置 Apple Developer ID / 公证与 Windows Authenticode 签名。
