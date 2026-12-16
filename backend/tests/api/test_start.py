"""Starting the API: what stops it, and how the server is set up (SEC-05, DEC-63)."""

import asyncio
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn
from fastapi.responses import StreamingResponse
from pydantic import SecretStr, ValidationError

from app import config as app_config
from app.api import __main__ as entry
from app.config import ConfigurationError, Settings
from tests.support.api import LIVE, application, settings

PASSWORD = "not-a-real-password"  # noqa: S105 - a made-up value to look for in output
URL = SecretStr(f"postgresql+asyncpg://user:{PASSWORD}@localhost:5432/example")


class FakeEngine:
    disposed = False

    async def dispose(self) -> None:
        self.disposed = True


@pytest.fixture
def served(monkeypatch: pytest.MonkeyPatch) -> list[uvicorn.Config]:
    """What the server was started with. Nothing listens on the network."""
    configs: list[uvicorn.Config] = []

    async def serve(server: uvicorn.Server) -> None:
        configs.append(server.config)

    monkeypatch.setattr(uvicorn.Server, "serve", serve)
    return configs


def _use(monkeypatch: pytest.MonkeyPatch, **values: Any) -> None:
    monkeypatch.setattr(app_config, "load_settings", lambda: settings(**values))


def _login(monkeypatch: pytest.MonkeyPatch, problem: str | Exception | None) -> None:
    async def role_problem(_: object) -> str | None:
        if isinstance(problem, Exception):
            raise problem
        return problem

    monkeypatch.setattr("app.startup.role_problem", role_problem)


def test_the_server_is_set_up_to_give_nothing_away(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, served: list[uvicorn.Config]
) -> None:
    engine = FakeEngine()
    monkeypatch.setattr(entry, "build_engine", lambda _: engine)
    _login(monkeypatch, None)
    _use(monkeypatch, storage_dir=tmp_path, port=8123)
    assert entry.main() == 0
    (config,) = served
    assert (config.host, config.port) == ("127.0.0.1", 8123)
    assert not config.server_header
    assert not config.access_log  # it would log addresses that hold signed links
    assert config.timeout_graceful_shutdown is not None  # one open connection cannot block a stop
    assert config.limit_concurrency is not None
    assert config.forwarded_allow_ips == "127.0.0.1"
    assert engine.disposed


@pytest.mark.parametrize("has_supabase", [True, False])
def test_the_start_says_if_nobody_can_sign_in(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    served: list[uvicorn.Config],
    has_supabase: bool,
) -> None:
    monkeypatch.setattr(entry, "build_engine", lambda _: FakeEngine())
    _login(monkeypatch, None)
    supabase = {
        "supabase_url": "https://project.supabase.example",
        "supabase_secret_key": SecretStr("sb_secret_x"),
    }
    _use(monkeypatch, **(supabase if has_supabase else {"storage_dir": tmp_path}))
    with caplog.at_level("WARNING"):
        assert entry.main() == 0
    assert len(served) == 1
    assert ("nobody can sign in" in caplog.text) is not has_supabase


@pytest.mark.parametrize(
    ("problem", "code"),
    [("the database login is a superuser", 2), (ConnectionRefusedError(PASSWORD), 1)],
)
def test_a_wrong_or_missing_database_stops_the_start(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    served: list[uvicorn.Config],
    problem: str | Exception,
    code: int,
) -> None:
    monkeypatch.setattr(entry, "build_engine", lambda _: FakeEngine())
    _login(monkeypatch, problem)
    supabase = {
        "supabase_url": "https://project.supabase.example",
        "supabase_secret_key": SecretStr("sb_secret_x"),
    }
    _use(monkeypatch, **LIVE, **supabase, app_env="production")
    assert entry.main() == code
    assert served == []
    assert PASSWORD not in caplog.text


def _broken() -> Settings:
    msg = "evaluator_a_model: Field required"
    raise ConfigurationError(msg)


@pytest.mark.parametrize(
    ("load", "name"),
    [
        (_broken, "evaluator_a_model"),
        (settings, "DATABASE_URL"),
        (lambda: settings(database_url=URL), "STORAGE_DIR"),
        # It would believe any address a caller writes into a header.
        (lambda: settings(**LIVE, app_env="production", trusted_proxies="*"), "TRUSTED_PROXIES"),
    ],
)
def test_a_wrong_setting_stops_the_start_and_is_named(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    served: list[uvicorn.Config],
    load: Callable[[], Settings],
    name: str,
) -> None:
    def loader() -> Settings:
        try:
            return load()
        except ValidationError as exc:
            raise ConfigurationError(str(exc)) from None

    monkeypatch.setattr(app_config, "load_settings", loader)
    assert entry.main() == 2
    output = capsys.readouterr().out
    assert name in output
    assert PASSWORD not in output
    assert served == []


async def test_a_real_server_prints_nothing_from_an_error(
    caplog: pytest.LogCaptureFixture, capfd: pytest.CaptureFixture[str]
) -> None:
    """The server logs what reaches it, with the whole chain of errors."""
    app = application()

    @app.get("/stream")
    async def stream() -> StreamingResponse:
        async def pieces() -> AsyncIterator[bytes]:
            yield b"a" * 10
            raise ZeroDivisionError(PASSWORD)

        return StreamingResponse(pieces())

    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_config=None, lifespan="off")
    server = uvicorn.Server(config)
    running = asyncio.create_task(server.serve())
    async with asyncio.timeout(20):
        while not server.started:  # noqa: ASYNC110 - the server has no event to wait for
            await asyncio.sleep(0.02)
        port = server.servers[0].sockets[0].getsockname()[1]
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}") as session:
            assert (await session.get("/health")).status_code == 200
            with pytest.raises(httpx.RemoteProtocolError):
                await session.get("/stream")
        server.should_exit = True
        await running
    output = caplog.text + "".join(capfd.readouterr())
    assert "ZeroDivisionError" in output
    assert PASSWORD not in output
