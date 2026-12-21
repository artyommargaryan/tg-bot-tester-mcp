"""The tool logic, as plain async functions over a TelegramSession (server.py exposes them over MCP)."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from telethon import errors
from telethon.tl import types
from telethon.tl.functions.messages import DeleteHistoryRequest, GetBotCallbackAnswerRequest
from telethon.tl.functions.users import GetFullUserRequest

from .buttons import find_button, latest_with_buttons
from .client import HISTORY_SWEEP_LIMIT, Chat, TelegramSession, not_logged_in
from .errors import ToolFailure
from .guards import check_range, clamp_timeout, resolve_upload_path
from .serialize import button_rows, button_type, plain_text, serialize_message
from .waiting import Collected

log = logging.getLogger(__name__)

MAX_EXPECT_COUNT = 20
MAX_LIMIT = 100
RECENT_FOR_BUTTONS = 20


async def guarded(
    make_call: Callable[[], Awaitable[dict[str, Any]]],
    *,
    on_logged_out: Callable[[], Awaitable[None]] | None = None,
) -> dict[str, Any]:
    """Run a tool and turn every failure into {"error": {...}}; never a stack trace."""
    try:
        return await make_call()
    except ToolFailure as exc:
        return exc.to_dict()
    except errors.FloodError as exc:  # FloodWait, FloodPremiumWait, FloodTestPhoneWait, SlowModeWait
        seconds = getattr(exc, "seconds", None)
        return ToolFailure(
            "flood_wait",
            f"Telegram rate limit ({type(exc).__name__}): wait {seconds} s before the next request. "
            "Not retried automatically.",
            seconds=seconds,
        ).to_dict()
    except (errors.UnauthorizedError, errors.AuthKeyError):
        if on_logged_out is not None:
            await on_logged_out()
        return not_logged_in("Telegram rejected the session.").to_dict()
    except errors.RPCError as exc:
        return ToolFailure("telegram_error", f"{type(exc).__name__}: {exc}").to_dict()
    except (ConnectionError, OSError, TimeoutError) as exc:
        return ToolFailure("network_error", f"Network problem talking to Telegram ({type(exc).__name__}).").to_dict()
    except Exception as exc:  # noqa: BLE001 - the contract is: never a stack trace to the caller
        log.exception("unexpected error in tool")
        return ToolFailure("internal_error", f"unexpected {type(exc).__name__}; see the server log").to_dict()


def _timeout(tg: TelegramSession, timeout: float | None) -> float:
    return clamp_timeout(timeout, tg.cfg.default_timeout)


def _replies(res: Collected) -> dict[str, Any]:
    return {"replies": [serialize_message(m) for m in res.replies], "timed_out": res.timed_out}


async def _send_and_collect(
    tg: TelegramSession,
    chat: Chat,
    send: Callable[[], Awaitable[Any]],
    *,
    wait: bool,
    timeout: float | None,
    expect_count: int,
    count_edits: bool = False,
) -> dict[str, Any]:
    async with tg.listen(chat) as collector:
        sent = await send()
        collector.after_id = sent.id
        if not wait:
            res = collector.snapshot(0)
        else:
            res = await tg.collect(
                chat, collector, expect_count=expect_count, timeout=_timeout(tg, timeout), count_edits=count_edits
            )
    out = {"sent_id": sent.id, **_replies(res)}
    if count_edits:
        out["edited"] = [serialize_message(m) for m in res.edited]
    return out


async def send_message(
    tg: TelegramSession,
    bot: str,
    text: str,
    wait: bool = True,
    timeout: float | None = None,
    expect_count: int = 1,
) -> dict[str, Any]:
    check_range("expect_count", expect_count, 1, MAX_EXPECT_COUNT)
    async with tg.chat(bot) as chat:
        return await _send_and_collect(
            tg, chat, lambda: tg.send_text(chat, text), wait=wait, timeout=timeout, expect_count=expect_count
        )


async def send_file(
    tg: TelegramSession,
    bot: str,
    path: str,
    caption: str | None = None,
    as_photo: bool = False,
    wait: bool = True,
    timeout: float | None = None,
) -> dict[str, Any]:
    file = resolve_upload_path(path, tg.cfg, Path.cwd())
    async with tg.chat(bot) as chat:

        async def send() -> Any:
            await tg.throttle()
            return await chat.client.send_file(
                chat.entity, file, caption=caption or "", force_document=not as_photo, parse_mode=None
            )

        return await _send_and_collect(tg, chat, send, wait=wait, timeout=timeout, expect_count=1)


async def get_messages(
    tg: TelegramSession,
    bot: str,
    limit: int = 10,
    after_id: int | None = None,
) -> dict[str, Any]:
    check_range("limit", limit, 1, MAX_LIMIT)
    async with tg.chat(bot) as chat:
        if after_id is None:
            found = list(reversed(await chat.client.get_messages(chat.entity, limit=limit)))
        else:
            found = list(await chat.client.get_messages(chat.entity, limit=limit, min_id=after_id, reverse=True))
    return {"messages": [serialize_message(m) for m in found]}


async def wait_for_reply(
    tg: TelegramSession,
    bot: str,
    after_id: int,
    timeout: float | None = None,
    expect_count: int = 1,
) -> dict[str, Any]:
    check_range("expect_count", expect_count, 1, MAX_EXPECT_COUNT)
    async with tg.chat(bot) as chat:
        res = await _wait_after(tg, chat, after_id, timeout=timeout, expect_count=expect_count)
    return _replies(res)


async def _wait_after(
    tg: TelegramSession, chat: Chat, after_id: int, *, timeout: float | None, expect_count: int
) -> Collected:
    """Listen first, then add what already arrived after `after_id`, then wait for the rest."""
    async with tg.listen(chat, after_id=after_id) as collector:
        for msg in await chat.client.get_messages(chat.entity, min_id=after_id, limit=50) or []:
            collector.add_new(msg)
        return await tg.collect(chat, collector, expect_count=expect_count, timeout=_timeout(tg, timeout))


async def _target_message(chat: Chat, message_id: int | None) -> Any:
    if message_id is not None:
        msg = await chat.client.get_messages(chat.entity, ids=message_id)
        if msg is None or msg.out:
            raise ToolFailure("message_not_found", f"No message {message_id} from the bot in this chat.")
        return msg
    recent = await chat.client.get_messages(chat.entity, limit=RECENT_FOR_BUTTONS)
    msg = latest_with_buttons(list(recent or []))
    if msg is None:
        raise ToolFailure(
            "button_not_found", f"No message with buttons in the last {RECENT_FOR_BUTTONS} messages.", available=[]
        )
    return msg


async def click_button(
    tg: TelegramSession,
    bot: str,
    label: str | None = None,
    row: int | None = None,
    col: int | None = None,
    message_id: int | None = None,
    wait: bool = True,
    timeout: float | None = None,
) -> dict[str, Any]:
    async with tg.chat(bot) as chat:
        msg = await _target_message(chat, message_id)
        button, r, c = find_button(msg, label, row, col)
        kind = button_type(button)
        result: dict[str, Any] = {
            "clicked": False,
            "button": {"text": button.text, "type": kind, "row": r, "col": c},
            "message_id": msg.id,
            "callback_answer": None,
            "replies": [],
            "edited": [],
            "timed_out": False,
        }
        if kind in ("url", "web_app"):
            return {**result, "url": button.type.url}
        if kind == "switch_inline":
            return {**result, "query": button.type.query}
        if kind == "reply":
            sent_reply = await _send_and_collect(
                tg, chat, lambda: tg.send_text(chat, button.text),
                wait=wait, timeout=timeout, expect_count=1, count_edits=True,
            )
            return {**result, "clicked": True, **sent_reply}
        if kind == "callback" and not button.type.requires_password:
            return {**result, **await _press_callback(tg, chat, msg, button, wait=wait, timeout=timeout)}
        raise ToolFailure(
            "button_not_supported",
            f"{button.text!r} is a {kind} button{' that needs a password' if kind == 'callback' else ''}; "
            "this server doesn't press those (contact and location buttons would share the test account's data).",
        )


async def _press_callback(
    tg: TelegramSession, chat: Chat, msg: Any, button: Any, *, wait: bool, timeout: float | None
) -> dict[str, Any]:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + _timeout(tg, timeout)
    newest = await chat.client.get_messages(chat.entity, limit=1)
    after_id = max([msg.id, *(m.id for m in newest or [])])
    async with tg.listen(chat, after_id=after_id) as collector:
        await tg.throttle()
        request = GetBotCallbackAnswerRequest(peer=chat.entity, msg_id=msg.id, data=button.type.data)
        try:
            answer = await asyncio.wait_for(chat.client(request), max(0.0, deadline - loop.time()))
            callback_answer = {"text": answer.message, "alert": bool(answer.alert), "url": answer.url}
        except (errors.BotResponseTimeoutError, TimeoutError):
            answer, callback_answer = None, None
        # A toast, alert or URL is already the bot's response: then only wait out the quiet period.
        answered = answer is not None and bool(answer.message or answer.url or answer.alert)
        if wait:
            res = await tg.collect(
                chat, collector, expect_count=0 if answered else 1,
                timeout=max(0.0, deadline - loop.time()), count_edits=True,
            )
        else:
            res = collector.snapshot(0, count_edits=True)
    return {
        "clicked": True,
        "callback_answer": callback_answer,
        "replies": [serialize_message(m) for m in res.replies],
        "edited": [serialize_message(m) for m in res.edited],
        "timed_out": res.timed_out,
    }


def _compile(regex: str) -> re.Pattern[str]:
    try:
        return re.compile(regex, re.S)
    except re.error as exc:
        raise ToolFailure("invalid_argument", f"regex {regex!r} is invalid: {exc}") from None


def check_reply(
    msg: Any, contains: str | None, regex: str | None, has_buttons: bool | None
) -> tuple[bool, str]:
    """Check a bot message's plain text (no Markdown) and buttons against the conditions."""
    text = plain_text(msg)
    failed: list[str] = []
    if contains is not None and contains not in text:
        failed.append(f"text does not contain {contains!r}")
    if regex is not None:
        if not _compile(regex).search(text):
            failed.append(f"text does not match /{regex}/")
    if has_buttons is not None:
        present = bool(button_rows(msg.reply_markup))
        if present != has_buttons:
            failed.append("message has buttons" if present else "message has no buttons")
    if not failed:
        return True, "all conditions met"
    return False, "; ".join(failed) + f"; actual text: {text[:200]!r}"


