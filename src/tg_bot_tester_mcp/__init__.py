"""Unofficial Telegram Bot Tester: an MCP server for testing Telegram bots as a real user."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("tg-bot-tester-mcp")
except PackageNotFoundError:  # running from a source tree that isn't installed
    __version__ = "0.0.0"
