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


def _rich_text(t: Any) -> str:
    """A RichText tree (TextPlain, TextBold, TextConcat, ...) as plain text, without formatting."""
    if t is None or isinstance(t, (types.TextEmpty, types.TextImage)):
        return ""
    if isinstance(t, str):
        return t
    if isinstance(t, types.TextPlain):
        return t.text
    if isinstance(t, types.TextConcat):
        return "".join(_rich_text(part) for part in t.texts)
    if isinstance(t, types.TextCustomEmoji):
        return t.alt
    if isinstance(t, types.TextMath):
        return t.source
    return _rich_text(getattr(t, "text", None))  # bold, italic, url, mention, ...: the text inside


def _item_lines(item: Any, prefix: str) -> list[str]:
    if getattr(item, "checkbox", None):
        prefix += "[x] " if item.checked else "[ ] "
    if hasattr(item, "blocks"):
        lines = [line for block in item.blocks for line in _block_lines(block)] or [""]
    else:
        lines = [_rich_text(item.text)]
    return [prefix + lines[0]] + ["  " + line for line in lines[1:]]


def _block_lines(block: Any) -> list[str]:
    """One page block of a rich message as lines of plain text."""
    if isinstance(block, types.PageBlockList):
        return [line for item in block.items for line in _item_lines(item, "- ")]
    if isinstance(block, types.PageBlockOrderedList):
        lines: list[str] = []
        for i, item in enumerate(block.items):
            num = item.num or str(item.value if item.value is not None else (block.start or 1) + i)
            lines += _item_lines(item, f"{num}. ")
        return lines
    if isinstance(block, types.PageBlockTable):
        rows = [" | ".join(_rich_text(cell.text) for cell in row.cells).rstrip() for row in block.rows]
        return [_rich_text(block.title), *rows]
    if isinstance(block, types.PageBlockButtonRow):
        return [" ".join(f"[{_rich_text(button.text)}]" for button in block.buttons)]
    if isinstance(block, types.PageBlockCover):
        return _block_lines(block.cover)
    if isinstance(block, types.PageBlockMath):
        return [block.source]
    if isinstance(block, types.PageBlockAuthorDate):
        return [_rich_text(block.author)]
    # Paragraphs, headings, quotes, details, collages, media: title, text, child blocks, caption.
    lines = [_rich_text(getattr(block, name)) for name in ("title", "text") if getattr(block, name, None) is not None]
    for name in ("blocks", "items"):
        for child in getattr(block, name, None) or []:
            lines += _block_lines(child)
    caption = getattr(block, "caption", None)
    if isinstance(caption, types.PageCaption):
        lines += [_rich_text(caption.text), _rich_text(caption.credit)]
    elif caption is not None:
        lines.append(_rich_text(caption))
    return lines


def rich_message_text(rich: Any) -> str:
    """A Bot API rich message (page blocks) as plain text: one line per block, table cells joined
    by " | ", list items as "- item" or "1. item", inline formatting dropped."""
    lines = [line for block in rich.blocks for line in _block_lines(block)]
    return "\n".join(line for line in lines if line.strip())


def plain_text(msg: Any) -> str:
    """The message's text without formatting markers: what assert_reply's contains and regex see."""
    rich = getattr(msg, "rich_message", None)
    if rich is not None:
        return rich_message_text(rich)
    return getattr(msg, "message", None) or ""


def serialize_message(msg: Any) -> dict[str, Any]:
    rich = getattr(msg, "rich_message", None)
    if rich is not None:  # sendRichMessage: the content is in blocks, the plain text is empty
        text = rich_message_text(rich)
    else:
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
    if rich is not None:
        out["rich"] = True
    if isinstance(msg, types.MessageService):  # e.g. "pinned a message"; never a reply
        action = type(msg.action).__name__.removeprefix("MessageAction")
        out["service"] = re.sub(r"(?<!^)(?=[A-Z])", "_", action).lower()
    return out
