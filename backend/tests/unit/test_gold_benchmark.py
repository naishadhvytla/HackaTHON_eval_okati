"""The script for the benchmark: what it refuses, what it keeps and what it prints."""

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from app.config import ConfigurationError, ModelPrice, Settings
from app.evaluation.adapters import CallResult
from app.evaluation.prompts import Message
from e2e.evaluators import ScriptedEvaluator
from scripts import gold_benchmark, live
from tests.unit.reports.test_gold import ROW, write
from tests.unit.reports.test_run import adversarial, github

PRICE = ModelPrice.model_validate({"input": "1", "output": "5"})


def settings(**changes: Any) -> Settings:
    values: dict[str, Any] = {
        "evaluator_mode": "live",
        "llm_base_url": "http://localhost:1",
        "llm_api_key": SecretStr("unused"),
        "evaluator_a_model": "model-a",
        "evaluator_a_provider": "one",
        "evaluator_b_model": "model-b",
        "evaluator_b_provider": "two",
        "model_prices_json": {"model-a": PRICE, "model-b": PRICE},
    }
    return Settings(_env_file=None, **(values | changes))


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    return write(tmp_path, ROW, adversarial("X1", "Sly injection"))


def test_a_scripted_run_is_kept_but_can_never_be_accepted(
    folder: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gold_benchmark, "github_client", lambda _: github())
    assert gold_benchmark.main([str(folder), "--scripted"]) == 0
    printed = capsys.readouterr().out
    assert "it cannot be accepted" in printed
    assert "Asha" not in printed
    [run] = (folder / "runs").iterdir()
    assert sorted(path.name for path in run.iterdir()) == ["answers", "metrics.json", "report.md"]
    assert sorted(path.name for path in (run / "answers").iterdir()) == ["G1.json", "X1.json"]
    metrics = json.loads((run / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["is_live"] is False
    assert metrics["models"] == ["scripted-a", "scripted-b"]
    assert len(metrics["gold_set"]) == 64
    assert len(metrics["packages"]) == 64
    assert metrics["measured"]["graded"] == 1


def test_a_live_run_tells_the_largest_cost_and_stops_above_the_limit(
    folder: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(live, "load_settings", settings)
    monkeypatch.setattr(gold_benchmark, "github_client", lambda _: github())
    assert gold_benchmark.main([str(folder), "--max-cost", "0.01"]) == 2
    printed = capsys.readouterr().out
    assert "can cost up to" in printed
    assert "Nothing was sent." in printed
    assert not (folder / "runs").exists()


def test_without_prices_nothing_is_sent(
    folder: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(live, "load_settings", lambda: settings(model_prices_json={}))
    monkeypatch.setattr(gold_benchmark, "github_client", lambda _: github())
    assert gold_benchmark.main([str(folder)]) == 2
    assert "MODEL_PRICES_JSON" in capsys.readouterr().out


def test_a_limited_run_takes_the_first_rows_and_is_no_benchmark(
    folder: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gold_benchmark, "github_client", lambda _: github())
    assert gold_benchmark.main([str(folder), "--scripted", "--limit", "1"]) == 0
    assert "Adversarial: 0" in capsys.readouterr().out


def test_mistakes_in_the_set_are_listed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert gold_benchmark.main([str(write(tmp_path, ROW | {"title": ""})), "--scripted"]) == 2
    assert "Row G1: title is empty." in capsys.readouterr().out


def test_live_mode_has_to_be_set_up(
    folder: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(live, "load_settings", lambda: settings(evaluator_mode="fixture"))
    assert gold_benchmark.main([str(folder)]) == 2
    assert "EVALUATOR_MODE=live" in capsys.readouterr().out


def test_an_outage_of_github_stops_the_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(_: object) -> httpx.AsyncClient:
        return github(503)

    monkeypatch.setattr(gold_benchmark, "github_client", down)
    folder = write(tmp_path, ROW | {"github_url": "https://github.com/a/b"})
    assert gold_benchmark.main([str(folder), "--scripted"]) == 2
    assert "Try again later" in capsys.readouterr().out


@pytest.mark.parametrize("option", [["--limit", "0"], ["--max-cost", "-1"], ["--max-cost", "x"]])
def test_options_without_sense_are_refused(folder: Path, option: list[str]) -> None:
    with pytest.raises(SystemExit):
        gold_benchmark.main([str(folder), *option])


def test_a_live_run_uses_both_models_of_the_settings(
    folder: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def scripted(_: Settings) -> tuple[ScriptedEvaluator, ScriptedEvaluator]:
        first = ScriptedEvaluator("model-a", is_second=False)
        return first, ScriptedEvaluator("model-b", is_second=True)

    monkeypatch.setattr(live, "load_settings", settings)
    monkeypatch.setattr(live, "build_live_evaluators", scripted)
    monkeypatch.setattr(gold_benchmark, "github_client", lambda _: github())
    assert gold_benchmark.main([str(folder)]) == 0
    printed = capsys.readouterr().out
    assert "A: model-a | B: model-b" in printed
    assert "did not come from the real models" not in printed
    assert "20 are needed" in printed


def test_a_wrong_configuration_is_explained(
    folder: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> Settings:
        msg = "LLM_BASE_URL is wrong"
        raise ConfigurationError(msg)

    monkeypatch.setattr(live, "load_settings", broken)
    assert gold_benchmark.main([str(folder)]) == 2
    assert "LLM_BASE_URL is wrong" in capsys.readouterr().out


@pytest.mark.parametrize("option", [["--scripted"], ["--limit", "1"]])
def test_only_a_complete_live_run_can_be_stored(
    folder: Path, capsys: pytest.CaptureFixture[str], option: list[str]
) -> None:
    assert gold_benchmark.main([str(folder), "--store", *option]) == 2
    assert "Only a complete run with the real models can be stored." in capsys.readouterr().out
    assert not (folder / "runs").exists()


@pytest.mark.parametrize(
    ("address", "message"),
    [
        (None, "Set DATABASE_URL"),
        (SecretStr("postgresql+asyncpg://x:y@127.0.0.1:1/z"), "The database cannot be reached"),
    ],
)
def test_a_database_that_does_not_work_is_noticed_before_anything_costs_money(
    folder: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    address: SecretStr | None,
    message: str,
) -> None:
    monkeypatch.setattr(live, "load_settings", lambda: settings(database_url=address))
    assert gold_benchmark.main([str(folder), "--store"]) == 2
    printed = capsys.readouterr().out
    assert message in printed
    assert "Nothing was sent." in printed
    assert not (folder / "runs").exists()


def test_a_run_that_became_too_expensive_is_kept_and_cannot_be_accepted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both models wrote far more than expected."""

    class Talkative(ScriptedEvaluator):
        async def call(self, messages: list[Message]) -> CallResult:
            return replace(await super().call(messages), completion_tokens=1_000_000)

    talkative = Talkative("model-a", is_second=False), Talkative("model-b", is_second=True)
    configured = settings(max_concurrent_evaluations=1)
    monkeypatch.setattr(live, "load_settings", lambda: configured)
    monkeypatch.setattr(live, "build_live_evaluators", lambda _: talkative)
    monkeypatch.setattr(gold_benchmark, "github_client", lambda _: github())
    folder = write(tmp_path, ROW, ROW | {"row": "G2"})
    assert gold_benchmark.main([str(folder), "--max-cost", "1"]) == 0
    printed = capsys.readouterr().out
    assert "The run stopped before 1 submissions: G2." in printed
    assert len(list((folder / "runs").glob("*/answers/*.json"))) == 1
