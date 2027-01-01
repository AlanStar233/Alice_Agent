"""Entry point used by PyInstaller builds."""

from alice_agent.desktop import main

if __name__ == "__main__":
    raise SystemExit(main())
