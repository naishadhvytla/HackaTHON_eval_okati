"""Starting the worker and the audit check: engine settings, refusals and shutdown."""

import asyncio
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from app import config as app_config
from app.config import ConfigurationError, Settings
from app.db.engine import build_engine, describe_error, is_outage
from app.intake.storage import LocalStorage
from app.notifications.mail import ConsoleMailer
from scripts import audit_check, create_login, daily
from worker import __main__ as entry
from worker.runner import WorkerConfig

PASSWORD = "not-a-real-password"  # noqa: S105 - a made-up value to look for in output
URL = f"postgresql+asyncpg://user:{PASSWORD}@localhost:5432/example"


def settings(**values: Any) -> Settings:
    defaults: dict[str, Any] = {
        "evaluator_a_model": "a",
        "evaluator_a_provider": "pa",
        "evaluator_b_model": "b",
        "evaluator_b_provider": "pb",
        "database_url": SecretStr(URL),
        "storage_dir": Path(__file__).parent,
    }
    return Settings(_env_file=None, **(defaults | values))


LIVE = {
    "evaluator_mode": "live",
    "llm_base_url": "https://gateway.example",
    "llm_api_key": SecretStr("k"),
    "cors_allowed_origins": ("https://duallens.example",),
}


def test_the_engine_hides_query_parameters_and_the_password() -> None:
    engine = build_engine(settings())
    assert engine.sync_engine.hide_parameters
    assert PASSWORD not in repr(engine)
    assert PASSWORD not in repr(settings())


@pytest.mark.parametrize(
    "url", [None, "not a url " + PASSWORD, f"postgresql://user:{PASSWORD}@localhost/x"]
)
def test_a_missing_or_unusable_database_url_is_refused_without_echoing_it(url: str | None) -> None:
    with pytest.raises(ConfigurationError, match="DATABASE_URL") as caught:
        build_engine(settings(database_url=SecretStr(url) if url else None))
    assert PASSWORD not in str(caught.value)
    assert caught.value.__suppress_context__ or caught.value.__context__ is None


def test_an_error_is_described_without_its_text() -> None:
    class DriverError(Exception):
        sqlstate = "23514"

    class WrappedError(Exception):
        orig = DriverError("DETAIL: Failing row contains (student text)")

    assert describe_error(WrappedError("student text")) == "WrappedError (SQLSTATE 23514)"
    assert describe_error(ValueError("student text")) == "ValueError"


class FailedError(Exception):
    def __init__(self, sqlstate: str | None) -> None:
        super().__init__()
        self.sqlstate = sqlstate


@pytest.mark.parametrize(
    ("error", "outage"),
    [
        (DBAPIError("", {}, FailedError(None)), True),  # the connection broke
        (DBAPIError("", {}, FailedError("55P03")), True),  # a lock took too long
        (DBAPIError("", {}, FailedError("40P01")), True),  # a deadlock
        (DBAPIError("", {}, FailedError("23505")), False),  # the data is refused, again and again
        (DBAPIError("", {}, FailedError("23001")), False),
        (DBAPIError("", {}, FailedError("42501")), False),
        (ConnectionRefusedError(), True),
        (MemoryError(), True),
        (PoolTimeoutError(), True),
        (ValueError(), False),
    ],
)
def test_only_an_outage_is_worth_trying_again(error: Exception, outage: bool) -> None:
    assert is_outage(error) is outage


type Loader = Callable[[], Settings]


def _use(monkeypatch: pytest.MonkeyPatch, loader: Loader) -> None:
    monkeypatch.setattr(app_config, "load_settings", loader)


def _broken() -> Settings:
    msg = "evaluator_a_model: Field required"
    raise ConfigurationError(msg)


