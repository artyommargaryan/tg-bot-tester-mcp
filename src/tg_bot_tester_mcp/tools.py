"""The tool logic, as plain async functions over a TelegramSession (server.py exposes them over MCP)."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from telethon import errors

from .client import Chat, TelegramSession, not_logged_in
from .errors import ToolFailure
from .guards import check_range, clamp_timeout, resolve_upload_path
from .serialize import serialize_message
from .waiting import Collected

log = logging.getLogger(__name__)

MAX_EXPECT_COUNT = 20
MAX_LIMIT = 100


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
