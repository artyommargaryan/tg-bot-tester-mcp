import asyncio
import time

import pytest
from telethon import errors
from telethon.tl import functions, types

from tests.factories import (
    DEFAULT_DATE,
    callback,
    inline_markup,
    keyboard_markup,
    make_message,
    reply_button,
    url_button,
)
from tg_bot_tester_mcp import tools
from tg_bot_tester_mcp.buttons import find_button, latest_with_buttons
from tg_bot_tester_mcp.errors import ToolFailure

PLAN = inline_markup([callback("Free", b"free"), url_button("Docs", "https://example.com/docs")])


def failure(fn) -> ToolFailure:
    with pytest.raises(ToolFailure) as e:
        fn()
    return e.value


def test_find_by_label_exact_then_loose():
    msg = make_message(1, "x", reply_markup=PLAN)
    button, row, col = find_button(msg, " free ", None, None)
    assert button.text == "Free" and (row, col) == (0, 0)


def test_exact_label_wins_over_loose_match():
    msg = make_message(1, "x", reply_markup=inline_markup([callback("free", b"a"), callback("Free", b"b")]))
    assert find_button(msg, "Free", None, None)[0].type.data == b"b"


def test_find_by_row_col_zero_based():
    button, row, col = find_button(make_message(1, "x", reply_markup=PLAN), None, 0, 1)
    assert button.text == "Docs" and (row, col) == (0, 1)


def test_out_of_range_lists_labels():
    err = failure(lambda: find_button(make_message(1, "x", reply_markup=PLAN), None, 5, 0))
    assert err.code == "button_not_found" and err.extra["available"] == ["Free", "Docs"]


def test_missing_label_lists_labels():
    err = failure(lambda: find_button(make_message(1, "x", reply_markup=PLAN), "Pro", None, None))
    assert err.code == "button_not_found" and err.extra["available"] == ["Free", "Docs"]


@pytest.mark.parametrize("label, row, col", [(None, None, None), ("Free", 0, 0), (None, 0, None), (None, None, 1)])
def test_needs_exactly_one_way(label, row, col):
    err = failure(lambda: find_button(make_message(1, "x", reply_markup=PLAN), label, row, col))
    assert err.code == "invalid_argument"


def test_latest_with_buttons_picks_newest_incoming():
    old = make_message(1, "old", reply_markup=PLAN)
    new = make_message(2, "new", reply_markup=PLAN)
    plain = make_message(3, "plain")
    mine = make_message(4, "mine", out=True, reply_markup=PLAN)
    hide = make_message(5, "bye", reply_markup=types.ReplyKeyboardHide())
    assert latest_with_buttons([hide, mine, plain, new, old]) is new
    assert latest_with_buttons([plain]) is None


async def test_callback_reports_toast_and_edit(tg, fake):
    msg = fake.add_history("Save it?", reply_markup=inline_markup([callback("Save", b"save")]))

    async def answer(request):
        await fake.emit_edit(make_message(msg.id, "Saved ✓", edit_date=DEFAULT_DATE))
        return types.messages.BotCallbackAnswer(cache_time=0, message="Saved")

    fake.on_request(functions.messages.GetBotCallbackAnswerRequest, answer)
    res = await tools.click_button(tg, "@demo_bot", label="Save", timeout=1)
    assert res["clicked"] is True and res["message_id"] == msg.id
    assert res["button"] == {"text": "Save", "type": "callback", "row": 0, "col": 0}
    assert res["callback_answer"] == {"text": "Saved", "alert": False, "url": None}
    assert [e["text"] for e in res["edited"]] == ["Saved ✓"] and res["replies"] == []
    assert res["timed_out"] is False
    request = fake.requests[-1]
    assert request.data == b"save" and request.msg_id == msg.id and request.peer is fake.bot


async def test_callback_new_message_is_a_reply(tg, fake):
    fake.add_history("Pick", reply_markup=inline_markup([callback("Next", b"next")]))

    async def answer(request):
        await fake.emit_new(fake.add_history("Page 2"))
        return types.messages.BotCallbackAnswer(cache_time=0)

    fake.on_request(functions.messages.GetBotCallbackAnswerRequest, answer)
    res = await tools.click_button(tg, "@demo_bot", row=0, col=0, timeout=1)
    assert [r["text"] for r in res["replies"]] == ["Page 2"] and res["callback_answer"] == {
        "text": None, "alert": False, "url": None}


async def test_callback_without_answer(tg, fake):
    fake.add_history("Pick", reply_markup=inline_markup([callback("Slow", b"slow")]))

    def no_answer(request):
        raise errors.BotResponseTimeoutError(request=request)

    fake.on_request(functions.messages.GetBotCallbackAnswerRequest, no_answer)
    res = await tools.click_button(tg, "@demo_bot", label="Slow", timeout=0.1)
    assert res["clicked"] is True and res["callback_answer"] is None and res["timed_out"] is True


