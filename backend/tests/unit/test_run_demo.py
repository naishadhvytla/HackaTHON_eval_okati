"""The demo pack: every case that has to be shown, decided by the real program."""

import shutil
from decimal import Decimal
from pathlib import Path

import pytest

from app.config import ModelPrice, Settings
from e2e.recorded import DEMO, recorded_evaluators
from scripts import live, run_demo
from tests.unit.test_gold_benchmark import settings


@pytest.fixture(scope="module")
def recorded(tmp_path_factory: pytest.TempPathFactory) -> tuple[int, str]:
    evidence = tmp_path_factory.mktemp("evidence")
    code = run_demo.run(DEMO, evidence, is_live=False)
    return code, (evidence / "recorded" / "report.md").read_text(encoding="utf-8")


def test_every_recorded_case_ends_as_expected(recorded: tuple[int, str]) -> None:
    code, report = recorded
    assert code == 0
    assert "**Every result is as expected.**" in report


def _line(report: str, row: str) -> list[str]:
    [line] = [line for line in report.splitlines() if line.startswith(f"| {row} |")]
    return [cell.strip() for cell in line.strip("|").split("|")]


# Written out, so that a wrong demo/expected.csv cannot make a wrong result look right.
@pytest.mark.parametrize(
    ("row", "cells"),
    [
        ("D01", ("3", "score", "81.5", "none")),
        ("D02", ("5", "score", "82.5", "none")),
        ("D03", ("5.01", "judge", "none", "D_ABOVE_THRESHOLD")),
        ("D04", ("7", "judge", "none", "D_ABOVE_THRESHOLD")),
        ("D05", ("none", "judge", "none", "EVALUATOR_B_FAILED:TIMEOUT")),
        ("D06", ("none", "judge", "none", "EVALUATOR_A_INVALID")),
        ("D07", ("2", "judge", "none", "INJECTION_PRESCAN, INJECTION_FLAG_B")),
        ("D08", ("0", "judge", "none", "CRITERION_GAP:C3")),
        ("D09", ("none", "judge", "none", "UNSUPPORTED, EVIDENCE_INCOMPLETE:F1:ENCRYPTED")),
    ],
)
def test_each_case_is_decided_by_the_rules(
    recorded: tuple[int, str], row: str, cells: tuple[str, ...]
) -> None:
    """How far apart, where it goes, the score and the reasons."""
    assert tuple(_line(recorded[1], row)[4:8]) == cells


def test_the_names_of_the_demo_people_are_not_in_the_report(recorded: tuple[int, str]) -> None:
    assert "Example" not in recorded[1]


def test_the_report_in_git_is_the_one_of_this_program(recorded: tuple[int, str]) -> None:
    stored = run_demo.EVIDENCE / "recorded" / "report.md"
    assert stored.read_text(encoding="utf-8") == recorded[1], "run scripts.run_demo again"


def test_a_result_that_differs_is_reported(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / "demo"
    shutil.copytree(DEMO, folder)
    answer = folder / "answers" / "D02.B.json"
    answer.write_text(
        answer.read_text(encoding="utf-8")
        .replace('"score": 16', '"score": 17')
        .replace("85", "86"),
        encoding="utf-8",
    )
    assert run_demo.run(folder, tmp_path, is_live=False) == 1
    assert "Not as expected: D02." in capsys.readouterr().out


def test_a_project_without_a_recording_never_gets_a_score(tmp_path: Path) -> None:
    folder = tmp_path / "demo"
    shutil.copytree(DEMO, folder)
    (folder / "answers" / "D01.A.json").unlink()
    assert run_demo.run(folder, tmp_path, is_live=False) == 1
    report = (tmp_path / "recorded" / "report.md").read_text(encoding="utf-8")
    assert "EVALUATOR_A_FAILED:CLIENT_ERROR" in _line(report, "D01")[7]


def test_a_live_run_keeps_the_answers_and_compares_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    price = ModelPrice(input=Decimal(0), output=Decimal(0))

    def configured() -> Settings:
        return settings(model_prices_json={"recorded-a": price, "recorded-b": price})

    monkeypatch.setattr(live, "load_settings", configured)
    monkeypatch.setattr(live, "build_live_evaluators", lambda _: recorded_evaluators())
    assert run_demo.run(DEMO, tmp_path, is_live=True) == 0
    assert (tmp_path / "live" / "answers.json").is_file()
    report = (tmp_path / "live" / "report.md").read_text(encoding="utf-8")
    assert "nothing was expected before" in report


def test_without_a_gateway_the_live_demo_explains_what_is_missing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(live, "load_settings", lambda: settings(evaluator_mode="fixture"))
    assert run_demo.main(["--live"]) == 2
    assert "EVALUATOR_MODE=live" in capsys.readouterr().out


def test_the_command_without_options_runs_the_recorded_demo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run_demo, "EVIDENCE", tmp_path)
    assert run_demo.main([]) == 0


@pytest.mark.parametrize("missing", ["submissions.csv", "expected.csv"])
def test_a_case_that_is_missing_on_one_side_is_reported(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], missing: str
) -> None:
    folder = tmp_path / "demo"
    shutil.copytree(DEMO, folder)
    table = folder / missing
    lines = table.read_text(encoding="utf-8").splitlines(keepends=True)
    kept = [line for line in lines if not line.startswith("D04,")]
    table.write_text("".join(kept), encoding="utf-8")
    assert run_demo.run(folder, tmp_path, is_live=False) == 1
    assert "Not as expected: D04." in capsys.readouterr().out


def test_two_projects_with_one_title_would_share_an_answer(tmp_path: Path) -> None:
    folder = tmp_path / "demo"
    shutil.copytree(DEMO, folder)
    table = folder / "submissions.csv"
    text = table.read_text(encoding="utf-8")
    table.write_text(text.replace("Lab Slot Finder", "Queue Helper"), encoding="utf-8")
    with pytest.raises(ValueError, match="same title"):
        recorded_evaluators(folder)
