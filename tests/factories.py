"""Builders for real Telethon TL objects, so tests run without a client or network."""

from __future__ import annotations

from datetime import UTC, datetime

from telethon.tl import types

BOT_ID = 777
DEFAULT_DATE = datetime(2026, 12, 14, 10, 15, 2, tzinfo=UTC)


def make_message(
    id: int,
    text: str = "",
    *,
    out: bool = False,
    entities=None,
    reply_markup=None,
    media=None,
    edit_date=None,
    reply_to: int | None = None,
    date: datetime = DEFAULT_DATE,
    rich_message=None,
) -> types.Message:
    return types.Message(
        id=id,
        peer_id=types.PeerUser(BOT_ID),
        date=date,
        message=text,
        out=out,
        entities=entities,
        reply_markup=reply_markup,
        media=media,
        edit_date=edit_date,
        reply_to=types.MessageReplyHeader(reply_to_msg_id=reply_to) if reply_to else None,
        rich_message=rich_message,
    )


def callback(text: str, data: bytes) -> types.KeyboardInlineButton:
    return types.KeyboardInlineButton(text, types.InlineButtonTypeCallback(data))


def url_button(text: str, url: str) -> types.KeyboardInlineButton:
    return types.KeyboardInlineButton(text, types.InlineButtonTypeUrl(url))


def reply_button(text: str, kind=None) -> types.KeyboardButton:
    return types.KeyboardButton(text, kind or types.ButtonTypeDefault())


def inline_markup(*rows) -> types.ReplyInlineMarkup:
    return types.ReplyInlineMarkup([types.KeyboardInlineButtonRow(list(r)) for r in rows])


def keyboard_markup(*rows) -> types.ReplyKeyboardMarkup:
    return types.ReplyKeyboardMarkup([types.KeyboardButtonRow(list(r)) for r in rows])


def photo_media(size: int = 48213) -> types.MessageMediaPhoto:
    photo = types.Photo(
        id=1, access_hash=2, file_reference=b"", date=DEFAULT_DATE,
        sizes=[types.PhotoSize("x", 800, 600, size)], dc_id=2,
    )
    return types.MessageMediaPhoto(photo=photo)


def document_media(file_name: str, mime_type: str, size: int, extra_attributes=()) -> types.MessageMediaDocument:
    doc = types.Document(
        id=3, access_hash=4, file_reference=b"", date=DEFAULT_DATE, mime_type=mime_type,
        size=size, dc_id=2, attributes=[types.DocumentAttributeFilename(file_name), *extra_attributes],
    )
    return types.MessageMediaDocument(document=doc)


def plain(text: str) -> types.TextPlain:
    return types.TextPlain(text)


def rich(*blocks) -> types.RichMessage:
    """A Bot API rich message (sendRichMessage) as a user client receives it: page blocks."""
    return types.RichMessage(blocks=list(blocks), photos=[], documents=[])
