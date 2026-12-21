"""The MCP server: eight tools over stdio. Stdout is the transport, so everything else logs to stderr."""

from __future__ import annotations

import logging
import sys
from collections.abc import Awaitable, Callable
from typing import Any

from mcp.server.mcpserver import MCPServer

from . import __version__, tools
from .client import TelegramSession
from .config import load_config

SERVER_NAME = "tg-bot-tester-mcp"
SERVER_TITLE = "Unofficial Telegram Bot Tester"

INSTRUCTIONS = """\
Test Telegram bots end to end as a real Telegram user (an unofficial client of the Telegram API).
Only bots listed in TG_ALLOWED_BOTS can be reached. A typical loop: reset_chat to start clean, then
send_message / click_button / send_file to walk a flow (each waits for the bot's reply by default),
and assert_reply to check each step. Every result is JSON; failures are {"error": {"code", "message"}}.
Button row/col are 0-based. A timeout is a normal result (timed_out: true), not an error.
Message text keeps formatting as Markdown (**bold**, __italic__); assert_reply's contains and regex
check the text without those markers. Rich messages (the Bot API's sendRichMessage) come back with
"rich": true (other messages have no rich key) and their blocks flattened to plain text: one line per block, table cells joined by
" | ", list items as "- item"."""

mcp = MCPServer(SERVER_NAME, title=SERVER_TITLE, version=__version__, instructions=INSTRUCTIONS)

_session: TelegramSession | None = None


def _get_session() -> TelegramSession:
    global _session
    if _session is None:
        _session = TelegramSession(load_config())  # a config_error is raised, not cached
    return _session


async def _run(call: Callable[[TelegramSession], Awaitable[dict[str, Any]]]) -> dict[str, Any]:
    async def on_logged_out() -> None:
        if _session is not None:
            await _session.reset()

    return await tools.guarded(lambda: call(_get_session()), on_logged_out=on_logged_out)


@mcp.tool()
async def send_message(
    bot: str, text: str, wait: bool = True, timeout: float | None = None, expect_count: int = 1
) -> dict[str, Any]:
    """Send text (commands like /start are plain text) to an allowed bot as the test user.

    With wait=true (default), returns the bot's replies after the sent message: it returns once
    expect_count replies (default 1, max 20) have arrived and 1.5 s pass with nothing new, or at
    timeout (default TG_DEFAULT_TIMEOUT, max 60 s). Returns sent_id, replies[], timed_out.
    If the bot later edits a placeholder such as "Loading…", use assert_reply with after_id=sent_id:
    it keeps checking until the condition holds.
    """
    return await _run(lambda tg: tools.send_message(tg, bot, text, wait, timeout, expect_count))


@mcp.tool()
async def click_button(
    bot: str,
    label: str | None = None,
    row: int | None = None,
    col: int | None = None,
    message_id: int | None = None,
    wait: bool = True,
    timeout: float | None = None,
) -> dict[str, Any]:
    """Press a button by label, or by row and col (0-based), on message_id (default: the bot's
    latest message with buttons).

    Callback buttons are pressed and report the bot's toast/alert in callback_answer, plus new
    replies[] and edited[] messages (a toast alone also counts as the bot's response). Reply-keyboard
    buttons send their label as text and report replies[] and edited[] too. URL and
    web-app buttons return the url, switch-inline buttons the query, without pressing (clicked:
    false). Contact and location buttons are refused.
    """
    return await _run(lambda tg: tools.click_button(tg, bot, label, row, col, message_id, wait, timeout))


@mcp.tool()
async def send_file(
    bot: str,
    path: str,
    caption: str | None = None,
    as_photo: bool = False,
    wait: bool = True,
    timeout: float | None = None,
) -> dict[str, Any]:
    """Upload a local file to the bot (as a document, or as a photo with as_photo=true).

    path must be inside the working directory (unless that is the home folder or /) or a folder in
    TG_UPLOAD_DIRS; .env-style and session files are never uploaded. Returns sent_id, replies[],
    timed_out like send_message.
    """
    return await _run(lambda tg: tools.send_file(tg, bot, path, caption, as_photo, wait, timeout))


@mcp.tool()
async def get_messages(bot: str, limit: int = 10, after_id: int | None = None) -> dict[str, Any]:
    """Read the chat with the bot, oldest first, both sides of the chat.

    Without after_id: the newest `limit` messages (1-100, default 10). With after_id: the first
    `limit` messages after it.
    """
    return await _run(lambda tg: tools.get_messages(tg, bot, limit, after_id))


@mcp.tool()
async def wait_for_reply(
    bot: str, after_id: int, timeout: float | None = None, expect_count: int = 1
) -> dict[str, Any]:
    """Return bot messages newer than after_id, including ones that already arrived, waiting for
    more until expect_count are in (then 1.5 s of quiet) or timeout. For slow or multi-part bots."""
    return await _run(lambda tg: tools.wait_for_reply(tg, bot, after_id, timeout, expect_count))


@mcp.tool()
async def assert_reply(
    bot: str,
    contains: str | None = None,
    regex: str | None = None,
    has_buttons: bool | None = None,
    after_id: int | None = None,
    timeout: float | None = None,
) -> dict[str, Any]:
    """Check the newest bot reply against the conditions.

    With after_id: re-checks the newest reply after it on every new message or edit, and passes as
    soon as the conditions hold, or fails at timeout (so a placeholder edited into the answer later
    still passes). Without after_id: checks the newest bot message in the chat once. contains is a
    case-sensitive substring and regex a Python regex, both on the plain text. Service messages
    (pins and the like) are skipped. Never fails as an error: returns passed, reason, matched_message.
    """
    return await _run(lambda tg: tools.assert_reply(tg, bot, contains, regex, has_buttons, after_id, timeout))


@mcp.tool()
async def get_bot_info(bot: str) -> dict[str, Any]:
    """The bot's profile: id, username, name, about, description, registered commands, and
    menu_button (the button next to the text field: {type: web_app, text, url}, {type: commands}
    or null)."""
    return await _run(lambda tg: tools.get_bot_info(tg, bot))


@mcp.tool()
async def reset_chat(bot: str, send_start: bool = True) -> dict[str, Any]:
    """Delete the entire chat history with the bot on the test account's side, then (by default)
    send /start and return its replies. Returns deleted_count, sent_id, replies[], timed_out.

    This deletes every message in that chat, not only the ones from testing; the bot's copy is
    kept. If the test account is someone's real account, its real history with the bot (such as
    admin alerts) is lost. Ask before using it on a real account."""
    return await _run(lambda tg: tools.reset_chat(tg, bot, send_start))


def main() -> None:
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("telethon").setLevel(logging.WARNING)
    mcp.run()
