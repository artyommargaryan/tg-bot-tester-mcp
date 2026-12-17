"""Finding the button to press on a message."""

from __future__ import annotations

from typing import Any

from .errors import ToolFailure
from .serialize import button_rows


def button_labels(msg: Any) -> list[str]:
    return [b.text for row in button_rows(msg.reply_markup) for b in row]


def latest_with_buttons(messages: list[Any]) -> Any | None:
    """The newest incoming message that carries an inline keyboard or a reply keyboard."""
    for msg in sorted(messages, key=lambda m: m.id, reverse=True):
        if not msg.out and button_rows(msg.reply_markup):
            return msg
    return None


def find_button(msg: Any, label: str | None, row: int | None, col: int | None) -> tuple[Any, int, int]:
    by_position = row is not None or col is not None
    if (label is None) == (not by_position) or (by_position and (row is None or col is None)):
        raise ToolFailure("invalid_argument", "Give either `label`, or both `row` and `col` (0-based).")
    rows = button_rows(msg.reply_markup)
    not_found = ToolFailure(
        "button_not_found",
        f"No such button on message {msg.id}.",
        available=button_labels(msg),
    )
    if label is not None:
        loose = label.strip().casefold()
        for match in (lambda t: t == label, lambda t: t.strip().casefold() == loose):
            for r, buttons in enumerate(rows):
                for c, button in enumerate(buttons):
                    if match(button.text):
                        return button, r, c
        raise not_found
    if 0 <= row < len(rows) and 0 <= col < len(rows[row]):
        return rows[row][col], row, col
    raise not_found
