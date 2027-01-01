"""Desktop launcher: one-click local server + native control window + browser UI."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any

from alice_agent import __version__


def _is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _bundle_root() -> Path:
    if _is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    return Path(__file__).resolve().parents[2]


def _default_static_dir() -> Path:
    env_dir = os.environ.get("ALICE_AGENT_STATIC_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    bundle = _bundle_root()
    candidates = [
        bundle / "dashboard" / "dist",
        bundle / "dashboard_dist",
        Path(sys.executable).resolve().parent / "dashboard" / "dist",
    ]
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[0]


def _desktop_home() -> Path:
    override = os.environ.get("ALICE_AGENT_DESKTOP_HOME", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    if sys.platform.startswith("win"):
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        if base:
            return Path(base) / "AliceAgent"
        return Path.home() / "AppData" / "Local" / "AliceAgent"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "AliceAgent"
    base = os.environ.get("XDG_DATA_HOME")
    if base:
        return Path(base) / "alice-agent"
    return Path.home() / ".local" / "share" / "alice-agent"


def _resolve_paths(root: str | None, data_dir: str | None) -> tuple[Path | None, Path | None]:
    env_root = os.environ.get("ALICE_AGENT_ROOT", "").strip()
    env_data = os.environ.get("ALICE_AGENT_DATA_DIR", "").strip()
    if root:
        resolved_root = Path(root).expanduser().resolve()
    elif env_root:
        resolved_root = Path(env_root).expanduser().resolve()
    elif _is_frozen():
        resolved_root = _desktop_home() / "workspace"
    else:
        resolved_root = None
    if data_dir:
        resolved_data = Path(data_dir).expanduser().resolve()
    elif env_data:
        resolved_data = Path(env_data).expanduser().resolve()
    elif _is_frozen():
        resolved_data = _desktop_home() / "data"
    else:
        resolved_data = None
    return resolved_root, resolved_data


def _redirect_console_to_file(data_dir: Path) -> None:
    if not _is_frozen():
        return
    if sys.stdout is not None and sys.stderr is not None:
        return
    log_dir = data_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    stream = (log_dir / "desktop.log").open("a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream


def _health_ok(port: int) -> bool:
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/api/v1/health", timeout=1.2
        ) as response:
            return response.status == 200
    except Exception:
        return False


def _port_available(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def _choose_port(preferred: int) -> tuple[int, bool]:
    for offset in range(20):
        port = preferred + offset
        if port > 65535:
            break
        if _health_ok(port):
            return port, True
        if _port_available(port):
            return port, False
    raise RuntimeError(f"无法找到可用端口（从 {preferred} 开始尝试）")


def _open_browser_when_ready(port: int) -> None:
    for _ in range(120):
        if _health_ok(port):
            try:
                webbrowser.open(f"http://127.0.0.1:{port}")
            except Exception:
                pass
            return
        time.sleep(0.25)


def _run_control_window(url: str, port: int, state: dict[str, Any], data_dir: Path) -> None:
    try:
        import tkinter as tk
        from tkinter import ttk
    except Exception:
        _wait_headless(state)
        return

    try:
        root = tk.Tk()
    except Exception:
        _wait_headless(state)
        return

    root.title(f"Alice Agent v{__version__}")
    root.geometry("480x260")
    root.minsize(440, 230)
    root.resizable(False, False)

    main = ttk.Frame(root, padding=20)
    main.pack(fill="both", expand=True)
    ttk.Label(main, text="Alice Agent", font=("", 18, "bold")).pack(anchor="w")
    ttk.Label(main, text="本地服务与 Web 管理台").pack(anchor="w", pady=(2, 14))

    status_var = tk.StringVar(value="正在启动本地服务…")
    url_var = tk.StringVar(value=url)
    data_var = tk.StringVar(value=f"数据目录：{data_dir}")
    ttk.Label(main, textvariable=status_var).pack(anchor="w")
    ttk.Label(main, textvariable=url_var).pack(anchor="w", pady=(6, 2))
    ttk.Label(main, textvariable=data_var, wraplength=430).pack(anchor="w", pady=(0, 14))

    buttons = ttk.Frame(main)
    buttons.pack(fill="x", side="bottom")
    open_btn = ttk.Button(
        buttons, text="打开管理台", state="disabled", command=lambda: webbrowser.open(url)
    )
    open_btn.pack(side="left")

    def shutdown() -> None:
        server = state.get("server")
        if server is not None:
            try:
                server.should_exit = True
            except Exception:
                pass
        root.after(150, root.destroy)

    ttk.Button(buttons, text="退出", command=shutdown).pack(side="right")
    root.protocol("WM_DELETE_WINDOW", shutdown)

    opened = {"done": False}

    def poll() -> None:
        if state.get("error"):
            status_var.set(f"启动失败：{state['error']}")
            open_btn.configure(state="disabled")
        elif _health_ok(port):
            status_var.set("服务已就绪，可关闭此窗口或点击退出停止服务")
            open_btn.configure(state="normal")
            if not opened["done"]:
                opened["done"] = True
        elif not state.get("thread_alive", True):
            status_var.set("服务已停止")
        root.after(300, poll)

    root.after(100, poll)
    root.mainloop()


def _wait_headless(state: dict[str, Any]) -> None:
    try:
        while state.get("thread_alive", True):
            time.sleep(0.5)
    except KeyboardInterrupt:
        server = state.get("server")
        if server is not None:
            server.should_exit = True


def run_desktop(
    *,
    root: str | None = None,
    data_dir: str | None = None,
    port: int | None = None,
    open_browser: bool = True,
    show_window: bool = True,
) -> int:
    import uvicorn

    from alice_agent.app import AliceApp
    from alice_agent.dashboard.server import create_app

    resolved_root, resolved_data = _resolve_paths(root, data_dir)
    target_data = resolved_data or (
        (resolved_root / "data") if resolved_root else Path.cwd() / "data"
    )
    _redirect_console_to_file(target_data)
    if resolved_root is not None:
        resolved_root.mkdir(parents=True, exist_ok=True)
    else:
        resolved_root = Path.cwd()
    if resolved_data is not None:
        resolved_data.mkdir(parents=True, exist_ok=True)

    app_container = AliceApp(root=resolved_root, data_dir=resolved_data)
    server_cfg = app_container.config_manager.get("server", {}) or {}
    preferred_port = int(port or server_cfg.get("port") or 6185)
    chosen_port, already_running = _choose_port(preferred_port)
    url = f"http://127.0.0.1:{chosen_port}"
    if already_running:
        logging.getLogger(__name__).info("Alice Agent already running at %s", url)
        if open_browser:
            try:
                webbrowser.open(url)
            except Exception:
                pass
        return 0

    app_container.config_manager.config.setdefault("server", {})
    app_container.config_manager.config["server"]["host"] = "127.0.0.1"
    app_container.config_manager.config["server"]["port"] = chosen_port
    static_dir = _default_static_dir()
    asgi_app = create_app(app_container, static_dir=static_dir)

    class AliceServer(uvicorn.Server):
        async def shutdown(self, sockets=None):  # type: ignore[override]
            app_container.hub.close_streams()
            await super().shutdown(sockets=sockets)

    async def serve() -> None:
        await app_container.initialize()
        config = uvicorn.Config(
            asgi_app,
            host="127.0.0.1",
            port=chosen_port,
            log_config=None,
            timeout_graceful_shutdown=3,
        )
        server = AliceServer(config)
        state["server"] = server
        try:
            await server.serve()
        finally:
            await app_container.stop()

    state: dict[str, Any] = {"server": None, "error": "", "thread_alive": True}

    def server_thread() -> None:
        try:
            asyncio.run(serve())
        except Exception as exc:  # noqa: BLE001
            state["error"] = str(exc)
            logging.getLogger(__name__).exception("Desktop server failed")
        finally:
            state["thread_alive"] = False

    thread = threading.Thread(target=server_thread, name="alice-desktop-server", daemon=True)
    state["thread"] = thread
    thread.start()
    if open_browser:
        threading.Thread(
            target=_open_browser_when_ready,
            args=(chosen_port,),
            name="alice-open-browser",
            daemon=True,
        ).start()
    if show_window:
        _run_control_window(url, chosen_port, state, app_container.config_manager.data_dir)
    else:
        _wait_headless(state)
    server = state.get("server")
    if server is not None:
        try:
            server.should_exit = True
        except Exception:
            pass
    thread.join(timeout=6)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="alice-agent-desktop", description="Alice Agent 桌面模式")
    parser.add_argument("--root", default=None, help="工作区根目录")
    parser.add_argument("--data-dir", default=None, help="数据目录")
    parser.add_argument("--port", type=int, default=None, help="本地端口（默认 6185）")
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    parser.add_argument(
        "--no-window", action="store_true", help="不显示桌面控制窗口（调试/无桌面环境）"
    )
    args = parser.parse_args(argv)
    return run_desktop(
        root=args.root,
        data_dir=args.data_dir,
        port=args.port,
        open_browser=not args.no_browser,
        show_window=not args.no_window,
    )


if __name__ == "__main__":
    raise SystemExit(main())
