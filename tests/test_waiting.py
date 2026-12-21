import asyncio
import time

from tests.factories import DEFAULT_DATE, make_message
from tests.timing import CLOCK_TICK
from tg_bot_tester_mcp.waiting import ReplyCollector

QUIET = 0.05


def emit_later(col: ReplyCollector, delay: float, msg, *, edit: bool = False) -> asyncio.Task:
    async def run():
        await asyncio.sleep(delay)
        (col.add_edit if edit else col.add_new)(msg)

    return asyncio.ensure_future(run())


def ids(messages) -> list[int]:
    return [m.id for m in messages]


async def test_returns_after_first_reply_and_quiet():
    col = ReplyCollector(10, quiet=QUIET)
    emit_later(col, 0.02, make_message(11, "hi"))
    start = time.monotonic()
    res = await col.wait(1, 2.0)
    assert ids(res.replies) == [11] and res.timed_out is False
    assert time.monotonic() - start < 0.5


async def test_three_parts_with_expect_count_3():
    col = ReplyCollector(10, quiet=QUIET)
    for i, delay in enumerate([0.02, 0.10, 0.18]):
        emit_later(col, delay, make_message(11 + i, f"part {i}"))
    res = await col.wait(3, 2.0)
    assert ids(res.replies) == [11, 12, 13] and res.timed_out is False


async def test_quick_parts_return_together_with_expect_1():
    col = ReplyCollector(10, quiet=QUIET)
    for i, delay in enumerate([0.01, 0.02, 0.03]):
        emit_later(col, delay, make_message(11 + i))
    res = await col.wait(1, 2.0)
    assert ids(res.replies) == [11, 12, 13]


async def test_silent_bot_times_out():
    col = ReplyCollector(10, quiet=QUIET)
    start = time.monotonic()
    res = await col.wait(1, 0.2)
    elapsed = time.monotonic() - start
    assert res.replies == [] and res.timed_out is True
    assert 0.2 - CLOCK_TICK <= elapsed < 0.4


async def test_partial_then_timeout():
    col = ReplyCollector(10, quiet=QUIET)
    emit_later(col, 0.02, make_message(11))
    res = await col.wait(3, 0.2)
    assert ids(res.replies) == [11] and res.timed_out is True


async def test_ignores_outgoing_and_old():
    col = ReplyCollector(10, quiet=QUIET)
    col.add_new(make_message(12, "/start", out=True))
    col.add_new(make_message(9, "old"))
    res = await col.wait(1, 0.1)
    assert res.replies == [] and res.timed_out is True


async def test_after_id_set_late_drops_earlier():
    col = ReplyCollector(quiet=QUIET)
    col.add_new(make_message(5, "before the send"))
    col.after_id = 10
    col.add_new(make_message(11, "reply"))
    res = await col.wait(1, 0.5)
    assert ids(res.replies) == [11]


async def test_edit_of_reply_replaces_it():
    col = ReplyCollector(10, quiet=QUIET)
    col.add_new(make_message(11, "Loading"))
    emit_later(col, 0.02, make_message(11, "Done", edit_date=DEFAULT_DATE), edit=True)
    await asyncio.sleep(0.03)
    res = await col.wait(1, 0.5)
    assert ids(res.replies) == [11] and res.replies[0].message == "Done"
    assert res.edited == []


async def test_edit_of_older_message_goes_to_edited():
    col = ReplyCollector(10, quiet=QUIET)
    emit_later(col, 0.02, make_message(7, "Saved", edit_date=DEFAULT_DATE), edit=True)
    res = await col.wait(1, 0.5, count_edits=True)
    assert ids(res.edited) == [7] and res.replies == [] and res.timed_out is False


async def test_latest_edit_wins():
    col = ReplyCollector(10, quiet=QUIET)
    col.add_edit(make_message(7, "first", edit_date=DEFAULT_DATE))
    col.add_edit(make_message(7, "second", edit_date=DEFAULT_DATE))
    res = col.snapshot(1, count_edits=True)
    assert [m.message for m in res.edited] == ["second"]


async def test_edit_not_counted_without_count_edits():
    col = ReplyCollector(10, quiet=QUIET)
    emit_later(col, 0.02, make_message(7, "Saved", edit_date=DEFAULT_DATE), edit=True)
    res = await col.wait(1, 0.2)
    assert res.timed_out is True


async def test_duplicate_new_message_deduped():
    col = ReplyCollector(10, quiet=QUIET)
    col.add_new(make_message(11))
    col.add_new(make_message(11))
    res = await col.wait(1, 0.5)
    assert ids(res.replies) == [11]


async def test_messages_added_before_wait_count():
    col = ReplyCollector(10, quiet=QUIET)
    col.add_new(make_message(11))
    start = time.monotonic()
    res = await col.wait(1, 2.0)
    assert ids(res.replies) == [11] and res.timed_out is False
    assert time.monotonic() - start < 0.5


async def test_zero_timeout_returns_at_once():
    col = ReplyCollector(10, quiet=QUIET)
    res = await col.wait(1, 0)
    assert res.timed_out is True


async def test_edit_of_unseen_new_message_counts_as_reply():
    col = ReplyCollector(10, quiet=QUIET)
    col.add_edit(make_message(12, "Done", edit_date=DEFAULT_DATE))
    res = col.snapshot(1)
    assert ids(res.replies) == [12] and res.edited == [] and res.timed_out is False


async def test_new_message_after_its_edit_is_not_duplicated():
    col = ReplyCollector(10, quiet=QUIET)
    col.add_edit(make_message(12, "Done", edit_date=DEFAULT_DATE))
    col.add_new(make_message(12, "Done", edit_date=DEFAULT_DATE))
    res = col.snapshot(1, count_edits=True)
    assert ids(res.replies) == [12] and res.edited == []


def service_message(id: int):
    from telethon.tl import types

    from tests.factories import BOT_ID

    return types.MessageService(
        id=id, peer_id=types.PeerUser(BOT_ID), date=DEFAULT_DATE, action=types.MessageActionPinMessage(), out=False
    )


async def test_service_messages_ignored():
    col = ReplyCollector(10, quiet=QUIET)
    col.add_new(service_message(11))
    col.add_edit(service_message(12))
    res = col.snapshot(1, count_edits=True)
    assert res.replies == [] and res.edited == [] and res.timed_out is True


async def test_next_activity_wakes_on_new_message():
    col = ReplyCollector(10, quiet=QUIET)
    version = col.version
    emit_later(col, 0.02, make_message(11))
    start = time.monotonic()
    await col.next_activity(version, 1.0)
    assert time.monotonic() - start < 0.5 and col.version != version


async def test_next_activity_returns_at_timeout():
    col = ReplyCollector(10, quiet=QUIET)
    start = time.monotonic()
    await col.next_activity(col.version, 0.1)
    assert 0.1 - CLOCK_TICK <= time.monotonic() - start < 0.3
