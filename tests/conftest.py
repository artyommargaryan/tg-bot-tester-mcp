from pathlib import Path

import pytest

from tests.fakes import FakeClient
from tg_bot_tester_mcp.client import TelegramSession
from tg_bot_tester_mcp.config import Config


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    session = tmp_path / "home" / "tester.session"
    session.parent.mkdir()
    session.write_bytes(b"")
    return Config(
        api_id=1,
        api_hash="x",
        session_path=session,
        allowed_bots=frozenset({"demo_bot"}),
        default_timeout=10.0,
        test_dc=False,
        upload_dirs=(),
    )


@pytest.fixture
def fake() -> FakeClient:
    return FakeClient()


class CountingFactory:
    def __init__(self, fake: FakeClient) -> None:
        self.fake = fake
        self.calls = 0

    def __call__(self, cfg: Config) -> FakeClient:
        self.calls += 1
        return self.fake


@pytest.fixture
def factory(fake: FakeClient) -> CountingFactory:
    return CountingFactory(fake)


@pytest.fixture
def tg(cfg: Config, factory: CountingFactory) -> TelegramSession:
    return TelegramSession(cfg, client_factory=factory, send_interval=0, quiet=0.05)
