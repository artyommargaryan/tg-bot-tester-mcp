"""Collect a bot's replies until enough have arrived and the chat has gone quiet, or a timeout.

Rules: return once `expect_count` replies are in and `quiet` seconds have passed with nothing new,
or at `timeout`, whichever comes first. `timed_out` means fewer than `expect_count` arrived.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from telethon.tl import types

DEFAULT_QUIET = 1.5


@dataclass
class Collected:
    replies: list[Any] = field(default_factory=list)
    edited: list[Any] = field(default_factory=list)
    timed_out: bool = False


class ReplyCollector:
    def __init__(self, after_id: int = 0, *, quiet: float = DEFAULT_QUIET) -> None:
        self.after_id = after_id
        self.quiet = quiet
        self._new: dict[int, Any] = {}
        self._edited: dict[int, Any] = {}
        self._activity = asyncio.Event()
        self._last_activity: float | None = None
        self.version = 0  # bumped on every new message or edit

    def _touch(self) -> None:
        self._last_activity = asyncio.get_running_loop().time()
        self.version += 1
        self._activity.set()

    async def next_activity(self, since: int, timeout: float) -> None:
        """Return once anything arrived after `since` (a `version`), or after `timeout` seconds."""
        if self.version != since or timeout <= 0:
            return
        self._activity.clear()
        try:
            await asyncio.wait_for(self._activity.wait(), timeout)
        except TimeoutError:
            pass

    def add_new(self, msg: Any) -> None:
        if msg.out or isinstance(msg, types.MessageService):
            return
        self._edited.pop(msg.id, None)
        self._new[msg.id] = msg
        self._touch()

    def add_edit(self, msg: Any) -> None:
        if msg.out or isinstance(msg, types.MessageService):
            return
        if msg.id in self._new or msg.id > self.after_id:
            # A message newer than the action is a reply, even if its "new" event was missed.
            self._new[msg.id] = msg
        else:
            self._edited[msg.id] = msg
        self._touch()

    def _replies(self) -> list[Any]:
        return [self._new[i] for i in sorted(self._new) if i > self.after_id]

    def _edits(self) -> list[Any]:
        return [self._edited[i] for i in sorted(self._edited)]

    def _count(self, count_edits: bool) -> int:
        return len(self._replies()) + (len(self._edits()) if count_edits else 0)

    def snapshot(self, expect_count: int, *, count_edits: bool = False) -> Collected:
        return Collected(
            replies=self._replies(),
            edited=self._edits(),
            timed_out=self._count(count_edits) < expect_count,
        )

    async def wait(self, expect_count: int, timeout: float, *, count_edits: bool = False) -> Collected:
        loop = asyncio.get_running_loop()
        start = loop.time()
        deadline = start + max(0.0, timeout)
        while True:
            now = loop.time()
            if self._count(count_edits) >= expect_count:
                wake_at = min((self._last_activity or start) + self.quiet, deadline)
            else:
                wake_at = deadline
            if now >= wake_at:
                break
            self._activity.clear()
            try:
                await asyncio.wait_for(self._activity.wait(), wake_at - now)
            except TimeoutError:
                pass
        return self.snapshot(expect_count, count_edits=count_edits)
