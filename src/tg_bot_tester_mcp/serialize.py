"""Telethon Message -> the plain dict every tool returns."""

from __future__ import annotations

import re
from datetime import UTC
from typing import Any

from telethon.extensions import markdown
from telethon.tl import types

MAX_TEXT_LEN = 4000

# Inline (KeyboardInlineButton.type) and reply-keyboard (KeyboardButton.type) button kinds.
_TYPES: list[tuple[type, str, str | None]] = [
    (types.InlineButtonTypeCallback, "callback", None),
    (types.InlineButtonTypeUrl, "url", "url"),
    (types.InlineButtonTypeUrlAuth, "url", "url"),
    (types.InlineButtonTypeSwitchInline, "switch_inline", "query"),
    (types.InlineButtonTypeWebView, "web_app", "url"),
    (types.ButtonTypeDefault, "reply", None),
    (types.ButtonTypeRequestPhone, "request_contact", None),
    (types.ButtonTypeRequestGeoLocation, "request_location", None),
    (types.ButtonTypeSimpleWebView, "web_app", "url"),
]


def _kind(button: Any) -> tuple[str, str | None]:
    for cls, name, attr in _TYPES:
        if isinstance(button.type, cls):
            return name, attr
    return "other", None


def button_type(button: Any) -> str:
    return _kind(button)[0]


def button_rows(markup: Any) -> list[list[Any]]:
    """The raw buttons of a message's markup, or [] for none, hide or force-reply."""
    if isinstance(markup, (types.ReplyInlineMarkup, types.ReplyKeyboardMarkup)):
        return [list(row.buttons) for row in markup.rows]
    return []


def serialize_buttons(markup: Any) -> list[list[dict[str, Any]]]:
    rows = []
    for row in button_rows(markup):
        out_row = []
        for button in row:
            name, attr = _kind(button)
            item: dict[str, Any] = {"text": button.text, "type": name}
            if attr:
                item[attr] = getattr(button.type, attr)
            out_row.append(item)
        rows.append(out_row)
    return rows


def _media_type(msg: Any) -> str | None:
    media = getattr(msg, "media", None)
    if media is None or isinstance(media, (types.MessageMediaEmpty, types.MessageMediaWebPage)):
        return None
    checks = [
        ("photo", msg.photo), ("sticker", msg.sticker), ("video_note", msg.video_note),
        ("animation", msg.gif), ("video", msg.video), ("voice", msg.voice), ("audio", msg.audio),
        ("document", msg.document), ("venue", msg.venue), ("location", msg.geo),
        ("contact", msg.contact), ("poll", msg.poll), ("dice", msg.dice), ("game", msg.game),
        ("invoice", msg.invoice),
    ]
    for name, value in checks:
        if value:
            return name
    return "other"


def _media(msg: Any) -> dict[str, Any] | None:
    kind = _media_type(msg)
    if kind is None:
        return None
    file = msg.file
    return {
        "type": kind,
        "file_name": file.name if file else None,
        "mime_type": file.mime_type if file else None,
        "size": file.size if file else None,
    }


def serialize_message(msg: Any) -> dict[str, Any]:
    text = markdown.unparse(getattr(msg, "message", None) or "", getattr(msg, "entities", None) or [])
    out: dict[str, Any] = {
        "id": msg.id,
        "date": msg.date.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ") if msg.date else None,
        "from_bot": not msg.out,
        "text": text[:MAX_TEXT_LEN],
        "buttons": serialize_buttons(getattr(msg, "reply_markup", None)),
        "reply_keyboard": isinstance(getattr(msg, "reply_markup", None), types.ReplyKeyboardMarkup),
        "media": _media(msg),
        "edited": getattr(msg, "edit_date", None) is not None,
        "reply_to_id": msg.reply_to_msg_id,
    }
    if len(text) > MAX_TEXT_LEN:
        out["truncated"] = True
    if isinstance(msg, types.MessageService):  # e.g. "pinned a message"; never a reply
        action = type(msg.action).__name__.removeprefix("MessageAction")
        out["service"] = re.sub(r"(?<!^)(?=[A-Z])", "_", action).lower()
    return out
