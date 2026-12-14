"""Input checks shared by the tools: allow-list, timeouts, ranges and upload paths."""

from __future__ import annotations

from pathlib import Path

from .config import Config
from .errors import ToolFailure

MAX_TIMEOUT = 60.0
SECRET_SUFFIXES = (".session", ".session-journal")


def normalize_username(name: str) -> str:
    return name.strip().lstrip("@").lower()


def check_allowed(bot: str, cfg: Config) -> str:
    name = normalize_username(bot)
    if name not in cfg.allowed_bots:
        allowed = ", ".join(f"@{b}" for b in sorted(cfg.allowed_bots)) or "none"
        raise ToolFailure(
            "bot_not_allowed",
            f"{bot!r} is not in TG_ALLOWED_BOTS. Allowed bots: {allowed}.",
        )
    return name


def clamp_timeout(timeout: float | None, default: float) -> float:
    value = default if timeout is None else timeout
    return max(0.0, min(float(value), MAX_TIMEOUT))


def check_range(name: str, value: int, low: int, high: int) -> int:
    if not low <= value <= high:
        raise ToolFailure("invalid_argument", f"{name} must be between {low} and {high}, got {value}.")
    return value


def _is_secret(path: Path, cfg: Config) -> bool:
    name = path.name
    return name == ".env" or name.endswith(SECRET_SUFFIXES) or path == cfg.session_path.resolve()


def resolve_upload_path(path: str, cfg: Config, cwd: Path) -> Path:
    candidate = Path(path).expanduser()
    if not candidate.is_absolute():
        candidate = cwd / candidate
    if _is_secret(candidate, cfg):
        raise ToolFailure("file_not_allowed", f"{path!r} looks like a secret (.env or a session file) and is never uploaded.")
    resolved = candidate.resolve()
    if _is_secret(resolved, cfg):
        raise ToolFailure("file_not_allowed", f"{path!r} points at a secret (.env or a session file) and is never uploaded.")
    roots = (cwd.resolve(), *cfg.upload_dirs)
    if not any(resolved.is_relative_to(root) for root in roots):
        allowed = ", ".join(str(r) for r in roots)
        raise ToolFailure(
            "file_not_allowed",
            f"{path!r} is outside the allowed folders ({allowed}). Add its folder to TG_UPLOAD_DIRS.",
        )
    if not resolved.is_file():
        raise ToolFailure("file_not_found", f"{path!r} is not an existing file.")
    return resolved
