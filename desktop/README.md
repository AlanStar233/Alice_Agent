# Alice Agent Desktop

Electron 桌面壳：将 Alice Agent Python 后端打包为 sidecar 可执行文件，并提供原生窗口、系统托盘、多实例 Profile 与更新检查。

## 功能

- 启动内置 Python 后端（`AliceAgentBackend` / `AliceAgentBackend.exe`），仅监听 `127.0.0.1` 本地端口。
- 使用 `BrowserWindow` 加载本地 Web 管理台，并创建系统托盘菜单。
- 单实例锁；自动选择可用端口；显示后端日志路径。
- 支持 `--profile=<名称>` 多实例隔离数据目录。
- 托盘/应用菜单支持：打开管理台、重启本地服务、检查更新、打开数据目录、退出。
- 更新检查：设置 `ALICE_AGENT_UPDATE_REPO=owner/repo` 后查询 GitHub Releases 最新版本并打开下载页。

## 构建

```bash
cd dashboard
npm install
npm run build
cd ..
uv sync
uv run --with pyinstaller python scripts/build_electron.py
```

构建脚本会：

1. 构建前端（可加 `--skip-frontend` 跳过）
2. 使用 PyInstaller 将 Python 后端打包到 `desktop/backend/`
3. 使用 electron-builder 生成桌面安装包到 `desktop/release/`

产物：

- macOS：`Alice Agent-<version>-<arch>.dmg` + `.zip`
- Windows：`Alice Agent-Setup-<version>-<arch>.exe`（NSIS 安装包）与 `Alice Agent-Portable-<version>-<arch>.exe`（便携版）

## GitHub Actions 自动发布

仓库工作流 `.github/workflows/build-desktop.yml`（**Build and Release Desktop**）会：

- 在 `macos-latest` 与 `windows-latest` 上构建桌面安装包
- 任一次构建产物都会上传为 Actions Artifact
- 推送 `v*` 标签时自动创建 GitHub Release 并上传 macOS/Windows 产物
- 也可以在 Actions 页面手动运行：填写 `tag`（如 `v0.1.0`）即可发布 Release；`tag` 留空则只构建并上传 Artifact；可勾选 `prerelease`

发布新版本示例：

```bash
git tag v0.1.0
git push origin v0.1.0
```

## 开发模式

```bash
cd desktop
npm install
npm start
```

开发模式优先使用仓库内 `.venv/bin/alice-agent desktop` 作为后端；如果不存在，则回退到 `python -m alice_agent desktop`。

## 数据目录

Electron 使用 `app.getPath('userData')` 保存数据，默认包含：

- `workspace/`：工作区
- `data/`：配置、SQLite 数据库、Skills、插件等
- `logs/backend.log`：内置后端日志

使用 Profile 时，数据位于 `<userData>/profiles/<profile>/`。

## 环境变量

| 变量 | 说明 |
| --- | --- |
| `ALICE_AGENT_UPDATE_REPO` | `owner/repo`，启用检查更新 |
| `ALICE_AGENT_DESKTOP_HOME` | 覆盖 Python 桌面启动器数据目录 |
| `ALICE_AGENT_ROOT` | 工作区根目录 |
| `ALICE_AGENT_DATA_DIR` | 数据目录 |
| `ALICE_AGENT_STATIC_DIR` | 前端构建产物目录 |

## 签名与公证

GitHub Actions 工作流默认产出未签名安装包。正式分发前请配置：

- macOS：`CSC_LINK`、`CSC_KEY_PASSWORD`，以及公证凭据
  `APPLE_ID`、`APPLE_APP_SPECIFIC_PASSWORD`、`APPLE_TEAM_ID`，并移除工作流中的
  `CSC_IDENTITY_AUTO_DISCOVERY=false`。
- Windows：`CSC_LINK`、`CSC_KEY_PASSWORD` 用于 Authenticode 签名。

将安装包上传到 GitHub Release，并在 `ALICE_AGENT_UPDATE_REPO` 中配置仓库即可在应用内检查更新。