async def assert_reply(
    tg: TelegramSession,
    bot: str,
    contains: str | None = None,
    regex: str | None = None,
    has_buttons: bool | None = None,
    after_id: int | None = None,
    timeout: float | None = None,
) -> dict[str, Any]:
    if regex is not None:
        _compile(regex)  # an invalid pattern fails now, not after the wait
    async with tg.chat(bot) as chat:
        if after_id is not None:
            return await _assert_eventually(tg, chat, after_id, timeout, contains, regex, has_buttons)
        recent = await chat.client.get_messages(chat.entity, limit=RECENT_FOR_BUTTONS)
        msg = next((m for m in recent or [] if not m.out and not isinstance(m, types.MessageService)), None)
        if msg is None:
            return {"passed": False, "reason": "no bot message in the chat", "matched_message": None}
    passed, reason = check_reply(msg, contains, regex, has_buttons)
    return {"passed": passed, "reason": reason, "matched_message": serialize_message(msg)}


async def _assert_eventually(
    tg: TelegramSession,
    chat: Chat,
    after_id: int,
    timeout: float | None,
    contains: str | None,
    regex: str | None,
    has_buttons: bool | None,
) -> dict[str, Any]:
    """Re-check the newest reply after every new message or edit until it passes or time runs out,
    so a "Loading…" placeholder that is edited into the answer later still passes."""
    loop = asyncio.get_running_loop()
    wait_s = _timeout(tg, timeout)
    deadline = loop.time() + wait_s

    async def sweep_history() -> None:
        for msg in await chat.client.get_messages(chat.entity, min_id=after_id, limit=HISTORY_SWEEP_LIMIT) or []:
            collector.add_new(msg)

    async with tg.listen(chat, after_id=after_id) as collector:
        await sweep_history()
        swept_at_end = False
        while True:
            version = collector.version
            replies = collector.snapshot(1).replies
            if replies and check_reply(replies[-1], contains, regex, has_buttons)[0]:
                break
            remaining = deadline - loop.time()
            if remaining <= 0:
                if swept_at_end:
                    break
                swept_at_end = True  # one last look for replies whose update events were missed
                await sweep_history()
                continue
            await collector.next_activity(version, remaining)
        replies = collector.snapshot(1).replies
    if not replies:
        return {
            "passed": False,
            "reason": f"no bot reply after message {after_id} within {wait_s:g} s",
            "matched_message": None,
        }
    passed, reason = check_reply(replies[-1], contains, regex, has_buttons)
    return {"passed": passed, "reason": reason, "matched_message": serialize_message(replies[-1])}


