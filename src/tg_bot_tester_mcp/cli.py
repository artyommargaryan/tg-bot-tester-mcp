"""`tg-bot-tester-mcp` runs the MCP server over stdio; `tg-bot-tester-mcp login` logs in once."""

from __future__ import annotations

import argparse
import sys

from . import __version__
from .errors import ToolFailure


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="tg-bot-tester-mcp",
        description="Unofficial Telegram Bot Tester: an MCP server that tests Telegram bots as a real user. "
        "With no command, runs the MCP server over stdio.",
    )
    parser.add_argument("--version", action="version", version=f"tg-bot-tester-mcp {__version__}")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("login", help="log in to Telegram once and save the session file")
    args = parser.parse_args(argv)
    try:
        if args.command == "login":
            from . import login

            login.run_login()
        else:
            from . import server

            server.main()
    except ToolFailure as exc:
        print(f"error: {exc.message}", file=sys.stderr)
        sys.exit(2)
    except KeyboardInterrupt:
        sys.exit(130)
