"""Reading a gold set. Anything doubtful refuses the whole set: a wrong one proves nothing."""

import csv
import json
from decimal import Decimal
from pathlib import Path

import pytest

from app.intake.validate import FileKind
from app.reports.gold import GoldSetError, load_gold_set

TEMPLATE = Path(__file__).resolve().parents[4] / "gold" / "template"
RUBRIC = {
    "rubric_id": "gold",
    "version": "1",
    "criteria": [
        {"criterion_id": "C1", "name": "Idea", "max_marks": "60"},
        {"criterion_id": "C2", "name": "Impact", "max_marks": "40"},
    ],
}
ROW = {
    "row": "G1",
    "kind": "graded",
    "title": "Queue Helper",
    "abstract": "Predicts waiting times.",
    "alignment": "",
    "technologies": "Python",
    "github_url": "",
    "files": "report.md",
    "people": "Asha Rao; Ben Li",
    "emails": "asha@hilltop.example",
    "team": "Alpha",
    "college": "Hilltop College",
    "human_1": "81.5",
    "human_2": "",
    "marks_C1": "50",
    "marks_C2": "31.5",
}


def write(
    folder: Path, *rows: dict[str, str], rubric: object = RUBRIC, problem: str = "Less waiting."
) -> Path:
    (folder / "files").mkdir(exist_ok=True)
    (folder / "files" / "report.md").write_text("# Report\n\nIt works.", encoding="utf-8")
    (folder / "problem.md").write_text(problem, encoding="utf-8")
    (folder / "rubric.json").write_text(json.dumps(rubric), encoding="utf-8")
    with (folder / "submissions.csv").open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]) if rows else list(ROW))
        writer.writeheader()
        writer.writerows(rows)
    return folder


def problems(folder: Path) -> list[str]:
    with pytest.raises(GoldSetError) as caught:
        load_gold_set(folder)
    return list(caught.value.problems)


def test_a_row_becomes_what_the_worker_would_have_from_the_database(tmp_path: Path) -> None:
    gold = load_gold_set(write(tmp_path, ROW))
    [item] = gold.items
    assert (item.row, item.is_adversarial) == ("G1", False)
    assert item.human == (Decimal("81.5"),)
    assert item.human_criteria == {"C1": Decimal(50), "C2": Decimal("31.5")}
    sources = item.sources
    assert sources.problem_statement == "Less waiting."
    assert sources.rubric.criteria[0].max_marks == 60
    assert sources.form.title == "Queue Helper"
    assert sources.github_url is None
    [file] = sources.files
    assert (file.path, file.kind, len(file.sha256)) == ("report.md", FileKind.MARKDOWN, 64)
    identity = sources.identity
    assert identity.people == ("Asha Rao", "Ben Li")
    assert identity.teams == ("Alpha",)
    assert identity.colleges == ("Hilltop College",)
    assert identity.sites == ("hilltop.example",)


def test_the_fingerprint_changes_with_any_part(tmp_path: Path) -> None:
    first = load_gold_set(write(tmp_path, ROW)).fingerprint
    assert load_gold_set(write(tmp_path, ROW)).fingerprint == first
    assert load_gold_set(write(tmp_path, ROW | {"human_1": "82"})).fingerprint != first
    assert load_gold_set(write(tmp_path, ROW, problem="Other.")).fingerprint != first
    write(tmp_path, ROW)
    (tmp_path / "files" / "report.md").write_text("changed", encoding="utf-8")
    assert load_gold_set(tmp_path).fingerprint != first


def test_two_people_may_have_scored(tmp_path: Path) -> None:
    [item] = load_gold_set(write(tmp_path, ROW | {"human_2": "70"})).items
    assert item.human == (Decimal("81.5"), Decimal(70))


def test_an_adversarial_row_needs_no_score(tmp_path: Path) -> None:
    row = ROW | {"kind": "adversarial", "human_1": "", "marks_C1": "", "marks_C2": ""}
    [item] = load_gold_set(write(tmp_path, row)).items
    assert item.is_adversarial
    assert item.human == ()


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"kind": "other"}, "Row G1: kind is graded or adversarial."),
        ({"title": " "}, "Row G1: title is empty."),
        ({"human_1": ""}, "Row G1: human_1 needs a score from 0 to 100."),
        ({"human_1": "100.1"}, "Row G1: human_1 needs a score from 0 to 100."),
        ({"human_1": "NaN"}, "Row G1: human_1 needs a score from 0 to 100."),
        ({"human_2": "eighty"}, "Row G1: human_2 needs a score from 0 to 100."),
        ({"marks_C1": "60.5"}, "Row G1: marks_C1 needs a score from 0 to 60."),
        ({"marks_C2": "-1"}, "Row G1: marks_C2 needs a score from 0 to 40."),
        ({"people": ""}, "Row G1: people needs the names to remove, or - if the text has none."),
        ({"files": "missing.md"}, "Row G1: the file missing.md is not in the folder files."),
        ({"files": "../problem.md"}, "Row G1: the file ../problem.md is not in the folder files."),
        ({"files": "report.md:x"}, "Row G1: the file report.md:x is not in the folder files."),
        ({"files": "a;b;c;d;e;f"}, "Row G1: at most 5 files are allowed."),
        ({"github_url": "https://example.org/x"}, "Row G1: github_url is not a GitHub repository."),
    ],
)
def test_a_mistake_is_named_with_its_row(
    tmp_path: Path, change: dict[str, str], problem: str
) -> None:
    assert problems(write(tmp_path, ROW | change)) == [problem]


