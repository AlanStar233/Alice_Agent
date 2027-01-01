# 示例

## 插件示例

`plugins/demo_greeter/` 是一个最小本地插件示例，展示了当前插件协议的常用能力：

- `plugin.json`：插件元数据、默认配置与配置 Schema（包含 `secret` 字段示例）
- `plugin.py`：入口 `setup(api)`，注册：
  - 工具：`demo_greet`
  - 指令：`/demo_ping`
  - Prompt 模板：`/demo_tpl`
  - 工具后置 hook：在 `read_file` 结果后追加配置中的签名

### 目录结构

```text
demo_greeter/
├── plugin.json   # id / name / version / entry / defaults / config_schema
└── plugin.py     # def setup(api): 注册工具、指令、模板与 hooks
```

### 使用方式

1. 将 `plugins/demo_greeter/` 复制到数据目录下的 `data/plugins/demo_greeter/`。
2. 在 Web「插件」页面点击重新加载，或重启后端。
3. 在「工具」页面应能看到 `demo_greet`；在 IM 或 WebChat 中可发送 `/demo_ping` 测试指令。
4. 在「插件」页面可修改配置（如 `greeting`、`signature`、`banner`），保存后生效。

`api` 对象提供的主要注册方法：

- `register_tool(tool)`
- `register_command(spec)`
- `register_prompt_template(name, content, description=..., argument_hint=...)`
- `register_before_tool_hook(hook)` / `register_after_tool_hook(hook)`
- `register_provider_hook(before_request=..., after_response=...)`

插件配置中的 `secret` 字段在 Web 中只显示掩码，不会回显明文。插件协议为 Alice Agent 自建，不兼容 AstrBot 插件 API。
