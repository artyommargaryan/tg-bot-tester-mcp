import time

import pytest
from telethon import errors

from tests.factories import make_message
from tg_bot_tester_mcp import tools
from tg_bot_tester_mcp.errors import ToolFailure


def bot_msg(text: str):
    return make_message(0, text)  # id assigned when the fake emits it


async def guarded_error(exc: BaseException, **kw) -> dict:
    async def boom():
        raise exc

    return (await tools.guarded(boom, **kw))["error"]


async def test_guarded_passes_results_through():
    async def ok():
        return {"fine": True}

    assert await tools.guarded(ok) == {"fine": True}


async def test_guarded_maps_tool_failure():
    err = await guarded_error(ToolFailure("bot_not_allowed", "nope", allowed=["@a"]))
    assert err == {"code": "bot_not_allowed", "message": "nope", "allowed": ["@a"]}


async def test_guarded_maps_flood_wait():
    err = await guarded_error(errors.FloodWaitError(request=None, capture=37))
    assert err["code"] == "flood_wait" and err["seconds"] == 37 and "37" in err["message"]


async def test_guarded_maps_revoked_session_and_resets():
    called = []

    async def on_logged_out():
        called.append(True)

    err = await guarded_error(errors.AuthKeyUnregisteredError(request=None), on_logged_out=on_logged_out)
    assert err["code"] == "not_logged_in" and "tg-bot-tester-mcp login" in err["message"] and called == [True]


async def test_guarded_maps_other_rpc_errors():
    err = await guarded_error(errors.RPCError(request=None, message="PEER_ID_INVALID", code=400))
    assert err["code"] == "telegram_error" and "PEER_ID_INVALID" in err["message"]


async def test_guarded_maps_connection_errors():
    assert (await guarded_error(ConnectionError("down")))["code"] == "network_error"


async def test_guarded_hides_unexpected_errors():
    err = await guarded_error(RuntimeError("secret detail"))
    assert err["code"] == "internal_error" and "secret" not in err["message"] and "RuntimeError" in err["message"]


async def test_start_returns_reply_in_one_call(tg, fake):
    fake.script("/start", bot_msg("Welcome!"))
    res = await tools.send_message(tg, "@demo_bot", "/start")
    assert res["sent_id"] == fake.history[0].id
    assert [r["text"] for r in res["replies"]] == ["Welcome!"] and res["timed_out"] is False
    assert res["replies"][0]["from_bot"] is True


async def test_three_part_reply_with_expect_count_3(tg, fake):
    fake.script("/help", bot_msg("one"), bot_msg("two"), bot_msg("three"), delay=0.03)
    res = await tools.send_message(tg, "@demo_bot", "/help", expect_count=3)
    assert [r["text"] for r in res["replies"]] == ["one", "two", "three"] and res["timed_out"] is False


async def test_silent_bot_times_out(tg):
    start = time.monotonic()
    res = await tools.send_message(tg, "@demo_bot", "hello?", timeout=0.3)
    assert res["timed_out"] is True and res["replies"] == []
    assert time.monotonic() - start < 0.3 + 2


async def test_no_wait(tg, fake):
    fake.script("/start", bot_msg("Welcome!"))
    res = await tools.send_message(tg, "@demo_bot", "/start", wait=False)
    assert res["replies"] == [] and res["timed_out"] is False
    await fake.settle()


async def test_expect_count_range(tg):
    with pytest.raises(ToolFailure) as e:
        await tools.send_message(tg, "@demo_bot", "/start", expect_count=0)
    assert e.value.code == "invalid_argument"


async def test_wait_for_reply_includes_reply_already_arrived(tg, fake):
    fake.script("/start", bot_msg("Welcome!"), delay=0.01)
    sent = await tools.send_message(tg, "@demo_bot", "/start", wait=False)
    await fake.settle()
    res = await tools.wait_for_reply(tg, "@demo_bot", after_id=sent["sent_id"], timeout=1)
    assert [r["text"] for r in res["replies"]] == ["Welcome!"] and res["timed_out"] is False


