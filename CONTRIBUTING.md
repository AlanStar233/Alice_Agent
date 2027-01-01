# 参与贡献

感谢你愿意为 Alice Agent 提交改进。参与前请先阅读 [README.md](./README.md)、[ARCHITECTURE.md](./ARCHITECTURE.md)、[CODE_OF_CONDUCT.md](./CODE_OF_CONDUCT.md) 与 [SECURITY.md](./SECURITY.md)。

## 开发环境

- Python 3.12+，使用 [uv](https://docs.astral.sh/uv/) 管理依赖
- Node.js 20+，管理台在 `dashboard/`，使用 npm（以仓库内 `package-lock.json` 为准）
- 可选：Electron 桌面端依赖在 `desktop/` 中管理

```bash
uv sync
cd dashboard && npm ci
```

## 本地运行

```bash
# 后端 + Web 管理台（http://localhost:6185）
uv run alice-agent run

# 前端开发服务器（Vite 代理 /api 与 /webhooks 到 6185）
cd dashboard && npm run dev

# 本地桌面启动器
uv run alice-agent desktop

# Electron 桌面壳开发模式
cd desktop && npm install && npm start
```

## 提交前检查

与 CI 保持一致的本地检查：

```bash
uv run ruff format --check src tests
uv run ruff check src tests
uv run pytest -q
cd dashboard && npm run build
```

如果改动涉及：

- **后端 API / 配置 Schema**：请同步更新前端类型、相关测试与文档，并确认 `GET /api/v1/meta/config-schema` 输出正确。
- **数据库**：通过 `SessionStore` 增量迁移实现，并覆盖迁移与数据兼容测试；不要破坏已有 `data/alice.db`。
- **管理台页面 / 导航 / 标签**：请同步更新相关文档（`README.md`、`docs/` 等）。
- **桌面端**：确认 `uv run --with pyinstaller python scripts/build_electron.py` 可正常构建。
- **插件接口**：同步更新 `examples/plugins/` 示例与插件文档。

## 测试策略

- 优先复用已有测试，只为可命名的回归风险新增测试。
- Bug 修复默认补充一个能复现问题的回归测试；功能改动补充关键行为测试。
- 高风险的权限、并发、存储迁移、协议解析、模型/时间计算等模块应按失败模式补充测试。
- 不为纯样式、文案或重命名添加无意义测试；不要削弱已有测试来让改动通过。
- 不要提交真实 API Key、企业微信凭据、真实用户数据或完整应用启动截图；测试需要外部服务时使用 Mock 或标记慢测试。

## 代码规范

- Python：Ruff 格式化与检查，行宽 100，目标版本 Python 3.12。
- 前端：Vue 3 + TypeScript + Vuetify + Pinia，保持现有组件与样式约定。
- 注释、日志、提交信息使用英文；面向用户的界面文案使用中文。
- 提交信息使用 Conventional Commits：`feat:`、`fix:`、`docs:`、`refactor:`、`chore:` 等。
- 不添加无必要的配置开关或兼容层；公共函数使用 Google 风格 docstring。
- 不兼容 AstrBot 插件 API；插件协议见 `src/alice_agent/core/plugins/` 与 `examples/plugins/`。

## 提交 Pull Request

1. 从 `main` 创建短生命周期分支。
2. 保持改动聚焦，避免混入无关重构或格式化。
3. 按仓库 PR 模板填写变更内容、类型、验证结果、风险与兼容性说明。
4. 确认 CI 通过；涉及 UI 的改动请附上必要的说明或截图。

## 目录说明

- `src/alice_agent/`：后端核心、Adapter、Agent Runtime、FastAPI 管理台、SDK
- `dashboard/`：Vue 3 管理台
- `desktop/`：Electron 桌面壳
- `packaging/`、`scripts/`：桌面打包与构建脚本
- `docs/`：初始化向导与桌面端说明
- `examples/`：示例插件
- `tests/`：单元与集成测试

## License

提交贡献即表示你同意以项目当前 [LICENSE](LICENSE)（MITNC-1.1）分发你的贡献，并保留现有版权与许可声明。
