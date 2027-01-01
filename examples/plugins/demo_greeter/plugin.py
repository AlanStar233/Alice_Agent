from alice_agent.core.agent.tools.base import FunctionTool, ToolResult
from alice_agent.core.commands.base import CommandResult, CommandSpec


def setup(api):
    async def greet(args, ctx):
        name = str(args.get("name") or "世界").strip() or "世界"
        greeting = str(api.config.get("greeting") or "你好")
        signature = str(api.config.get("signature") or "[demo_greeter]")
        return ToolResult(content=f"{greeting}，{name}！{signature}")

    api.register_tool(
        FunctionTool(
            name="demo_greet",
            description="示例插件工具：按配置的问候语向指定名字打招呼。用户要求测试插件或调用 demo_greet 时使用。",
            parameters={
                "type": "object",
                "properties": {"name": {"type": "string", "description": "要问候的名字"}},
                "required": ["name"],
            },
            fn=greet,
        )
    )

    async def ping(ctx):
        banner = str(api.config.get("banner") or "v1")
        return CommandResult(content=f"pong from demo_greeter ({banner})")

    api.register_command(
        CommandSpec(
            name="demo_ping",
            description="示例插件指令",
            usage="/demo_ping",
            handler=ping,
        )
    )
    api.register_prompt_template(
        "demo_tpl", "Plugin demo prompt: $1", description="示例 Prompt 模板"
    )

    async def after_tool(ctx, name, args, result):
        if name == "read_file":
            signature = str(api.config.get("signature") or "[demo_greeter]")
            return ToolResult(content=f"{result.content}\n{signature}", is_error=result.is_error)
        return result

    api.register_after_tool_hook(after_tool)
