"""The one error type tools raise, and its JSON form."""

from __future__ import annotations

from typing import Any


class ToolFailure(Exception):
    """An expected failure that a tool reports as {"error": {"code", "message", ...}}."""

    def __init__(self, code: str, message: str, **extra: Any) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.extra = extra

    def to_dict(self) -> dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message, **self.extra}}
