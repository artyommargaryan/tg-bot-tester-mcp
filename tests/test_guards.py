import os
from pathlib import Path

import pytest

from tg_bot_tester_mcp.config import Config
from tg_bot_tester_mcp.errors import ToolFailure
from tg_bot_tester_mcp.guards import (
    check_allowed,
    check_range,
    clamp_timeout,
    normalize_username,
    resolve_upload_path,
)


def make_cfg(tmp_path: Path, **overrides) -> Config:
    values = dict(
        api_id=1,
        api_hash="x",
        session_path=tmp_path / "home" / "tester.session",
        allowed_bots=frozenset({"demo_bot"}),
        default_timeout=10.0,
        test_dc=False,
        upload_dirs=((tmp_path / "fixtures").resolve(),),
    )
    values.update(overrides)
    return Config(**values)


def test_spellings_normalize_to_one_name():
    assert {normalize_username(n) for n in ["@Demo_Bot", "demo_bot", " @demo_bot "]} == {"demo_bot"}


def test_listed_bot_allowed_in_any_spelling(tmp_path):
    assert check_allowed("@Demo_Bot", make_cfg(tmp_path)) == "demo_bot"


def test_unlisted_bot_refused(tmp_path):
    with pytest.raises(ToolFailure) as e:
        check_allowed("@someone", make_cfg(tmp_path))
    assert e.value.code == "bot_not_allowed" and "@demo_bot" in e.value.message


def test_timeout_clamped():
    assert clamp_timeout(None, 10) == 10 and clamp_timeout(120, 10) == 60
    assert clamp_timeout(-5, 10) == 0 and clamp_timeout(None, 90) == 60


def test_range_check():
    with pytest.raises(ToolFailure) as e:
        check_range("expect_count", 0, 1, 20)
    assert e.value.code == "invalid_argument" and "expect_count" in e.value.message
    assert check_range("expect_count", 3, 1, 20) == 3


@pytest.fixture
def dirs(tmp_path):
    cwd = tmp_path / "srv"
    fixtures = tmp_path / "fixtures"
    cwd.mkdir()
    fixtures.mkdir()
    (cwd / "a.txt").write_text("a")
    (fixtures / "pic.png").write_bytes(b"png")
    (tmp_path / "outside.txt").write_text("o")
    return cwd, fixtures


def code_of(fn) -> str:
    with pytest.raises(ToolFailure) as e:
        fn()
    return e.value.code


def test_file_in_cwd_allowed(tmp_path, dirs):
    cwd, _ = dirs
    assert resolve_upload_path("a.txt", make_cfg(tmp_path), cwd) == (cwd / "a.txt").resolve()


def test_file_in_upload_dir_allowed(tmp_path, dirs):
    cwd, fixtures = dirs
    path = str(fixtures / "pic.png")
    assert resolve_upload_path(path, make_cfg(tmp_path), cwd) == (fixtures / "pic.png").resolve()


def test_file_outside_refused(tmp_path, dirs):
    cwd, _ = dirs
    assert code_of(lambda: resolve_upload_path(str(tmp_path / "outside.txt"), make_cfg(tmp_path), cwd)) == "file_not_allowed"


def test_dotdot_escape_refused(tmp_path, dirs):
    cwd, _ = dirs
    assert code_of(lambda: resolve_upload_path("../outside.txt", make_cfg(tmp_path), cwd)) == "file_not_allowed"


def test_symlink_escape_refused(tmp_path, dirs):
    cwd, _ = dirs
    os.symlink(tmp_path / "outside.txt", cwd / "link.txt")
    assert code_of(lambda: resolve_upload_path("link.txt", make_cfg(tmp_path), cwd)) == "file_not_allowed"


@pytest.mark.parametrize("name", ["tester.session", "x.session-journal", ".env"])
def test_secrets_refused_even_inside_cwd(tmp_path, dirs, name):
    cwd, _ = dirs
    (cwd / name).write_text("secret")
    assert code_of(lambda: resolve_upload_path(name, make_cfg(tmp_path), cwd)) == "file_not_allowed"


def test_configured_session_file_refused_even_with_other_name(tmp_path, dirs):
    cwd, _ = dirs
    session = cwd / "account.dat"
    session.write_text("secret")
    cfg = make_cfg(tmp_path, session_path=session)
    assert code_of(lambda: resolve_upload_path("account.dat", cfg, cwd)) == "file_not_allowed"


def test_missing_file_and_directory(tmp_path, dirs):
    cwd, _ = dirs
    (cwd / "sub").mkdir()
    assert code_of(lambda: resolve_upload_path("nope.txt", make_cfg(tmp_path), cwd)) == "file_not_found"
    assert code_of(lambda: resolve_upload_path("sub", make_cfg(tmp_path), cwd)) == "file_not_found"


@pytest.mark.parametrize("name", [
    ".env.local", ".env.production", ".envrc", "prod.env", ".ENV", "Tester.SESSION", "x.Session-Journal",
])
def test_secret_variants_refused(tmp_path, dirs, name):
    cwd, _ = dirs
    (cwd / name).write_text("secret")
    assert code_of(lambda: resolve_upload_path(name, make_cfg(tmp_path), cwd)) == "file_not_allowed"


def test_hard_link_to_session_refused(tmp_path, dirs):
    cwd, _ = dirs
    cfg = make_cfg(tmp_path)
    cfg.session_path.parent.mkdir()
    cfg.session_path.write_text("secret")
    os.link(cfg.session_path, cwd / "innocent.dat")
    assert code_of(lambda: resolve_upload_path("innocent.dat", cfg, cwd)) == "file_not_allowed"


def test_home_as_cwd_is_not_an_upload_root(tmp_path, dirs, monkeypatch):
    cwd, fixtures = dirs
    monkeypatch.setenv("HOME", str(cwd))
    monkeypatch.setenv("USERPROFILE", str(cwd))  # what Windows uses for the home folder
    err_code = code_of(lambda: resolve_upload_path("a.txt", make_cfg(tmp_path), cwd))
    assert err_code == "file_not_allowed"
    assert resolve_upload_path(str(fixtures / "pic.png"), make_cfg(tmp_path), cwd) == (fixtures / "pic.png").resolve()


def test_filesystem_root_as_cwd_is_not_an_upload_root(tmp_path, dirs):
    _, fixtures = dirs
    assert code_of(lambda: resolve_upload_path(str(tmp_path / "outside.txt"), make_cfg(tmp_path), Path("/"))) == "file_not_allowed"
