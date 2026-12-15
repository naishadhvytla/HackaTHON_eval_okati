"""Starting the worker and the audit check: engine settings, refusals and shutdown."""

import asyncio
import logging
from collections.abc import Callable
from typing import Any

import pytest
from pydantic import SecretStr

from app import config as app_config
from app.config import ConfigurationError, Settings
from app.db.engine import build_engine
from scripts import audit_check
from worker import __main__ as entry
from worker.runner import WorkerConfig, describe_error

PASSWORD = "not-a-real-password"  # noqa: S105 - a made-up value to look for in output
URL = f"postgresql+asyncpg://user:{PASSWORD}@localhost:5432/example"


def settings(**values: Any) -> Settings:
    defaults: dict[str, Any] = {
        "evaluator_a_model": "a",
        "evaluator_a_provider": "pa",
        "evaluator_b_model": "b",
        "evaluator_b_provider": "pb",
        "database_url": SecretStr(URL),
    }
    return Settings(_env_file=None, **(defaults | values))


LIVE = {
    "evaluator_mode": "live",
    "llm_base_url": "https://gateway.example",
    "llm_api_key": SecretStr("k"),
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


type Loader = Callable[[], Settings]


def _use(monkeypatch: pytest.MonkeyPatch, loader: Loader) -> None:
    monkeypatch.setattr(app_config, "load_settings", loader)


def _broken() -> Settings:
    msg = "evaluator_a_model: Field required"
    raise ConfigurationError(msg)


@pytest.mark.parametrize("main", [entry.main, audit_check.main])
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


def test_the_worker_runs_with_the_configured_evaluators_and_stops_on_a_signal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    handlers: dict[int, Callable[..., None]] = {}
    monkeypatch.setattr("worker.__main__.signal.signal", handlers.__setitem__)
    seen: list[WorkerConfig] = []

    async def fake_run(_: object, config: WorkerConfig, stop: asyncio.Event) -> None:
        seen.append(config)
        next(iter(handlers.values()))(2, None)
        await asyncio.wait_for(stop.wait(), timeout=5)

    monkeypatch.setattr("worker.__main__.run_worker", fake_run)
    _use(monkeypatch, lambda: settings(**LIVE, max_concurrent_evaluations=7))
    previous = logging.getLogger().level
    try:
        assert entry.main() == 0
    finally:
        logging.getLogger().setLevel(previous)
    (config,) = seen
    assert [e.model for e in config.evaluators] == ["a", "b"]
    assert config.providers == ("pa", "pb")
    assert config.concurrency == 7
    assert config.auto_finalization_enabled is False


def test_the_audit_check_reports_its_result(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def broken_chain(_: object) -> tuple[int, str]:
        return 1, "AUDIT CHAIN BROKEN"

    monkeypatch.setattr(audit_check, "check", broken_chain)
    _use(monkeypatch, settings)
    assert audit_check.main() == 1
    assert "AUDIT CHAIN BROKEN" in capsys.readouterr().out
