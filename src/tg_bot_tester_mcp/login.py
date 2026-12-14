"""One-time interactive login: `tg-bot-tester-mcp login`. Saves the Telethon session file."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

from .client import make_client
from .config import Config, load_config


def secure_session_file(path: Path) -> None:
    os.chmod(path, 0o600)


async def _login(cfg: Config) -> None:
    cfg.session_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    where = "Telegram's TEST servers" if cfg.test_dc else "Telegram"
    print(f"Logging in to {where}. The session will be saved to {cfg.session_path}", file=sys.stderr)
    print("Use a spare account: the session file gives full access to it.", file=sys.stderr)
    client = make_client(cfg)
    try:
        await client.start(phone=lambda: input("Phone number in international format (e.g. +15551234567): "))
        me = await client.get_me()
        print(f"Logged in as {me.first_name} (id {me.id}). Session saved to {cfg.session_path}")
    finally:
        await client.disconnect()
        if cfg.session_path.exists():
            secure_session_file(cfg.session_path)


def run_login() -> None:
    cfg = load_config(require_bots=False)
    asyncio.run(_login(cfg))
