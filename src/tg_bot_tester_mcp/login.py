"""One-time interactive login: `tg-bot-tester-mcp login`. Saves the Telethon session file."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

from .client import SessionLock, make_client
from .config import Config, load_config
from .errors import ToolFailure


def secure_session_file(path: Path) -> None:
    os.chmod(path, 0o600)


async def _login(cfg: Config) -> None:
    cfg.session_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock = SessionLock(cfg.session_path)
    lock.acquire()  # refuse while an MCP server is using this session
    old_umask = os.umask(0o077)  # the session file is owner-only from the moment SQLite creates it
    try:
        where = "Telegram's TEST servers" if cfg.test_dc else "Telegram"
        print(f"Logging in to {where}. The session will be saved to {cfg.session_path}", file=sys.stderr)
        print("Use a spare account: the session file gives full access to it.", file=sys.stderr)
        client = make_client(cfg)
        try:
            await client.start(phone=lambda: input("Phone number in international format (e.g. +15551234567): "))
            me = await client.get_me()
            if me.bot:
                await client.log_out()
                raise ToolFailure(
                    "invalid_argument",
                    "That logged in a bot (a bot token was entered). Log in with the phone number of a "
                    "user account: bots can't message bots.",
                )
            print(f"Logged in as {me.first_name} (id {me.id}). Session saved to {cfg.session_path}")
        finally:
            await client.disconnect()
            if cfg.session_path.exists():
                secure_session_file(cfg.session_path)
    finally:
        os.umask(old_umask)
        lock.release()


def run_login() -> None:
    cfg = load_config(require_bots=False)
    asyncio.run(_login(cfg))
