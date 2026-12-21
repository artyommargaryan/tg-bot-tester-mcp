"""The one Telethon client of the server process, plus allow-list, locks, spacing and listening."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from telethon import TelegramClient, errors, events
from telethon.tl import types

from .config import Config
from .errors import ToolFailure
from .guards import check_allowed, normalize_username
from .waiting import DEFAULT_QUIET, Collected, ReplyCollector

try:  # POSIX
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]
try:  # Windows
    import msvcrt
except ImportError:
    msvcrt = None  # type: ignore[assignment]

_CLOCK_TICK = time.get_clock_info("monotonic").resolution  # what loop.time() uses

log = logging.getLogger(__name__)

SEND_INTERVAL = 0.5  # seconds between outgoing requests, account-wide; deliberately not configurable
HISTORY_SWEEP_LIMIT = 50
TEST_DC = (2, "149.154.167.40", 443)


def make_client(cfg: Config) -> TelegramClient:
    client = TelegramClient(
        str(cfg.session_path),
        cfg.api_id,
        cfg.api_hash,
        flood_sleep_threshold=0,  # never sleep through a flood wait: report flood_wait instead
        connection_retries=3,
        receive_updates=True,
    )
    if cfg.test_dc and client.session.auth_key is None:
        client.session.set_dc(*TEST_DC)
    return client


def not_logged_in(detail: str) -> ToolFailure:
    return ToolFailure(
        "not_logged_in",
        f"{detail} Run `tg-bot-tester-mcp login` in a terminal with the same TG_API_ID, TG_API_HASH "
        "and TG_SESSION_PATH, then try again.",
    )


class SessionLock:
    """An exclusive lock on `<session>.lock`, so two processes never share one session file.

    Telethon's SQLite session keeps a write transaction open between commits; a second process
    on the same file stalls and then fails with "database is locked". Refuse it clearly instead.
    """

    def __init__(self, session_path: Path) -> None:
        self.session_path = session_path
        self.path = session_path.with_name(session_path.name + ".lock")
        self._fd: int | None = None

    def acquire(self) -> None:
        if self._fd is not None:
            return
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            elif msvcrt is not None:  # pragma: no cover - Windows
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            os.close(fd)
            raise ToolFailure(
                "session_in_use",
                f"Another tg-bot-tester-mcp process (a server or a login) is using the session "
                f"{self.session_path}. Close it, or give this one its own TG_SESSION_PATH and log in for it.",
            ) from None
        self._fd = fd

    def release(self) -> None:
        if self._fd is None:
            return
        fd, self._fd = self._fd, None
        try:
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_UN)
            elif msvcrt is not None:  # pragma: no cover - Windows
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        finally:
            os.close(fd)


@dataclass
class Chat:
    client: Any
    entity: types.User
    username: str


class TelegramSession:
    def __init__(
        self,
        cfg: Config,
        *,
        client_factory: Callable[[Config], Any] = make_client,
        send_interval: float = SEND_INTERVAL,
        quiet: float = DEFAULT_QUIET,
        connect_timeout: float = 15.0,
    ) -> None:
        self.cfg = cfg
        self.send_interval = send_interval
        self.quiet = quiet
        self.connect_timeout = connect_timeout
        self._factory = client_factory
        self._session_lock = SessionLock(cfg.session_path)
        self._client: Any = None
        self._client_lock = asyncio.Lock()
        self._send_lock = asyncio.Lock()
        self._last_send: float | None = None
        self._locks: dict[str, asyncio.Lock] = {}
        self._entities: dict[str, types.User] = {}

    async def _connect(self, client: Any) -> None:
        try:
            await asyncio.wait_for(client.connect(), self.connect_timeout)
        except (TimeoutError, OSError) as exc:
            raise ToolFailure(
                "network_error", f"Could not connect to Telegram ({type(exc).__name__}). Check the network."
            ) from None

    async def get_client(self) -> Any:
        async with self._client_lock:
            if self._client is None:
                if not self.cfg.session_path.exists():
                    raise not_logged_in("No Telegram session file yet.")
                self._session_lock.acquire()
                try:
                    client = self._factory(self.cfg)
                    try:
                        await self._connect(client)
                        authorized = await client.is_user_authorized()
                    except BaseException:
                        await _quiet_disconnect(client)
                        raise
                    if not authorized:
                        await _quiet_disconnect(client)
                        raise not_logged_in("The Telegram session has expired or was revoked.")
                except BaseException:
                    self._session_lock.release()
                    raise
                self._client = client
            elif not self._client.is_connected():
                await self._connect(self._client)
            return self._client

    async def reset(self) -> None:
        """Forget the client, e.g. after Telegram says the session was revoked."""
        async with self._client_lock:
            client, self._client = self._client, None
            self._entities.clear()
        if client is not None:
            await _quiet_disconnect(client)
        self._session_lock.release()

    def lock(self, bot: str) -> asyncio.Lock:
        return self._locks.setdefault(normalize_username(bot), asyncio.Lock())

    async def _resolve(self, client: Any, name: str) -> types.User:
        if name in self._entities:
            return self._entities[name]
        try:
            entity = await client.get_entity(f"@{name}")
        except (ValueError, errors.UsernameNotOccupiedError, errors.UsernameInvalidError):
            raise ToolFailure("bot_not_found", f"Telegram can't find @{name}.") from None
        if not isinstance(entity, types.User) or not entity.bot:
            raise ToolFailure(
                "bot_not_allowed", f"@{name} is not a bot. This server only talks to bots in TG_ALLOWED_BOTS."
            )
        self._entities[name] = entity
        return entity

    @asynccontextmanager
    async def chat(self, bot: str) -> AsyncIterator[Chat]:
        name = check_allowed(bot, self.cfg)
        async with self.lock(name):
            client = await self.get_client()
            entity = await self._resolve(client, name)
            yield Chat(client=client, entity=entity, username=name)

    async def throttle(self) -> None:
        async with self._send_lock:
            loop = asyncio.get_running_loop()
            if self._last_send is not None:
                ready = self._last_send + self.send_interval
                # asyncio may wake a sleeper up to one clock tick early (about 16 ms on Windows with
                # Python 3.11), so check again, and add a tick so the re-check doesn't spin.
                while (wait := ready - loop.time()) > 0:
                    await asyncio.sleep(wait + _CLOCK_TICK)
            self._last_send = loop.time()

    async def send_text(self, chat: Chat, text: str) -> Any:
        await self.throttle()
        return await chat.client.send_message(chat.entity, text, parse_mode=None)

    @asynccontextmanager
    async def listen(self, chat: Chat, after_id: int = 0) -> AsyncIterator[ReplyCollector]:
        collector = ReplyCollector(after_id, quiet=self.quiet)

        async def on_new(event: Any) -> None:
            collector.add_new(event.message)

        async def on_edit(event: Any) -> None:
            collector.add_edit(event.message)

        new_event = events.NewMessage(chats=chat.entity, incoming=True)
        edit_event = events.MessageEdited(chats=chat.entity)
        chat.client.add_event_handler(on_new, new_event)
        chat.client.add_event_handler(on_edit, edit_event)
        try:
            yield collector
        finally:
            chat.client.remove_event_handler(on_new, new_event)
            chat.client.remove_event_handler(on_edit, edit_event)

    async def collect(
        self,
        chat: Chat,
        collector: ReplyCollector,
        *,
        expect_count: int,
        timeout: float,
        count_edits: bool = False,
    ) -> Collected:
        await collector.wait(expect_count, timeout, count_edits=count_edits)
        # Replies whose update event never arrived are still in the history.
        history = await chat.client.get_messages(
            chat.entity, min_id=collector.after_id, limit=HISTORY_SWEEP_LIMIT
        )
        for msg in history or []:
            collector.add_new(msg)
        return collector.snapshot(expect_count, count_edits=count_edits)


async def _quiet_disconnect(client: Any) -> None:
    try:
        await client.disconnect()
    except Exception:  # noqa: BLE001 - best effort while already failing
        log.debug("disconnect failed", exc_info=True)
