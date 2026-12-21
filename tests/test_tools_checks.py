import asyncio
import time

import pytest
from telethon.tl import functions, types

from tests.factories import DEFAULT_DATE, callback, inline_markup, make_message
from tests.timing import CLOCK_TICK
from tg_bot_tester_mcp import tools
from tg_bot_tester_mcp.errors import ToolFailure
from tg_bot_tester_mcp.tools import check_reply


def test_contains_pass_and_fail_reason():
    ok, why = check_reply(make_message(1, "Hi there"), "Hello", None, None)
    assert not ok and "does not contain 'Hello'" in why and "'Hi there'" in why
    ok, why = check_reply(make_message(1, "Hello there"), "Hello", None, None)
    assert ok and why == "all conditions met"


def test_contains_is_case_sensitive():
    assert check_reply(make_message(1, "hello"), "Hello", None, None)[0] is False


def test_regex_pass_fail_and_invalid():
    assert check_reply(make_message(1, "3 items"), None, r"\d+ items", None)[0] is True
    ok, why = check_reply(make_message(1, "no items"), None, r"\d+ items", None)
    assert not ok and "does not match" in why
    with pytest.raises(ToolFailure) as e:
        check_reply(make_message(1, "x"), None, "(", None)
    assert e.value.code == "invalid_argument"


def test_has_buttons():
    with_buttons = make_message(1, "x", reply_markup=inline_markup([callback("A", b"a")]))
    assert check_reply(with_buttons, None, None, True)[0] is True
    assert check_reply(with_buttons, None, None, False)[0] is False
    ok, why = check_reply(make_message(1, "x"), None, None, True)
    assert not ok and "no buttons" in why


def test_no_conditions_passes():
    assert check_reply(make_message(1, "anything"), None, None, None) == (True, "all conditions met")


def test_failures_are_all_listed():
    ok, why = check_reply(make_message(1, "Hi"), "Hello", r"\d", True)
    assert not ok and why.count(";") >= 2


def test_matches_plain_text_not_markdown():
    msg = make_message(1, "Hello world", entities=[types.MessageEntityBold(0, 5)])
    assert check_reply(msg, "Hello world", None, None)[0] is True


async def test_assert_reply_waits_after_id(tg, fake):
    sent = fake.add_history("/start", out=True)

    async def later():
        await asyncio.sleep(0.02)
        await fake.emit_new(fake.add_history("Welcome!"))

    asyncio.ensure_future(later())
    res = await tools.assert_reply(tg, "@demo_bot", contains="Welcome", after_id=sent.id, timeout=1)
    assert res["passed"] is True and res["matched_message"]["text"] == "Welcome!"


async def test_assert_reply_no_reply(tg, fake):
    sent = fake.add_history("/start", out=True)
    res = await tools.assert_reply(tg, "@demo_bot", contains="Welcome", after_id=sent.id, timeout=0.2)
    assert res["passed"] is False and res["matched_message"] is None and "0.2" in res["reason"]


async def test_assert_reply_checks_newest_without_after_id(tg, fake):
    fake.add_history("older")
    fake.add_history("newest")
    fake.add_history("/cmd", out=True)
    res = await tools.assert_reply(tg, "@demo_bot", contains="newest")
    assert res["passed"] is True and res["matched_message"]["text"] == "newest"


async def test_assert_reply_empty_chat(tg):
    res = await tools.assert_reply(tg, "@demo_bot", contains="x")
    assert res == {"passed": False, "reason": "no bot message in the chat", "matched_message": None}


async def test_get_bot_info(tg, fake):
    full = types.UserFull(
        id=fake.bot.id,
        settings=types.PeerSettings(),
        notify_settings=types.PeerNotifySettings(),
        common_chats_count=0,
        about="Real-estate alerts",
        bot_info=types.BotInfo(description="Tracks listings", commands=[types.BotCommand("start", "Start")]),
    )
    fake.on_request(functions.users.GetFullUserRequest,
                    lambda r: types.users.UserFull(full_user=full, chats=[], users=[fake.bot]))
    res = await tools.get_bot_info(tg, "@demo_bot")
    assert res == {
        "id": fake.bot.id, "username": "demo_bot", "name": "Demo", "about": "Real-estate alerts",
        "description": "Tracks listings", "commands": [{"command": "start", "description": "Start"}],
        "menu_button": None,
    }


async def test_reset_chat_clears_only_bot_chat_then_starts(tg, fake):
    for text in ["a", "b", "c", "d"]:
        fake.add_history(text)
    fake.script("/start", make_message(0, "Welcome!"))
    res = await tools.reset_chat(tg, "@demo_bot")
    deletes = [r for r in fake.requests if isinstance(r, functions.messages.DeleteHistoryRequest)]
    assert len(deletes) == 1
    assert deletes[0].peer is fake.bot and deletes[0].just_clear is True and deletes[0].revoke is False
    assert res["deleted_count"] == 4
    assert fake.sent[-1][0] == "/start" and [r["text"] for r in res["replies"]] == ["Welcome!"]
    assert res["timed_out"] is False