async def test_wait_for_reply_waits_for_late_reply(tg, fake):
    sent = fake.add_history("/slow", out=True)

    async def later():
        import asyncio
        await asyncio.sleep(0.05)
        msg = fake.add_history("finally")
        await fake.emit_new(msg)

    import asyncio
    asyncio.ensure_future(later())
    res = await tools.wait_for_reply(tg, "@demo_bot", after_id=sent.id, timeout=1)
    assert [r["text"] for r in res["replies"]] == ["finally"]


async def test_get_messages_oldest_first_both_sides(tg, fake):
    a = fake.add_history("/start", out=True)
    b = fake.add_history("Welcome")
    c = fake.add_history("thanks", out=True)
    res = await tools.get_messages(tg, "@demo_bot")
    assert [m["id"] for m in res["messages"]] == [a.id, b.id, c.id]
    assert [m["from_bot"] for m in res["messages"]] == [False, True, False]


async def test_get_messages_limit_keeps_newest(tg, fake):
    ids = [fake.add_history(str(i)).id for i in range(5)]
    res = await tools.get_messages(tg, "@demo_bot", limit=2)
    assert [m["id"] for m in res["messages"]] == ids[-2:]


async def test_get_messages_after_id(tg, fake):
    ids = [fake.add_history(str(i)).id for i in range(4)]
    res = await tools.get_messages(tg, "@demo_bot", limit=1, after_id=ids[0])
    assert [m["id"] for m in res["messages"]] == [ids[1]]


async def test_get_messages_limit_range(tg):
    with pytest.raises(ToolFailure) as e:
        await tools.get_messages(tg, "@demo_bot", limit=0)
    assert e.value.code == "invalid_argument"


async def test_send_file_refused_path_sends_nothing(tg, fake, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ToolFailure) as e:
        await tools.send_file(tg, "@demo_bot", "/etc/passwd")
    assert e.value.code == "file_not_allowed" and fake.uploads == []


async def test_send_file_as_document_by_default(tg, fake, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "report.pdf").write_bytes(b"%PDF")
    fake.script("<file>", bot_msg("Got your file"))
    res = await tools.send_file(tg, "@demo_bot", "report.pdf")
    path, kwargs = fake.uploads[0]
    assert path == str((tmp_path / "report.pdf").resolve())
    assert kwargs["force_document"] is True and kwargs["caption"] == "" and kwargs["parse_mode"] is None
    assert [r["text"] for r in res["replies"]] == ["Got your file"]


async def test_send_file_as_photo_with_caption(tg, fake, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "cat.jpg").write_bytes(b"jpg")
    await tools.send_file(tg, "@demo_bot", "cat.jpg", caption="a cat", as_photo=True, wait=False)
    _, kwargs = fake.uploads[0]
    assert kwargs["force_document"] is False and kwargs["caption"] == "a cat"


@pytest.mark.parametrize("error_type", [
    errors.FloodPremiumWaitError, errors.FloodTestPhoneWaitError, errors.SlowModeWaitError,
])
async def test_guarded_maps_every_flood_error(error_type):
    err = await guarded_error(error_type(request=None, capture=12))
    assert err["code"] == "flood_wait" and err["seconds"] == 12


async def test_guarded_maps_duplicated_auth_key_and_resets():
    called = []

    async def on_logged_out():
        called.append(True)

    err = await guarded_error(errors.AuthKeyDuplicatedError(request=None), on_logged_out=on_logged_out)
    assert err["code"] == "not_logged_in" and called == [True]


async def test_guarded_telegram_error_keeps_detail():
    err = await guarded_error(errors.MessageIdInvalidError(request=None))
    assert err["code"] == "telegram_error"
    assert "MessageIdInvalidError" in err["message"] and "invalid" in err["message"]


async def test_get_messages_marks_service_messages(tg, fake):
    fake.add_history("Order #123 confirmed")
    fake.add_service()
    res = await tools.get_messages(tg, "@demo_bot")
    assert res["messages"][-1]["service"] == "pin_message" and "service" not in res["messages"][0]
