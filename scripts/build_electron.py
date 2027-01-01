"""Build Electron desktop app with a bundled Alice Agent backend binary.

Usage:
    uv run --with pyinstaller python scripts/build_electron.py
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path


def run(cmd: list[str], *, cwd: Path) -> None:
    print(f"$ {' '.join(cmd)}  (cwd={cwd})")
    subprocess.run(cmd, cwd=cwd, check=True)


def run_npm(args: list[str], *, cwd: Path) -> None:
    """Run npm with a Windows-safe command wrapper (npm is a .cmd there)."""
    npm = shutil.which("npm") or "npm"
    if os.name == "nt" and npm.lower().endswith((".cmd", ".bat")):
        comspec = os.environ.get("COMSPEC", "cmd.exe")
        run([comspec, "/d", "/s", "/c", npm, *args], cwd=cwd)
        return
    run([npm, *args], cwd=cwd)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Alice Agent Electron desktop app")
    parser.add_argument("--skip-frontend", action="store_true")
    parser.add_argument("--skip-backend", action="store_true")
    parser.add_argument("--skip-install", action="store_true")
    args = parser.parse_args()

    root = Path(__file__).resolve().parents[1]
    desktop = root / "desktop"
    dist_ui = root / "dashboard" / "dist"
    if not args.skip_frontend:
        run_npm(["run", "build"], cwd=root / "dashboard")
    if not dist_ui.is_dir():
        raise SystemExit(
            "dashboard/dist not found; build the frontend first or remove --skip-frontend"
        )

    backend_dir = desktop / "backend"
    if not args.skip_backend:
        try:
            import PyInstaller.__main__ as pyinstaller
        except ImportError:
            raise SystemExit(
                "PyInstaller is not installed. Run: uv run --with pyinstaller python scripts/build_electron.py"
            ) from None
        backend_dist = root / "build" / "electron-backend-dist"
        backend_work = root / "build" / "electron-backend-work"
        if backend_dist.exists():
            shutil.rmtree(backend_dist)
        pyinstaller.run(
            [
                str(root / "packaging" / "alice_backend.spec"),
                "--noconfirm",
                "--clean",
                "--distpath",
                str(backend_dist),
                "--workpath",
                str(backend_work),
            ]
        )
        exe_name = (
            "AliceAgentBackend.exe" if sys.platform.startswith("win") else "AliceAgentBackend"
        )
        built = backend_dist / exe_name
        if not built.is_file():
            raise SystemExit(f"Backend binary was not generated: {built}")
        backend_dir.mkdir(parents=True, exist_ok=True)
        for item in backend_dir.iterdir():
            if item.is_dir():
                shutil.rmtree(item)
            else:
                item.unlink()
        shutil.copy2(built, backend_dir / exe_name)
        if not sys.platform.startswith("win"):
            os.chmod(backend_dir / exe_name, 0o755)

    if not (desktop / "node_modules").is_dir() and not args.skip_install:
        run_npm(["install"], cwd=desktop)
    if args.skip_install and not (desktop / "node_modules").is_dir():
        raise SystemExit("desktop/node_modules not found; run npm install or remove --skip-install")
    run_npm(["run", "dist"], cwd=desktop)
    print(f"Electron desktop app generated: {desktop / 'release'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