async def test_reply_keyboard_sends_label(tg, fake):
    fake.add_history("Menu", reply_markup=keyboard_markup([reply_button("Settings")]))
    fake.script("Settings", make_message(0, "Your settings"))
    res = await tools.click_button(tg, "@demo_bot", label="Settings", timeout=1)
    assert fake.sent[-1][0] == "Settings" and res["clicked"] is True
    assert res["sent_id"] is not None and [r["text"] for r in res["replies"]] == ["Your settings"]


async def test_url_button_not_opened(tg, fake):
    fake.add_history("x", reply_markup=PLAN)
    res = await tools.click_button(tg, "@demo_bot", label="Docs")
    assert res["clicked"] is False and res["url"] == "https://example.com/docs"
    assert fake.sent == [] and fake.requests == []


async def test_switch_inline_returns_query(tg, fake):
    button = types.KeyboardInlineButton("Share", types.InlineButtonTypeSwitchInline("promo"))
    fake.add_history("x", reply_markup=inline_markup([button]))
    res = await tools.click_button(tg, "@demo_bot", label="Share")
    assert res["clicked"] is False and res["query"] == "promo" and fake.sent == []


@pytest.mark.parametrize("kind", [types.ButtonTypeRequestPhone(), types.ButtonTypeRequestGeoLocation()])
async def test_contact_and_location_buttons_refused(tg, fake, kind):
    fake.add_history("Share?", reply_markup=keyboard_markup([reply_button("Share", kind)]))
    with pytest.raises(ToolFailure) as e:
        await tools.click_button(tg, "@demo_bot", label="Share")
    assert e.value.code == "button_not_supported" and fake.sent == [] and fake.requests == []


async def test_explicit_message_id(tg, fake):
    first = fake.add_history("first", reply_markup=inline_markup([callback("A", b"a")]))
    fake.add_history("second", reply_markup=inline_markup([callback("B", b"b")]))
    res = await tools.click_button(tg, "@demo_bot", label="A", message_id=first.id, wait=False)
    assert res["message_id"] == first.id and fake.requests[-1].data == b"a"


async def test_unknown_message_id(tg, fake):
    with pytest.raises(ToolFailure) as e:
        await tools.click_button(tg, "@demo_bot", label="A", message_id=999)
    assert e.value.code == "message_not_found"


async def test_no_message_with_buttons(tg, fake):
    fake.add_history("plain")
    with pytest.raises(ToolFailure) as e:
        await tools.click_button(tg, "@demo_bot", label="A")
    assert e.value.code == "button_not_found"


async def test_password_protected_callback_refused(tg, fake):
    button = types.KeyboardInlineButton("Transfer", types.InlineButtonTypeCallback(b"t", requires_password=True))
    fake.add_history("x", reply_markup=inline_markup([button]))
    with pytest.raises(ToolFailure) as e:
        await tools.click_button(tg, "@demo_bot", label="Transfer")
    assert e.value.code == "button_not_supported" and fake.requests == []


async def test_reply_keyboard_press_reports_edits(tg, fake):
    status = fake.add_history("Status: off")
    fake.add_history("Menu", reply_markup=keyboard_markup([reply_button("Toggle")]))

    async def edit_later():
        await asyncio.sleep(0.05)
        await fake.emit_edit(make_message(status.id, "Status: on", edit_date=DEFAULT_DATE))

    asyncio.ensure_future(edit_later())
    res = await tools.click_button(tg, "@demo_bot", label="Toggle", timeout=1)
    assert [e["text"] for e in res["edited"]] == ["Status: on"] and res["timed_out"] is False


async def test_toast_only_callback_returns_quickly(tg, fake):
    fake.add_history("Plan", reply_markup=inline_markup([callback("Free", b"free")]))
    fake.on_request(functions.messages.GetBotCallbackAnswerRequest,
                    lambda r: types.messages.BotCallbackAnswer(cache_time=0, message="Already selected"))
    start = time.monotonic()
    res = await tools.click_button(tg, "@demo_bot", label="Free", timeout=2)
    assert res["callback_answer"]["text"] == "Already selected" and res["timed_out"] is False
    assert time.monotonic() - start < 0.5


async def test_slow_callback_answer_bounded_by_timeout(tg, fake):
    fake.add_history("Plan", reply_markup=inline_markup([callback("Free", b"free")]))

    async def slow(request):
        await asyncio.sleep(2)
        return types.messages.BotCallbackAnswer(cache_time=0, message="late")

    fake.on_request(functions.messages.GetBotCallbackAnswerRequest, slow)
    start = time.monotonic()
    res = await tools.click_button(tg, "@demo_bot", label="Free", timeout=0.2)
    assert res["callback_answer"] is None and res["timed_out"] is True
    assert time.monotonic() - start < 0.6