async def test_reset_chat_repeats_until_offset_zero(tg, fake):
    calls = []

    def partial(request):
        calls.append(request)
        return types.messages.AffectedHistory(pts=1, pts_count=1, offset=0 if len(calls) > 1 else 5)

    fake.on_request(functions.messages.DeleteHistoryRequest, partial)
    await tools.reset_chat(tg, "@demo_bot", send_start=False)
    assert len(calls) == 2


async def test_reset_chat_without_start(tg, fake):
    fake.add_history("a")
    res = await tools.reset_chat(tg, "@demo_bot", send_start=False)
    assert fake.sent == [] and res == {"deleted_count": 1, "sent_id": None, "replies": [], "timed_out": False}


async def test_assert_reply_ignores_pin_service_message(tg, fake):
    sent = fake.add_history("/order", out=True)

    async def later():
        await asyncio.sleep(0.02)
        await fake.emit_new(fake.add_history("Order #123 confirmed"))
        await fake.emit_new(fake.add_service())

    asyncio.ensure_future(later())
    res = await tools.assert_reply(tg, "@demo_bot", contains="Order", after_id=sent.id, timeout=1)
    assert res["passed"] is True and res["matched_message"]["text"] == "Order #123 confirmed"


async def test_assert_reply_without_after_id_skips_service(tg, fake):
    fake.add_history("Order #123 confirmed")
    fake.add_service()
    res = await tools.assert_reply(tg, "@demo_bot", contains="Order")
    assert res["passed"] is True


async def test_assert_reply_waits_for_slow_edit(tg, fake):
    sent = fake.add_history("/ask", out=True)

    async def later():
        await asyncio.sleep(0.02)
        loading = fake.add_history("Loading…")
        await fake.emit_new(loading)
        await asyncio.sleep(0.3)  # well past the 0.05 s quiet period
        await fake.emit_edit(make_message(loading.id, "Answer: 42", edit_date=DEFAULT_DATE))

    asyncio.ensure_future(later())
    start = time.monotonic()
    res = await tools.assert_reply(tg, "@demo_bot", contains="42", after_id=sent.id, timeout=2)
    assert res["passed"] is True and res["matched_message"]["text"] == "Answer: 42"
    assert time.monotonic() - start < 1.5


async def test_assert_reply_reports_latest_text_after_timeout(tg, fake):
    sent = fake.add_history("/ask", out=True)
    fake.add_history("Loading…")
    start = time.monotonic()
    res = await tools.assert_reply(tg, "@demo_bot", contains="42", after_id=sent.id, timeout=0.3)
    assert res["passed"] is False and "Loading" in res["reason"]
    assert time.monotonic() - start >= 0.3 - CLOCK_TICK


async def test_assert_reply_invalid_regex_fails_fast(tg, fake):
    sent = fake.add_history("/ask", out=True)
    start = time.monotonic()
    with pytest.raises(ToolFailure) as e:
        await tools.assert_reply(tg, "@demo_bot", regex="(", after_id=sent.id, timeout=2)
    assert e.value.code == "invalid_argument" and time.monotonic() - start < 0.5


def full_user_with_menu(fake, menu_button):
    full = types.UserFull(
        id=fake.bot.id, settings=types.PeerSettings(), notify_settings=types.PeerNotifySettings(),
        common_chats_count=0, bot_info=types.BotInfo(commands=[], menu_button=menu_button),
    )
    fake.on_request(functions.users.GetFullUserRequest,
                    lambda r: types.users.UserFull(full_user=full, chats=[], users=[fake.bot]))


async def test_get_bot_info_reports_web_app_menu_button(tg, fake):
    full_user_with_menu(fake, types.BotMenuButton("Open app", "https://example.com/app"))
    res = await tools.get_bot_info(tg, "@demo_bot")
    assert res["menu_button"] == {"type": "web_app", "text": "Open app", "url": "https://example.com/app"}


async def test_get_bot_info_reports_commands_menu_button(tg, fake):
    full_user_with_menu(fake, types.BotMenuButtonCommands())
    assert (await tools.get_bot_info(tg, "@demo_bot"))["menu_button"] == {"type": "commands"}


async def test_assert_reply_checks_rich_message_text(tg, fake):
    from tests.factories import plain, rich

    fake.add_history("x", rich_message=rich(
        types.PageBlockParagraph(types.TextConcat([types.TextBold(plain("2")), plain(" of 22 categories on")])),
    ))
    res = await tools.assert_reply(tg, "@demo_bot", contains="2 of 22 categories")
    assert res["passed"] is True and res["matched_message"]["rich"] is True


async def test_assert_reply_contains_ignores_markdown_markers(tg, fake):
    fake.add_history("2 of 22 categories on", entities=[types.MessageEntityItalic(0, 21)])
    res = await tools.assert_reply(tg, "@demo_bot", contains="2 of 22 categories")
    assert res["passed"] is True and res["matched_message"]["text"] == "__2 of 22 categories on__"


async def test_reset_chat_description_warns_it_clears_the_whole_history():
    from mcp import Client

    from tg_bot_tester_mcp import server

    async with Client(server.mcp) as client:
        listed = {t.name: t for t in (await client.list_tools()).tools}
    assert "entire chat history" in listed["reset_chat"].description
