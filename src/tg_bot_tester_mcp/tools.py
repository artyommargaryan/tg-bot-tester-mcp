"""The tool logic, as plain async functions over a TelegramSession (server.py exposes them over MCP)."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from telethon import errors
from telethon.tl.functions.messages import GetBotCallbackAnswerRequest

from .buttons import find_button, latest_with_buttons
from .client import Chat, TelegramSession, not_logged_in
from .errors import ToolFailure
from .guards import check_range, clamp_timeout, resolve_upload_path
from .serialize import button_type, serialize_message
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
    except errors.FloodWaitError as exc:
        return ToolFailure(
            "flood_wait",
            f"Telegram asks to wait {exc.seconds} s before the next request. Not retried automatically.",
            seconds=exc.seconds,
        ).to_dict()
    except errors.UnauthorizedError:
        if on_logged_out is not None:
            await on_logged_out()
        return not_logged_in("Telegram rejected the session.").to_dict()
    except errors.RPCError as exc:
        return ToolFailure("telegram_error", f"{type(exc).__name__}: {exc.message}").to_dict()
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
) -> dict[str, Any]:
    async with tg.listen(chat) as collector:
        sent = await send()
        collector.after_id = sent.id
        if not wait:
            return {"sent_id": sent.id, "replies": [], "timed_out": False}
        res = await tg.collect(chat, collector, expect_count=expect_count, timeout=_timeout(tg, timeout))
    return {"sent_id": sent.id, **_replies(res)}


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
                tg, chat, lambda: tg.send_text(chat, button.text), wait=wait, timeout=timeout, expect_count=1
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
    newest = await chat.client.get_messages(chat.entity, limit=1)
    after_id = max([msg.id, *(m.id for m in newest or [])])
    async with tg.listen(chat, after_id=after_id) as collector:
        await tg.throttle()
        try:
            answer = await chat.client(
                GetBotCallbackAnswerRequest(peer=chat.entity, msg_id=msg.id, data=button.type.data)
            )
            callback_answer = {"text": answer.message, "alert": bool(answer.alert), "url": answer.url}
        except errors.BotResponseTimeoutError:
            callback_answer = None
        if wait:
            res = await tg.collect(
                chat, collector, expect_count=1, timeout=_timeout(tg, timeout), count_edits=True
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