@pytest.mark.parametrize("main", [entry.main, lambda: audit_check.main([]), lambda: daily.main([])])
def test_bad_configuration_stops_the_start(
    main: Callable[[], int], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _use(monkeypatch, _broken)
    assert main() == 2
    assert "evaluator_a_model" in capsys.readouterr().out


def test_the_worker_refuses_to_run_on_fixtures(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _use(monkeypatch, settings)
    assert entry.main() == 2
    assert "EVALUATOR_MODE=live" in capsys.readouterr().out


def test_the_worker_needs_a_folder_for_uploaded_files(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _use(monkeypatch, lambda: settings(**LIVE, storage_dir=None))
    assert entry.main() == 2
    assert "STORAGE_DIR" in capsys.readouterr().out


def _role_problem(monkeypatch: pytest.MonkeyPatch, problem: str | None) -> None:
    async def role_problem(_: object) -> str | None:
        return problem

    monkeypatch.setattr("app.startup.role_problem", role_problem)


@pytest.mark.parametrize(("app_env", "code"), [("production", 2), ("development", 0)])
def test_production_refuses_a_database_login_that_could_rewrite_history(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, app_env: str, code: int
) -> None:
    ran: list[bool] = []

    async def fake_run(*_: object, **__: object) -> None:
        ran.append(True)

    monkeypatch.setattr("worker.__main__.signal.signal", lambda *_: None)
    monkeypatch.setattr("worker.__main__.run_worker", fake_run)
    monkeypatch.setattr("worker.__main__.run_mailer", fake_run)
    monkeypatch.setattr("worker.__main__.open_storage", lambda _: LocalStorage(Path()))
    monkeypatch.setattr("worker.__main__.open_mailer", lambda _: ConsoleMailer())
    _role_problem(monkeypatch, "the database login is a superuser")
    _use(monkeypatch, lambda: settings(**LIVE, app_env=app_env))
    assert entry.main() == code
    assert bool(ran) is (code == 0)
    assert "the database login is a superuser" in caplog.text


def test_the_worker_does_not_start_without_its_database(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def unreachable(_: object) -> str | None:
        msg = "could not connect with " + PASSWORD
        raise ConnectionRefusedError(msg)

    monkeypatch.setattr("worker.__main__.signal.signal", lambda *_: None)
    monkeypatch.setattr("app.startup.role_problem", unreachable)
    _use(monkeypatch, lambda: settings(**LIVE))
    assert entry.main() == 1
    assert "cannot be reached: ConnectionRefusedError" in caplog.text
    assert PASSWORD not in caplog.text


class FakeEngine:
    disposed = False

    async def dispose(self) -> None:
        self.disposed = True


def test_the_worker_runs_with_the_configured_evaluators_and_stops_on_a_signal(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="dual_lens")  # also restores the level afterwards
    engine = FakeEngine()
    monkeypatch.setattr("worker.__main__.build_engine", lambda _: engine)
    handlers: dict[int, Callable[..., None]] = {}
    monkeypatch.setattr("worker.__main__.signal.signal", handlers.__setitem__)
    seen: list[WorkerConfig] = []

    async def fake_run(_: object, config: WorkerConfig, stop: asyncio.Event) -> None:
        seen.append(config)
        next(iter(handlers.values()))(2, None)
        await asyncio.wait_for(stop.wait(), timeout=5)

    monkeypatch.setattr("worker.__main__.run_worker", fake_run)
    _role_problem(monkeypatch, None)
    _use(monkeypatch, lambda: settings(**LIVE, max_concurrent_evaluations=7))
    assert entry.main() == 0
    assert engine.disposed
    assert logging.getLogger("dual_lens.worker").isEnabledFor(logging.INFO)
    assert not logging.getLogger("httpx2").isEnabledFor(logging.INFO)  # it logs the gateway's URL
    (config,) = seen
    assert [e.model for e in config.evaluators] == ["a", "b"]
    assert config.providers == ("pa", "pb")
    assert config.concurrency == 7
    assert config.auto_finalization_enabled is False


@pytest.mark.parametrize(
    ("arguments", "anchor"), [([], None), (["--anchor", "12:" + "a" * 64], (12, "a" * 64))]
)
def test_the_audit_check_reports_its_result(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    arguments: list[str],
    anchor: tuple[int, str] | None,
) -> None:
    seen: list[tuple[int, str] | None] = []

    async def broken_chain(_: object, anchor: tuple[int, str] | None) -> tuple[int, str]:
        seen.append(anchor)
        return 1, "AUDIT CHAIN BROKEN"

    monkeypatch.setattr(audit_check, "check", broken_chain)
    _use(monkeypatch, settings)
    assert audit_check.main(arguments) == 1
    assert seen == [anchor]
    assert "AUDIT CHAIN BROKEN" in capsys.readouterr().out


def test_an_unreachable_database_is_not_reported_as_tampering(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def unreachable(*_: object) -> tuple[int, str]:
        msg = "could not connect with " + PASSWORD
        raise ConnectionRefusedError(msg)

    monkeypatch.setattr(audit_check, "check", unreachable)
    _use(monkeypatch, settings)
    assert audit_check.main([]) == 3
    printed = capsys.readouterr().out
    assert "could not be checked: ConnectionRefusedError" in printed
    assert PASSWORD not in printed


@pytest.mark.parametrize("anchor", ["12", "x:" + "a" * 64, "12:short"])
def test_a_malformed_anchor_is_refused(anchor: str) -> None:
    with pytest.raises(SystemExit):
        audit_check.main(["--anchor", anchor])


@pytest.mark.parametrize(
    ("outcome", "code", "printed"),
    [
        ((0, ["Audit chain OK.", "The audit log is empty."]), 0, "The audit log is empty."),
        ((3, ["Audit chain OK.", "The stored files could not be listed."]), 3, "not be listed"),
        (OSError("the database is down"), 3, "The daily clean-up stopped"),
    ],
)
def test_the_daily_clean_up_reports_what_happened(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    outcome: tuple[int, list[str]] | Exception,
    code: int,
    printed: str,
) -> None:
    async def run(_: object) -> tuple[int, list[str]]:
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(daily, "_run", run)
    assert daily.main(["--anchors", "anchors.txt"]) == code
    assert printed in capsys.readouterr().out


@pytest.mark.parametrize(
    ("values", "code", "printed"),
    [
        ({}, 2, "set DATABASE_URL"),
        ({"DATABASE_URL": "postgresql+asyncpg://x:y@127.0.0.1:1/none"}, 2, "APP_DB_PASSWORD"),
        (
            {
                "DATABASE_URL": "postgresql+asyncpg://x:y@127.0.0.1:1/none",
                "APP_DB_PASSWORD": "short",
            },
            1,
            "Refused: the password needs at least 16 characters",
        ),
        (
            {
                "DATABASE_URL": "postgresql+asyncpg://x:y@127.0.0.1:1/none",
                "APP_DB_PASSWORD": "a-long-enough-password-1",
            },
            3,
            "The login could not be made",
        ),
    ],
)
def test_the_login_script_says_what_is_missing(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    values: dict[str, str],
    code: int,
    printed: str,
) -> None:
    for name in ("DATABASE_URL", "APP_DB_PASSWORD", "APP_DB_LOGIN"):
        monkeypatch.delenv(name, raising=False)
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    assert create_login.main() == code
    assert printed in capsys.readouterr().out
