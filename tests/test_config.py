import os
from pathlib import Path

import pytest

from tg_bot_tester_mcp.config import load_config
from tg_bot_tester_mcp.errors import ToolFailure

BASE = {"TG_API_ID": "123", "TG_API_HASH": "abc", "TG_ALLOWED_BOTS": "@My_Bot, other_bot"}


def test_reads_required_and_defaults(tmp_path):
    cfg = load_config(BASE, cwd=tmp_path)
    assert cfg.api_id == 123 and cfg.api_hash == "abc"
    assert cfg.allowed_bots == frozenset({"my_bot", "other_bot"})
    assert cfg.session_path == Path.home() / ".config" / "tg-bot-tester-mcp" / "tester.session"
    assert cfg.default_timeout == 10.0 and cfg.test_dc is False and cfg.upload_dirs == ()


def test_missing_hash_is_config_error_without_values(tmp_path):
    with pytest.raises(ToolFailure) as e:
        load_config({"TG_API_ID": "123", "TG_ALLOWED_BOTS": "@demo_bot"}, cwd=tmp_path)
    assert e.value.code == "config_error"
    assert "TG_API_HASH" in e.value.message and "123" not in e.value.message


def test_non_numeric_api_id_is_config_error(tmp_path):
    with pytest.raises(ToolFailure) as e:
        load_config({**BASE, "TG_API_ID": "abc"}, cwd=tmp_path)
    assert e.value.code == "config_error" and "TG_API_ID" in e.value.message


def test_missing_bots_is_config_error(tmp_path):
    env = {k: v for k, v in BASE.items() if k != "TG_ALLOWED_BOTS"}
    with pytest.raises(ToolFailure) as e:
        load_config(env, cwd=tmp_path)
    assert e.value.code == "config_error" and "TG_ALLOWED_BOTS" in e.value.message


def test_bots_optional_for_login(tmp_path):
    env = {k: v for k, v in BASE.items() if k != "TG_ALLOWED_BOTS"}
    cfg = load_config(env, require_bots=False, cwd=tmp_path)
    assert cfg.allowed_bots == frozenset()


@pytest.mark.parametrize("bots", ["*", "@a", "bad name", "@demo_bot, *"])
def test_wildcard_or_bad_bot_name_is_config_error(tmp_path, bots):
    with pytest.raises(ToolFailure) as e:
        load_config({**BASE, "TG_ALLOWED_BOTS": bots}, cwd=tmp_path)
    assert e.value.code == "config_error"


def test_session_suffix_added(tmp_path):
    cfg = load_config({**BASE, "TG_SESSION_PATH": str(tmp_path / "x" / "me")}, cwd=tmp_path / "elsewhere")
    assert cfg.session_path == tmp_path / "x" / "me.session"


def test_relative_session_path_resolved_against_cwd(tmp_path):
    cfg = load_config({**BASE, "TG_SESSION_PATH": "s/me.session"}, cwd=tmp_path)
    assert cfg.session_path == tmp_path / "s" / "me.session"


def test_session_default_follows_xdg(tmp_path):
    cfg = load_config({**BASE, "XDG_CONFIG_HOME": str(tmp_path / "c")}, cwd=tmp_path / "elsewhere")
    assert cfg.session_path == tmp_path / "c" / "tg-bot-tester-mcp" / "tester.session"


@pytest.mark.parametrize("value, expected", [("true", True), ("1", True), ("yes", True), ("false", False), ("", False)])
def test_test_dc_values(tmp_path, value, expected):
    assert load_config({**BASE, "TG_TEST_DC": value}, cwd=tmp_path).test_dc is expected


def test_default_timeout_read(tmp_path):
    assert load_config({**BASE, "TG_DEFAULT_TIMEOUT": "25"}, cwd=tmp_path).default_timeout == 25.0


def test_bad_default_timeout_is_config_error(tmp_path):
    with pytest.raises(ToolFailure) as e:
        load_config({**BASE, "TG_DEFAULT_TIMEOUT": "soon"}, cwd=tmp_path)
    assert e.value.code == "config_error"


def test_upload_dirs_resolved(tmp_path):
    cfg = load_config({**BASE, "TG_UPLOAD_DIRS": "a, b"}, cwd=tmp_path)
    assert cfg.upload_dirs == ((tmp_path / "a").resolve(), (tmp_path / "b").resolve())


def test_dotenv_only_tg_keys_and_env_wins(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text(
        "TG_API_ID=1\nTG_API_HASH=h\nTG_ALLOWED_BOTS=@demo_bot\nBOT_TOKEN=secret\n"
    )
    for key in list(os.environ):
        if key.startswith("TG_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("TG_API_ID", "2")
    monkeypatch.delenv("BOT_TOKEN", raising=False)
    cfg = load_config(cwd=tmp_path)
    assert cfg.api_id == 2 and cfg.api_hash == "h"
    assert cfg.allowed_bots == frozenset({"demo_bot"})
    assert "BOT_TOKEN" not in os.environ
