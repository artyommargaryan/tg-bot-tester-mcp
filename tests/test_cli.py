import os
import stat

import pytest

from tg_bot_tester_mcp import cli
from tg_bot_tester_mcp.login import secure_session_file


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
