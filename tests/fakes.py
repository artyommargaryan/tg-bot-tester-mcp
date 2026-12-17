"""A scripted stand-in for TelegramClient: just the calls the server makes, no network."""

from __future__ import annotations

import asyncio
import inspect
from types import SimpleNamespace
from typing import Any, Callable

from telethon import events
from telethon.helpers import TotalList
from telethon.tl import functions, types

from tests.factories import BOT_ID, DEFAULT_DATE, make_message


class FakeClient:
    def __init__(self) -> None:
        self.bot = types.User(id=BOT_ID, username="demo_bot", first_name="Demo", bot=True, access_hash=1)
        self.entities: dict[str, Any] = {"@demo_bot": self.bot}
        self.history: list[Any] = []
        self.sent: list[tuple[str, dict]] = []
        self.uploads: list[tuple[str, dict]] = []
        self.requests: list[Any] = []
        self.authorized = True
        self.connected = False
        self.connect_calls = 0
        self.handlers: list[tuple[Callable, Any]] = []
        self._scripts: dict[str, tuple[tuple[Any, ...], float]] = {}
        self._request_handlers: dict[type, Callable] = {
            functions.messages.DeleteHistoryRequest: self._delete_history,
            functions.messages.GetBotCallbackAnswerRequest: lambda r: types.messages.BotCallbackAnswer(cache_time=0),
        }
        self._next_id = 100
        self._tasks: set[asyncio.Task] = set()

    # --- test helpers -------------------------------------------------------------------------
    def next_id(self) -> int:
        self._next_id += 1
        return self._next_id

    def add_history(self, text: str = "", *, out: bool = False, **kw) -> Any:
        msg = make_message(self.next_id(), text, out=out, **kw)
        self.history.append(msg)
        return msg

    def add_service(self, action: Any = None) -> Any:
        """A service message (e.g. "pinned a message") from the bot's side, as Telegram adds them."""
        msg = types.MessageService(
            id=self.next_id(), peer_id=types.PeerUser(BOT_ID), date=DEFAULT_DATE,
            action=action or types.MessageActionPinMessage(), out=False,
        )
        self.history.append(msg)
        return msg

    def script(self, trigger: str, *replies: Any, delay: float = 0.01) -> None:
        """When the user sends `trigger`, the bot answers with `replies` (ids assigned on emit)."""
        self._scripts[trigger] = (replies, delay)

    def on_request(self, request_type: type, handler: Callable) -> None:
        self._request_handlers[request_type] = handler

    async def emit_new(self, msg: Any) -> None:
        for cb, ev in list(self.handlers):
            if isinstance(ev, events.NewMessage) and not isinstance(ev, events.MessageEdited):
                await _call(cb, SimpleNamespace(message=msg))

    async def emit_edit(self, msg: Any) -> None:
        self.history = [msg if m.id == msg.id else m for m in self.history]
        for cb, ev in list(self.handlers):
            if isinstance(ev, events.MessageEdited):
                await _call(cb, SimpleNamespace(message=msg))

    async def settle(self) -> None:
        if self._tasks:
            await asyncio.gather(*self._tasks)

    def _run_script(self, trigger: str) -> None:
        if trigger not in self._scripts:
            return
        replies, delay = self._scripts[trigger]

        async def run() -> None:
            for reply in replies:
                await asyncio.sleep(delay)
                reply.id = self.next_id()
                self.history.append(reply)
                await self.emit_new(reply)

        task = asyncio.ensure_future(run())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _delete_history(self, request: Any) -> Any:
        count = len(self.history)
        self.history = []
        return types.messages.AffectedHistory(pts=1, pts_count=count, offset=0)

    # --- the TelegramClient surface the server uses ---------------------------------------------
    async def connect(self) -> None:
        self.connect_calls += 1
        self.connected = True

    def is_connected(self) -> bool:
        return self.connected

    async def is_user_authorized(self) -> bool:
        return self.authorized

    async def disconnect(self) -> None:
        self.connected = False

    async def get_entity(self, name: str) -> Any:
        if name not in self.entities:
            raise ValueError(f'No user has "{name}" as username')
        value = self.entities[name]
        if isinstance(value, BaseException):
            raise value
        return value

    async def get_messages(self, entity: Any, limit: int | None = None, *, min_id: int = 0,
                           reverse: bool = False, ids: Any = None) -> Any:
        if ids is not None:
            return next((m for m in self.history if m.id == ids), None)
        matching = sorted((m for m in self.history if m.id > min_id), key=lambda m: m.id)
        if limit == 0:
            picked: list[Any] = []
        elif reverse:
            picked = matching[:limit] if limit else matching
        else:
            picked = list(reversed(matching[-limit:] if limit else matching))
        result = TotalList(picked)
        result.total = len(matching)
        return result

    async def send_message(self, entity: Any, text: str, **kwargs: Any) -> Any:
        self.sent.append((text, kwargs))
        msg = self.add_history(text, out=True)
        self._run_script(text)
        return msg

    async def send_file(self, entity: Any, file: Any, **kwargs: Any) -> Any:
        self.uploads.append((str(file), kwargs))
        msg = self.add_history(kwargs.get("caption") or "", out=True)
        self._run_script("<file>")
        return msg

    def add_event_handler(self, callback: Callable, event: Any = None) -> None:
        self.handlers.append((callback, event))

    def remove_event_handler(self, callback: Callable, event: Any = None) -> int:
        before = len(self.handlers)
        self.handlers = [(cb, ev) for cb, ev in self.handlers if cb is not callback]
        return before - len(self.handlers)

    async def __call__(self, request: Any) -> Any:
        self.requests.append(request)
        handler = self._request_handlers.get(type(request))
        if handler is None:
            raise NotImplementedError(type(request).__name__)
        return await _call(handler, request)


async def _call(fn: Callable, arg: Any) -> Any:
    result = fn(arg)
    if inspect.isawaitable(result):
        result = await result
    return result
