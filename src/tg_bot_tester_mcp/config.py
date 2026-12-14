"""Settings from environment variables, plus the TG_* keys of a .env file in the working directory."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values

from .errors import ToolFailure

APP_DIR_NAME = "tg-bot-tester-mcp"
DEFAULT_TIMEOUT = 10.0
USERNAME_RE = re.compile(r"^[a-z0-9_]{5,32}$")
TRUE_VALUES = {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Config:
    api_id: int
    api_hash: str
    session_path: Path
    allowed_bots: frozenset[str]
    default_timeout: float
    test_dc: bool
    upload_dirs: tuple[Path, ...]


def default_session_path(env: Mapping[str, str]) -> Path:
    base = env.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / APP_DIR_NAME / "tester.session"


def _read_env(cwd: Path) -> dict[str, str]:
    """Real environment over the TG_* keys of ./.env; os.environ itself is never modified."""
    merged: dict[str, str] = {}
    dotenv_file = cwd / ".env"
    if dotenv_file.is_file():
        for key, value in dotenv_values(dotenv_file).items():
            if key.startswith("TG_") and value is not None:
                merged[key] = value
    merged.update(os.environ)
    return merged


def _require(env: Mapping[str, str], name: str, hint: str) -> str:
    value = (env.get(name) or "").strip()
    if not value:
        raise ToolFailure("config_error", f"{name} is not set. {hint}")
    return value


def load_config(
    env: Mapping[str, str] | None = None,
    *,
    require_bots: bool = True,
    cwd: Path | None = None,
) -> Config:
    cwd = (cwd or Path.cwd()).resolve()
    if env is None:
        env = _read_env(cwd)

    api_hint = "Get your own API ID and hash at https://my.telegram.org (API development tools)."
    raw_id = _require(env, "TG_API_ID", api_hint)
    try:
        api_id = int(raw_id)
    except ValueError:
        raise ToolFailure("config_error", "TG_API_ID must be a number.") from None
    api_hash = _require(env, "TG_API_HASH", api_hint)

    allowed: set[str] = set()
    raw_bots = (env.get("TG_ALLOWED_BOTS") or "").strip()
    if require_bots and not raw_bots:
        raise ToolFailure(
            "config_error",
            "TG_ALLOWED_BOTS is not set. List the bot usernames the server may talk to, e.g. @my_test_bot.",
        )
    for item in raw_bots.split(","):
        if not item.strip():
            continue
        name = item.strip().lstrip("@").lower()
        if not USERNAME_RE.match(name):
            raise ToolFailure(
                "config_error",
                f"TG_ALLOWED_BOTS has an invalid entry {item.strip()!r}: "
                "each entry must be a Telegram username such as @my_test_bot (no wildcards).",
            )
        allowed.add(name)

    raw_session = (env.get("TG_SESSION_PATH") or "").strip()
    session_path = Path(raw_session).expanduser() if raw_session else default_session_path(env)
    if not session_path.is_absolute():
        session_path = cwd / session_path
    if session_path.suffix != ".session":
        session_path = session_path.with_name(session_path.name + ".session")

    raw_timeout = (env.get("TG_DEFAULT_TIMEOUT") or "").strip()
    try:
        default_timeout = float(raw_timeout) if raw_timeout else DEFAULT_TIMEOUT
    except ValueError:
        raise ToolFailure("config_error", "TG_DEFAULT_TIMEOUT must be a number of seconds.") from None

    test_dc = (env.get("TG_TEST_DC") or "").strip().lower() in TRUE_VALUES

    upload_dirs = tuple(
        (cwd / Path(part.strip()).expanduser()).resolve()
        for part in (env.get("TG_UPLOAD_DIRS") or "").split(",")
        if part.strip()
    )

    return Config(
        api_id=api_id,
        api_hash=api_hash,
        session_path=session_path,
        allowed_bots=frozenset(allowed),
        default_timeout=default_timeout,
        test_dc=test_dc,
        upload_dirs=upload_dirs,
    )