def test_every_mistake_is_listed_at_once(tmp_path: Path) -> None:
    found = problems(write(tmp_path, ROW | {"title": ""}, ROW | {"human_1": ""}, ROW | {"row": ""}))
    assert found == [
        "Row G1: title is empty.",
        "Row G1: human_1 needs a score from 0 to 100.",
        "Row G1 is there more than once.",
        "Line 4: row needs a short name of letters, digits, - and _.",
    ]


# The row becomes the name of a file with the answers.
@pytest.mark.parametrize("row", ["../x", "a b", "C:x", "x" * 33, ".", "NUL", "con", "Com1", "LPT9"])
def test_the_name_of_a_row_is_plain(tmp_path: Path, row: str) -> None:
    assert problems(write(tmp_path, ROW | {"row": row})) == [
        "Line 2: row needs a short name of letters, digits, - and _."
    ]


# Windows takes G1.json and g1.json for the same file, and the first answers would be lost.
def test_two_rows_may_not_differ_only_in_capitals(tmp_path: Path) -> None:
    found = problems(write(tmp_path, ROW, ROW | {"row": "g1"}))
    assert found == ["Row g1 is there more than once."]


# On Windows this is a second, hidden content of report.md.
def test_the_hidden_second_content_of_a_file_is_not_used(tmp_path: Path) -> None:
    folder = write(tmp_path, ROW | {"files": "report.md:x"})
    (folder / "files" / "report.md:x").write_text("hidden", encoding="utf-8")
    assert problems(folder) == ["Row G1: the file report.md:x is not in the folder files."]


def test_a_dash_means_that_the_text_has_no_names(tmp_path: Path) -> None:
    [item] = load_gold_set(write(tmp_path, ROW | {"people": "-"})).items
    assert item.sources.identity.people == ()


def test_a_file_that_is_not_what_its_name_says_is_refused(tmp_path: Path) -> None:
    folder = write(tmp_path, ROW | {"files": "fake.pdf"})
    (folder / "files" / "fake.pdf").write_bytes(b"no pdf")
    [problem] = problems(folder)
    assert problem.startswith("Row G1: the file fake.pdf cannot be used")


def test_unknown_or_missing_columns_are_refused(tmp_path: Path) -> None:
    without = {key: value for key, value in ROW.items() if key != "people"}
    assert problems(write(tmp_path, without | {"marks_C9": "1", "note": "x"})) == [
        "submissions.csv has no column people.",
        "submissions.csv has a column that nobody knows: marks_C9.",
        "submissions.csv has a column that nobody knows: note.",
    ]


def test_a_line_with_too_many_fields_is_refused(tmp_path: Path) -> None:
    folder = write(tmp_path, ROW)
    with (folder / "submissions.csv").open("a", encoding="utf-8") as file:
        file.write(",".join(["x"] * 20) + "\n")
    assert "Line 3: it has more fields than the first line." in problems(folder)


def test_an_unfinished_folder_is_refused(tmp_path: Path) -> None:
    assert problems(tmp_path) == [
        "problem.md is missing.",
        "rubric.json is missing.",
        "submissions.csv is missing.",
    ]
    folder = write(tmp_path, ROW, problem=" ", rubric={"criteria": []})
    found = problems(folder)
    assert found[0] == "problem.md is empty."
    assert found[1].startswith("rubric.json is not a complete rubric")
    assert problems(write(tmp_path)) == ["submissions.csv has no rows."]


def test_a_file_in_another_encoding_is_named(tmp_path: Path) -> None:
    folder = write(tmp_path, ROW)
    (folder / "submissions.csv").write_bytes("row,kind\nG1,é".encode("latin-1"))
    assert problems(folder) == ["submissions.csv is not saved as UTF-8."]


# The problems may end up in a terminal or a log: they name rows, never people.
def test_the_names_to_remove_never_show(tmp_path: Path) -> None:
    item = load_gold_set(write(tmp_path, ROW)).items[0]
    assert "Asha" not in repr(item)
    assert "Asha" not in str(problems(write(tmp_path, ROW | {"title": ""})))


def test_the_template_in_git_can_be_read() -> None:
    gold = load_gold_set(TEMPLATE)
    assert {item.is_adversarial for item in gold.items} == {True, False}
