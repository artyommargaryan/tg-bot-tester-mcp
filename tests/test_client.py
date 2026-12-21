import asyncio
import dataclasses
import sys

import pytest
from telethon.tl import types

from tests.factories import make_message
from tg_bot_tester_mcp.client import TelegramSession, make_client
from tg_bot_tester_mcp.errors import ToolFailure


async def failure(coro) -> ToolFailure:
    with pytest.raises(ToolFailure) as e:
        await coro
    return e.value


async def test_missing_session_is_not_logged_in_and_creates_nothing(cfg, factory, tmp_path):
    missing = tmp_path / "nowhere" / "none.session"
    tg = TelegramSession(dataclasses.replace(cfg, session_path=missing), client_factory=factory)
    err = await failure(tg.get_client())
    assert err.code == "not_logged_in" and "tg-bot-tester-mcp login" in err.message
    assert factory.calls == 0 and not missing.exists()


async def test_unauthorized_session_is_not_logged_in(tg, fake, factory):
    fake.authorized = False
    assert (await failure(tg.get_client())).code == "not_logged_in"
    assert fake.connected is False
    await failure(tg.get_client())
    assert factory.calls == 2


async def test_client_built_once(tg, factory):
    first = await tg.get_client()
    assert await tg.get_client() is first and factory.calls == 1


async def test_reconnects_when_disconnected(tg, fake):
    await tg.get_client()
    await fake.disconnect()
    await tg.get_client()
    assert fake.connected and fake.connect_calls == 2


async def test_connect_timeout_is_network_error(cfg, fake):
    async def hang():
        await asyncio.sleep(10)

    fake.connect = hang
    tg = TelegramSession(cfg, client_factory=lambda c: fake, connect_timeout=0.05)
    assert (await failure(tg.get_client())).code == "network_error"


async def test_unlisted_bot_refused_before_connecting(tg, factory):
    async def use():
        async with tg.chat("@other_bot"):
            pass

    assert (await failure(use())).code == "bot_not_allowed"
    assert factory.calls == 0


async def test_chat_yields_resolved_bot(tg, fake):
    async with tg.chat("@Demo_Bot") as chat:
        assert chat.entity is fake.bot and chat.username == "demo_bot" and chat.client is fake


async def test_allowed_name_that_is_a_person_refused(tg, fake):
    fake.entities["@demo_bot"] = types.User(id=5, username="demo_bot", bot=False)

    async def use():
        async with tg.chat("@demo_bot"):
            pass

    err = await failure(use())
    assert err.code == "bot_not_allowed" and "not a bot" in err.message


async def test_unknown_username_is_bot_not_found(tg, fake):
    del fake.entities["@demo_bot"]

    async def use():
        async with tg.chat("@demo_bot"):
            pass

    assert (await failure(use())).code == "bot_not_found"


def test_lock_shared_across_spellings(tg):
    assert tg.lock("@Demo_Bot") is tg.lock("demo_bot")


async def test_chat_holds_the_bot_lock(tg):
    async with tg.chat("@demo_bot"):
        assert tg.lock("demo_bot").locked()
    assert not tg.lock("demo_bot").locked()


def _record_send_times(fake, loop) -> list[float]:
    times: list[float] = []
    send = fake.send_message

    async def timed(*args, **kwargs):
        times.append(loop.time())
        return await send(*args, **kwargs)

    fake.send_message = timed
    return times


async def test_sends_are_spaced(cfg, fake):
    tg = TelegramSession(cfg, client_factory=lambda c: fake, send_interval=0.1)
    times = _record_send_times(fake, asyncio.get_running_loop())
    async with tg.chat("@demo_bot") as chat:
        await tg.send_text(chat, "one")
        await tg.send_text(chat, "two")
    assert times[1] - times[0] >= 0.1


async def test_sends_stay_spaced_when_sleep_wakes_early(cfg, fake, monkeypatch):
    # asyncio may wake a sleeper up to one clock tick early: about 16 ms on Windows with Python 3.11.
    real_sleep = asyncio.sleep

    async def early_sleep(delay, *args, **kwargs):
        await real_sleep(delay * 0.8, *args, **kwargs)

    monkeypatch.setattr(asyncio, "sleep", early_sleep)
    tg = TelegramSession(cfg, client_factory=lambda c: fake, send_interval=0.1)
    times = _record_send_times(fake, asyncio.get_running_loop())
    async with tg.chat("@demo_bot") as chat:
        await tg.send_text(chat, "one")
        await tg.send_text(chat, "two")
    assert times[1] - times[0] >= 0.1


async def test_sent_text_is_plain(tg, fake):
    async with tg.chat("@demo_bot") as chat:
        await tg.send_text(chat, "/start my_param")
    assert fake.sent[-1] == ("/start my_param", {"parse_mode": None})


async def test_listen_registers_and_removes_handlers(tg, fake):
    async with tg.chat("@demo_bot") as chat:
        async with tg.listen(chat, after_id=10) as col:
            assert len(fake.handlers) == 2 and col.after_id == 10
            await fake.emit_new(make_message(11, "hi"))
            assert [m.id for m in col.snapshot(1).replies] == [11]
        assert fake.handlers == []


async def test_collect_sweeps_history_for_missed_reply(tg, fake):
    async with tg.chat("@demo_bot") as chat, tg.listen(chat, after_id=0) as col:
        sent = await tg.send_text(chat, "/start")
        col.after_id = sent.id
        fake.add_history("missed by the event stream")
        res = await tg.collect(chat, col, expect_count=1, timeout=0.1)
    assert [m.message for m in res.replies] == ["missed by the event stream"]
    assert res.timed_out is False


def test_make_client_settings(cfg, tmp_path):
    client = make_client(cfg)
    assert client.flood_sleep_threshold == 0
    test_cfg = dataclasses.replace(cfg, session_path=tmp_path / "test.session", test_dc=True)
    test_client = make_client(test_cfg)
    assert test_client.session.dc_id == 2 and test_client.session.server_address == "149.154.167.40"


async def test_second_process_on_same_session_is_refused(cfg, fake):
    from tests.fakes import FakeClient

    first = TelegramSession(cfg, client_factory=lambda c: fake)
    await first.get_client()
    second = TelegramSession(cfg, client_factory=lambda c: FakeClient())
    err = await failure(second.get_client())
    assert err.code == "session_in_use" and "TG_SESSION_PATH" in err.message
    await first.reset()
    await second.get_client()


async def test_session_lock_released_when_not_logged_in(cfg, fake):
    from tests.fakes import FakeClient

    fake.authorized = False
    first = TelegramSession(cfg, client_factory=lambda c: fake)
    assert (await failure(first.get_client())).code == "not_logged_in"
    await TelegramSession(cfg, client_factory=lambda c: FakeClient()).get_client()


@pytest.mark.skipif(sys.platform == "win32", reason="no Unix permission bits on Windows")
async def test_session_lock_file_owner_only(cfg, fake):
    import stat

    await TelegramSession(cfg, client_factory=lambda c: fake).get_client()
    lock = cfg.session_path.with_name(cfg.session_path.name + ".lock")
    assert stat.S_IMODE(lock.stat().st_mode) == 0o600
