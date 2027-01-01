"""Command line interface for Alice_Agent."""

from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import os
import secrets
import sys
from pathlib import Path

from alice_agent import __version__


def _json_mode(args: argparse.Namespace) -> bool:
    return bool(getattr(args, "json", False) or getattr(args, "json_global", False))


def _print_result(args: argparse.Namespace, payload: dict, text: str) -> None:
    if _json_mode(args):
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    else:
        print(text)


def _cmd_init(args: argparse.Namespace) -> int:
    from alice_agent.core.config.manager import ConfigManager
    from alice_agent.dashboard.auth import hash_password

    manager = ConfigManager(root=args.root, data_dir=args.data_dir)
    manager.ensure_initialized()
    password = args.admin_password
    generated = ""
    if not password and not manager.server_password_hash():
        if sys.stdin.isatty():
            password = getpass.getpass("设置管理员密码（直接回车跳过，稍后在 Web 首次引导设置）: ")
        if not password:
            generated = secrets.token_urlsafe(10)
            password = generated
        if password:
            manager.set_password_hash(hash_password(password))
    elif password:
        manager.set_password_hash(hash_password(password))
    payload = {
        "config_path": str(manager.config_path),
        "data_dir": str(manager.data_dir),
        "generated_password": generated,
    }
    text = f"配置已初始化: {manager.config_path}\n数据目录: {manager.data_dir}"
    if generated:
        text += f"\n未设置管理员密码，已生成临时密码：{generated}"
    _print_result(args, payload, text)
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    import uvicorn

    from alice_agent.app import AliceApp
    from alice_agent.dashboard.server import create_app

    root = Path(args.root).expanduser().resolve() if args.root else None
    app_container = AliceApp(root=root, data_dir=args.data_dir)
    if args.host:
        app_container.config_manager.config.setdefault("server", {})["host"] = args.host
    if args.port:
        app_container.config_manager.config.setdefault("server", {})["port"] = int(args.port)
    server_cfg = app_container.config_manager.get("server", {}) or {}
    host = str(server_cfg.get("host") or "0.0.0.0")
    port = int(server_cfg.get("port") or 6185)
    asgi_app = create_app(app_container)

    class AliceServer(uvicorn.Server):
        """Uvicorn server that closes SSE streams before waiting for connections."""

        async def shutdown(self, sockets=None):  # type: ignore[override]
            app_container.hub.close_streams()
            await super().shutdown(sockets=sockets)

    async def serve() -> None:
        await app_container.initialize()
        config = uvicorn.Config(
            asgi_app,
            host=host,
            port=port,
            log_config=None,
            timeout_graceful_shutdown=3,
        )
        server = AliceServer(config)
        try:
            await server.serve()
        finally:
            await app_container.stop()

    if _json_mode(args):
        print(
            json.dumps(
                {
                    "status": "starting",
                    "version": __version__,
                    "host": host,
                    "port": port,
                    "data_dir": str(app_container.config_manager.data_dir),
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
    else:
        print(f"Alice_Agent v{__version__} WebUI: http://localhost:{port}")
        print(f"数据目录: {app_container.config_manager.data_dir}")
    try:
        asyncio.run(serve())
    except KeyboardInterrupt:
        pass
    return 0


def _cmd_desktop(args: argparse.Namespace) -> int:
    from alice_agent.desktop import run_desktop

    return run_desktop(
        root=args.root,
        data_dir=args.data_dir,
        port=args.port,
        open_browser=not args.no_browser,
        show_window=not args.no_window,
    )


def _cmd_check(args: argparse.Namespace) -> int:
    from alice_agent.core.config.manager import ConfigManager
    from alice_agent.core.config.schema import SECTIONS

    manager = ConfigManager(root=args.root, data_dir=args.data_dir)
    manager.load()
    errors = []
    for section in SECTIONS:
        data = manager.config.get(section, {})
        errors.extend(
            {"section": section, **err} for err in manager.validate_section(section, data)
        )
    payload = {
        "ok": not errors,
        "errors": errors,
        "config_path": str(manager.config_path),
        "data_dir": str(manager.data_dir),
    }
    if _json_mode(args):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    elif errors:
        for err in errors:
            print(f"[{err['section']}] {err['field']}: {err['message']}")
    else:
        print("配置检查通过")
    return 1 if errors else 0


def _cmd_password(args: argparse.Namespace) -> int:
    from alice_agent.core.config.manager import ConfigManager
    from alice_agent.dashboard.auth import hash_password

    manager = ConfigManager(root=args.root, data_dir=args.data_dir)
    manager.ensure_initialized()
    password = args.password or secrets.token_urlsafe(10)
    manager.set_password_hash(hash_password(password))
    username = str(manager.get("server.admin_username", "admin") or "admin")
    payload = {"username": username, "password": password}
    _print_result(args, payload, f"管理员用户名: {username}\n新密码: {password}")
    return 0


def _cmd_trust(args: argparse.Namespace) -> int:
    from alice_agent.core.config.manager import ConfigManager
    from alice_agent.core.utils.trust import (
        add_trusted_project,
        remove_trusted_project,
        workspace_trust_status,
    )

    manager = ConfigManager(root=args.root, data_dir=args.data_dir)
    manager.ensure_initialized()
    target = Path(args.path).expanduser() if args.path else Path(manager.root)
    if args.remove:
        entries = remove_trusted_project(manager, target)
    elif args.list:
        entries = list(manager.get("security.trusted_projects", []) or [])
    else:
        entries = add_trusted_project(manager, target)
    status = workspace_trust_status(manager, manager.root)
    payload = {
        "workspace": status["workspace"],
        "required": status["required"],
        "trusted": status["trusted"],
        "trusted_projects": entries,
    }
    lines = [
        f"工作区: {status['workspace']}",
        f"要求信任: {'是' if status['required'] else '否'} · 当前状态: {'已信任' if status['trusted'] else '未信任'}",
        "受信任项目:",
    ]
    lines.extend(f"- {entry}" for entry in entries) if entries else lines.append("（无）")
    _print_result(args, payload, "\n".join(lines))
    return 0


def _cmd_rpc(args: argparse.Namespace) -> int:
    from alice_agent.sdk import AliceClient, AliceSDKError

    try:
        params = json.loads(args.params or "{}")
    except json.JSONDecodeError as exc:
        print(json.dumps({"error": f"Invalid --params JSON: {exc}"}, ensure_ascii=False))
        return 2
    if not isinstance(params, dict):
        print(json.dumps({"error": "--params must be a JSON object"}, ensure_ascii=False))
        return 2
    password = args.password or os.environ.get("ALICE_AGENT_ADMIN_PASSWORD")
    if not password:
        print(
            json.dumps(
                {"error": "Password required (--password or ALICE_AGENT_ADMIN_PASSWORD)"},
                ensure_ascii=False,
            )
        )
        return 2
    try:
        with AliceClient(
            args.url,
            username=args.username,
            password=password,
            timeout=float(args.timeout),
        ) as client:
            result = client.rpc(args.method, params)
        if args.compact:
            print(json.dumps(result, ensure_ascii=False, default=str))
        else:
            print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        return 0
    except AliceSDKError as exc:
        print(
            json.dumps(
                {
                    "error": {
                        "code": exc.code,
                        "message": str(exc),
                        "status": exc.status,
                        "details": exc.details,
                    }
                },
                ensure_ascii=False,
                indent=2,
                default=str,
            )
        )
        return 1


def _add_common(parser: argparse.ArgumentParser, *, data_dir: bool = True) -> None:
    parser.add_argument(
        "--root", default=None, help="项目/工作区根目录（默认当前目录或 ALICE_AGENT_ROOT）"
    )
    if data_dir:
        parser.add_argument(
            "--data-dir", default=None, help="数据目录（默认 <root>/data 或 ALICE_AGENT_DATA_DIR）"
        )
    parser.add_argument("--json", action="store_true", default=False, help="输出机器可读 JSON")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="alice-agent", description="Alice_Agent CLI")
    parser.add_argument("--version", action="version", version=f"alice-agent {__version__}")
    parser.add_argument("--json", action="store_true", dest="json_global", default=False)
    sub = parser.add_subparsers(dest="command")

    init_p = sub.add_parser("init", help="初始化配置与数据目录")
    _add_common(init_p)
    init_p.add_argument("--admin-password", default=None)
    init_p.set_defaults(func=_cmd_init)

    run_p = sub.add_parser("run", help="启动服务与 Web 管理台")
    _add_common(run_p)
    run_p.add_argument("--host", default=None)
    run_p.add_argument("--port", default=None)
    run_p.set_defaults(func=_cmd_run)

    desktop_p = sub.add_parser("desktop", help="启动桌面模式（本地服务 + 控制窗口 + 浏览器）")
    _add_common(desktop_p)
    desktop_p.add_argument("--port", type=int, default=None)
    desktop_p.add_argument("--no-browser", action="store_true", default=False)
    desktop_p.add_argument("--no-window", action="store_true", default=False)
    desktop_p.set_defaults(func=_cmd_desktop)

    check_p = sub.add_parser("check", help="校验配置文件")
    _add_common(check_p)
    check_p.set_defaults(func=_cmd_check)

    pw_p = sub.add_parser("password", help="设置/重置管理员密码")
    _add_common(pw_p)
    pw_p.add_argument("--password", default=None)
    pw_p.set_defaults(func=_cmd_password)

    trust_p = sub.add_parser("trust", help="查看/管理受信任项目工作区")
    _add_common(trust_p)
    trust_p.add_argument("path", nargs="?", default=None, help="项目路径（默认当前工作区）")
    trust_p.add_argument("--remove", action="store_true", help="移除信任")
    trust_p.add_argument("--list", action="store_true", help="只查看不修改")
    trust_p.set_defaults(func=_cmd_trust)

    rpc_p = sub.add_parser("rpc", help="调用运行中服务的 JSON-RPC 方法")
    rpc_p.add_argument("method", help="RPC 方法名，例如 health / bots.list")
    rpc_p.add_argument("--params", default="{}", help="JSON 对象参数")
    rpc_p.add_argument("--url", default="http://127.0.0.1:6185", help="管理台地址")
    rpc_p.add_argument("--username", default=None)
    rpc_p.add_argument("--password", default=None)
    rpc_p.add_argument("--timeout", default=30)
    rpc_p.add_argument("--compact", action="store_true", help="紧凑单行 JSON")
    rpc_p.add_argument("--json", action="store_true", default=False)
    rpc_p.set_defaults(func=_cmd_rpc)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        parser.print_help()
        return 0
    return int(args.func(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
