from telethon.tl import types

import pytest

from tests.factories import (
    DEFAULT_DATE,
    callback,
    document_media,
    inline_markup,
    keyboard_markup,
    make_message,
    photo_media,
    reply_button,
    url_button,
)
from tg_bot_tester_mcp.serialize import MAX_TEXT_LEN, button_type, serialize_message


def test_plain_bot_message_shape():
    assert serialize_message(make_message(1234, "Choose a plan:")) == {
        "id": 1234, "date": "2026-12-14T10:15:02Z", "from_bot": True, "text": "Choose a plan:",
        "buttons": [], "reply_keyboard": False, "media": None, "edited": False, "reply_to_id": None,
    }


def test_outgoing_is_not_from_bot():
    assert serialize_message(make_message(1, "/start", out=True))["from_bot"] is False


def test_formatting_kept_as_markdown():
    m = make_message(1, "Hello world", entities=[types.MessageEntityBold(0, 5)])
    assert serialize_message(m)["text"] == "**Hello** world"


def test_inline_buttons_match_spec():
    m = make_message(1, "x", reply_markup=inline_markup(
        [callback("Free", b"free"), url_button("Docs", "https://example.com/docs")]))
    assert serialize_message(m)["buttons"] == [[
        {"text": "Free", "type": "callback"},
        {"text": "Docs", "type": "url", "url": "https://example.com/docs"},
    ]]


@pytest.mark.parametrize("button, expected", [
    (callback("a", b"a"), {"type": "callback"}),
    (url_button("a", "https://u"), {"type": "url", "url": "https://u"}),
    (types.KeyboardInlineButton("a", types.InlineButtonTypeUrlAuth("https://login", 1)), {"type": "url", "url": "https://login"}),
    (types.KeyboardInlineButton("a", types.InlineButtonTypeSwitchInline("q")), {"type": "switch_inline", "query": "q"}),
    (types.KeyboardInlineButton("a", types.InlineButtonTypeWebView("https://app")), {"type": "web_app", "url": "https://app"}),
    (types.KeyboardInlineButton("a", types.InlineButtonTypeBuy()), {"type": "other"}),
    (types.KeyboardInlineButton("a", types.InlineButtonTypeGame()), {"type": "other"}),
    (types.KeyboardInlineButton("a", types.InlineButtonTypeCopy("c")), {"type": "other"}),
    (reply_button("a"), {"type": "reply"}),
    (reply_button("a", types.ButtonTypeRequestPhone()), {"type": "request_contact"}),
    (reply_button("a", types.ButtonTypeRequestGeoLocation()), {"type": "request_location"}),
    (reply_button("a", types.ButtonTypeSimpleWebView("https://app")), {"type": "web_app", "url": "https://app"}),
    (reply_button("a", types.ButtonTypeRequestPoll()), {"type": "other"}),
])
def test_button_types(button, expected):
    assert button_type(button) == expected["type"]
    m = make_message(1, "x", reply_markup=inline_markup([button]))
    assert serialize_message(m)["buttons"] == [[{"text": "a", **expected}]]


def test_reply_keyboard_flag():
    out = serialize_message(make_message(1, "Menu", reply_markup=keyboard_markup([reply_button("Settings")])))
    assert out["reply_keyboard"] is True
    assert out["buttons"] == [[{"text": "Settings", "type": "reply"}]]


def test_keyboard_hide_has_no_buttons():
    out = serialize_message(make_message(1, "bye", reply_markup=types.ReplyKeyboardHide()))
    assert out["buttons"] == [] and out["reply_keyboard"] is False


def test_photo_media():
    media = serialize_message(make_message(1, media=photo_media(48213)))["media"]
    assert media == {"type": "photo", "file_name": None, "mime_type": "image/jpeg", "size": 48213}


def test_document_media():
    media = serialize_message(make_message(1, media=document_media("report.pdf", "application/pdf", 1234)))["media"]
    assert media == {"type": "document", "file_name": "report.pdf", "mime_type": "application/pdf", "size": 1234}


def test_voice_media():
    voice = document_media("v.ogg", "audio/ogg", 99, [types.DocumentAttributeAudio(duration=3, voice=True)])
    assert serialize_message(make_message(1, media=voice))["media"]["type"] == "voice"


def test_caption_is_text():
    assert serialize_message(make_message(1, "a caption", media=photo_media()))["text"] == "a caption"


def test_link_preview_is_not_media():
    m = make_message(1, "see https://x", media=types.MessageMediaWebPage(types.WebPageEmpty(id=1)))
    assert serialize_message(m)["media"] is None


def test_long_text_truncated():
    out = serialize_message(make_message(1, "a" * 5000))
    assert len(out["text"]) == MAX_TEXT_LEN == 4000 and out["truncated"] is True


def test_edited_and_reply_to():
    out = serialize_message(make_message(1, "x", edit_date=DEFAULT_DATE, reply_to=1200))
    assert out["edited"] is True and out["reply_to_id"] == 1200


def test_service_message_marked():
    from tests.factories import BOT_ID

    msg = types.MessageService(
        id=9, peer_id=types.PeerUser(BOT_ID), date=DEFAULT_DATE, action=types.MessageActionPinMessage(), out=False
    )
    out = serialize_message(msg)
    assert out["service"] == "pin_message" and out["text"] == "" and out["from_bot"] is True