async def get_bot_info(tg: TelegramSession, bot: str) -> dict[str, Any]:
    async with tg.chat(bot) as chat:
        full = await chat.client(GetFullUserRequest(chat.entity))
    user = chat.entity
    info = full.full_user.bot_info
    return {
        "id": user.id,
        "username": user.username,
        "name": " ".join(part for part in (user.first_name, user.last_name) if part),
        "about": full.full_user.about,
        "description": info.description if info else None,
        "commands": [{"command": c.command, "description": c.description} for c in (info.commands or [])]
        if info
        else [],
        "menu_button": _menu_button(info),
    }


def _menu_button(info: Any) -> dict[str, Any] | None:
    """The button next to the chat's text field: a Mini App, the command list, or none."""
    button = getattr(info, "menu_button", None) if info else None
    if isinstance(button, types.BotMenuButton):
        return {"type": "web_app", "text": button.text, "url": button.url}
    if isinstance(button, types.BotMenuButtonCommands):
        return {"type": "commands"}
    return None


async def reset_chat(tg: TelegramSession, bot: str, send_start: bool = True) -> dict[str, Any]:
    async with tg.chat(bot) as chat:
        counted = await chat.client.get_messages(chat.entity, limit=0)
        deleted_count = getattr(counted, "total", 0) or 0
        while True:  # only ever this bot's chat, only on the tester's side (revoke=False)
            result = await chat.client(
                DeleteHistoryRequest(peer=chat.entity, max_id=0, just_clear=True, revoke=False)
            )
            if not result.offset:
                break
        if not send_start:
            return {"deleted_count": deleted_count, "sent_id": None, "replies": [], "timed_out": False}
        started = await _send_and_collect(
            tg, chat, lambda: tg.send_text(chat, "/start"), wait=True, timeout=None, expect_count=1
        )
    return {"deleted_count": deleted_count, **started}
