import os
import stat
import sys

import pytest

from tg_bot_tester_mcp import cli
from tg_bot_tester_mcp.login import secure_session_file

# Windows has no Unix permission bits: chmod and umask only toggle read-only there, so the
# session and lock files rely on the user profile's own access rules instead.
needs_permission_bits = pytest.mark.skipif(sys.platform == "win32", reason="no Unix permission bits on Windows")


@needs_permission_bits
def test_secure_session_file_owner_only(tmp_path):
    session = tmp_path / "tester.session"
    session.write_bytes(b"")
    os.chmod(session, 0o644)
    secure_session_file(session)
    assert stat.S_IMODE(session.stat().st_mode) == 0o600


def test_no_args_runs_server(monkeypatch):
    calls = []
    monkeypatch.setattr("tg_bot_tester_mcp.server.main", lambda: calls.append("server"))
    monkeypatch.setattr("tg_bot_tester_mcp.login.run_login", lambda: calls.append("login"))
    cli.main([])
    assert calls == ["server"]


def test_login_subcommand(monkeypatch):
    calls = []
    monkeypatch.setattr("tg_bot_tester_mcp.server.main", lambda: calls.append("server"))
    monkeypatch.setattr("tg_bot_tester_mcp.login.run_login", lambda: calls.append("login"))
    cli.main(["login"])
    assert calls == ["login"]


def test_version(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["--version"])
    assert e.value.code == 0 and capsys.readouterr().out == "tg-bot-tester-mcp 0.1.0\n"


def test_login_without_api_id_exits_2(monkeypatch, capsys, tmp_path):
    monkeypatch.chdir(tmp_path)
    for key in list(os.environ):
        if key.startswith("TG_"):
            monkeypatch.delenv(key)
    with pytest.raises(SystemExit) as e:
        cli.main(["login"])
    assert e.value.code == 2 and "TG_API_ID" in capsys.readouterr().err


class FakeLoginClient:
    """Stands in for TelegramClient in login: creating it creates the session file, like SQLite does."""

    def __init__(self, cfg, *, bot: bool = False):
        cfg.session_path.write_bytes(b"")
        self.created_mode = stat.S_IMODE(cfg.session_path.stat().st_mode)
        self.bot = bot
        self.logged_out = False

    async def start(self, phone=None):
        return self

    async def get_me(self):
        from telethon.tl import types

        return types.User(id=42, first_name="Tester", bot=self.bot)

    async def log_out(self):
        self.logged_out = True

    async def disconnect(self):
        pass


@pytest.fixture
def login_cfg(cfg, tmp_path):
    import dataclasses

    return dataclasses.replace(cfg, session_path=tmp_path / "login" / "tester.session")


@needs_permission_bits
async def test_login_session_file_is_owner_only_from_the_start(login_cfg, monkeypatch):
    from tg_bot_tester_mcp import login

    made = []
    monkeypatch.setattr(login, "make_client", lambda c: made.append(FakeLoginClient(c)) or made[-1])
    await login._login(login_cfg)
    assert made[0].created_mode == 0o600


async def test_login_refuses_bot_accounts(login_cfg, monkeypatch):
    from tg_bot_tester_mcp import login
    from tg_bot_tester_mcp.errors import ToolFailure

    made = []
    monkeypatch.setattr(login, "make_client", lambda c: made.append(FakeLoginClient(c, bot=True)) or made[-1])
    with pytest.raises(ToolFailure) as e:
        await login._login(login_cfg)
    assert "bot" in e.value.message and made[0].logged_out is True


async def test_login_refused_while_a_server_uses_the_session(login_cfg, fake, monkeypatch):
    from tg_bot_tester_mcp import login
    from tg_bot_tester_mcp.client import TelegramSession
    from tg_bot_tester_mcp.errors import ToolFailure

    login_cfg.session_path.parent.mkdir()
    login_cfg.session_path.write_bytes(b"")
    await TelegramSession(login_cfg, client_factory=lambda c: fake).get_client()
    monkeypatch.setattr(login, "make_client", lambda c: FakeLoginClient(c))
    with pytest.raises(ToolFailure) as e:
        await login._login(login_cfg)
    assert e.value.code == "session_in_use"
