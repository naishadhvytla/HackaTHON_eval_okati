"""A gold set: submissions that experienced people have scored, as a folder of files (DEC-06).

    problem.md        the task that the teams had
    rubric.json       the rubric that the people used
    submissions.csv   one line for each submission, with the human scores
    files/            what the teams uploaded

Each line becomes exactly what the worker gets from the database, so the benchmark goes the same
way as a real evaluation. A set with any mistake is refused, with all its mistakes at once.
"""

import csv
import hashlib
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Final

from pydantic import ValidationError

from app.guard.links import college_sites
from app.guard.redaction import Identity
from app.intake.gather import Sources, StoredFile
from app.intake.github import InvalidRepositoryUrlError, account_of, parse_repository_url
from app.intake.limits import MAX_FILES
from app.intake.validate import RejectedFileError, check_upload
from app.package.builder import ProjectForm
from app.verification.models import RUBRIC_TOTAL, Rubric

PROBLEM: Final = "problem.md"
RUBRIC: Final = "rubric.json"
TABLE: Final = "submissions.csv"
FILES: Final = "files"
NO_NAMES: Final = "-"
COLUMNS: Final = (
    "row",
    "kind",
    "title",
    "abstract",
    "alignment",
    "technologies",
    "github_url",
    "files",
    "people",
    "emails",
    "team",
    "college",
    "human_1",
    "human_2",
)
_MARKS: Final = "marks_"
# It becomes the name of a file with the answers.
_ROW_NAME: Final = re.compile(
    # Windows keeps these names for devices: what is written to NUL.json is gone.
    r"(?!(?:con|prn|aux|nul|com[0-9]|lpt[0-9])$)[a-z0-9_-]{1,32}",
    re.IGNORECASE,
)


class GoldSetError(Exception):
    def __init__(self, problems: list[str]) -> None:
        super().__init__("\n".join(problems))
        self.problems = tuple(problems)


@dataclass(frozen=True, slots=True)
class GoldItem:
    row: str
    is_adversarial: bool
    sources: Sources = field(repr=False)
    human: tuple[Decimal, ...]
    human_criteria: Mapping[str, Decimal]


@dataclass(frozen=True, slots=True)
class GoldSet:
    items: tuple[GoldItem, ...]
    fingerprint: str
    """Of every file that was used, to tell later which set a result belongs to."""


def _list(value: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in value.split(";") if part.strip())


def _marks(value: str, most: Decimal) -> Decimal | None:
    try:
        marks = Decimal(value.strip())
    except InvalidOperation:
        return None
    return marks if marks.is_finite() and 0 <= marks <= most else None


class _Row:
    """One line of the table. What is wrong with it goes to ``problems``."""

    def __init__(self, cells: Mapping[str, str], name: str, problems: list[str]) -> None:
        self.cells = cells
        self.name = name
        self.problems = problems

    def wrong(self, problem: str) -> None:
        self.problems.append(f"Row {self.name}: {problem}")

    def score(self, column: str, most: Decimal) -> Decimal | None:
        marks = _marks(self.cells[column], most)
        if marks is None:
            self.wrong(f"{column} needs a score from 0 to {most}.")
        return marks

    def is_adversarial(self) -> bool:
        kind = self.cells["kind"].strip()
        if kind not in {"graded", "adversarial"}:
            self.wrong("kind is graded or adversarial.")
        return kind == "adversarial"

    def human(self, *, is_needed: bool) -> tuple[Decimal, ...]:
        columns = ["human_1"] if is_needed or self.cells["human_1"].strip() else []
        if self.cells["human_2"].strip():
            columns.append("human_2")
        scores = [self.score(column, RUBRIC_TOTAL) for column in columns]
        return tuple(score for score in scores if score is not None)

    def criteria(self, rubric: Rubric) -> dict[str, Decimal]:
        found = {}
        for criterion in rubric.criteria:
            column = _MARKS + criterion.criterion_id
            if self.cells.get(column, "").strip():
                marks = self.score(column, criterion.max_marks)
                if marks is not None:
                    found[criterion.criterion_id] = marks
        return found

    def identity(self) -> Identity:
        people = self.cells["people"].strip()
        if not people:
            self.wrong(f"people needs the names to remove, or {NO_NAMES} if the text has none.")
        account = account_of(self.cells["github_url"])
        return Identity(
            people=() if people == NO_NAMES else _list(people),
            teams=_list(self.cells["team"]),
            colleges=_list(self.cells["college"]),
            accounts=() if account is None else (account,),
            sites=college_sites(_list(self.cells["emails"])),
        )

    def github_url(self) -> str | None:
        url = self.cells["github_url"].strip()
        if not url:
            return None
        try:
            parse_repository_url(url)
        except InvalidRepositoryUrlError:
            self.wrong("github_url is not a GitHub repository.")
        return url

    def form(self) -> ProjectForm:
        if not self.cells["title"].strip():
            self.wrong("title is empty.")
        return ProjectForm(
            *(self.cells[name] for name in ("title", "abstract", "alignment", "technologies"))
        )


class _Reader:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.problems: list[str] = []
        self.digest = hashlib.sha256()

    def _use(self, name: str, data: bytes) -> None:
        """With its length, so that text cannot move from one file to the next unnoticed."""
        self.digest.update(f"{name}\0{len(data)}\0".encode())
        self.digest.update(data)

    def _text(self, name: str) -> str | None:
        path = self.folder / name
        if not path.is_file():
            self.problems.append(f"{name} is missing.")
            return None
        data = path.read_bytes()
        self._use(name, data)
        try:
            return data.decode("utf-8-sig")
        except UnicodeDecodeError:
            self.problems.append(f"{name} is not saved as UTF-8.")
            return None

    def _rubric(self) -> Rubric | None:
        text = self._text(RUBRIC)
        if text is None:
            return None
        try:
            return Rubric.model_validate_json(text)
        except ValidationError as exc:
            first = exc.errors(include_url=False, include_input=False)[0]["msg"]
            self.problems.append(f"{RUBRIC} is not a complete rubric: {first}.")
            return None

    def _has_columns(self, columns: Sequence[str], rubric: Rubric) -> bool:
        known = {*COLUMNS, *(_MARKS + criterion.criterion_id for criterion in rubric.criteria)}
        missing = [column for column in COLUMNS if column not in columns]
        unknown = [column for column in columns if column not in known]
        self.problems += [f"{TABLE} has no column {column}." for column in missing]
        self.problems += [
            f"{TABLE} has a column that nobody knows: {column}." for column in unknown
        ]
        return not missing and not unknown

    def _files(self, row: _Row) -> tuple[StoredFile, ...]:
        names = _list(row.cells["files"])
        if len(names) > MAX_FILES:
            row.wrong(f"at most {MAX_FILES} files are allowed.")
            return ()
        found = []
        for name in names:
            path = self.folder / FILES / name
            if Path(name).name != name or ":" in name or not path.is_file():
                row.wrong(f"the file {name} is not in the folder {FILES}.")
                continue
            data = path.read_bytes()
            self._use(name, data)
            try:
                checked = check_upload(name, data)
            except RejectedFileError as exc:
                row.wrong(f"the file {name} cannot be used ({exc.code.value}).")
                continue
            found.append(StoredFile(path=name, kind=checked.kind, sha256=checked.sha256))
        return tuple(found)

    def _item(self, row: _Row, problem: str, rubric: Rubric) -> GoldItem:
        is_adversarial = row.is_adversarial()
        sources = Sources(
            problem_statement=problem,
            rubric=rubric,
            form=row.form(),
            files=self._files(row),
            github_url=row.github_url(),
            identity=row.identity(),
        )
        human = row.human(is_needed=not is_adversarial)
        return GoldItem(row.name, is_adversarial, sources, human, row.criteria(rubric))

    def _items(self, table: str, problem: str, rubric: Rubric) -> Iterator[GoldItem]:
        reader = csv.DictReader(table.splitlines(keepends=True), restval="")
        if not self._has_columns(reader.fieldnames or (), rubric):
            return
        seen: set[str] = set()
        for cells in reader:
            if None in cells:
                self.problems.append(
                    f"Line {reader.line_num}: it has more fields than the first line."
                )
                continue
            name = cells["row"].strip()
            if _ROW_NAME.fullmatch(name) is None:
                self.problems.append(
                    f"Line {reader.line_num}: row needs a short name of letters, digits, - and _."
                )
                continue
            yield self._item(_Row(cells, name, self.problems), problem, rubric)
            if name.casefold() in seen:  # G1.json and g1.json are one file on Windows
                self.problems.append(f"Row {name} is there more than once.")
            seen.add(name.casefold())
        if reader.line_num <= 1:
            self.problems.append(f"{TABLE} has no rows.")

    def read(self) -> GoldSet:
        problem = self._text(PROBLEM)
        if problem is not None and not problem.strip():
            self.problems.append(f"{PROBLEM} is empty.")
        rubric, table = self._rubric(), self._text(TABLE)
        items: list[GoldItem] = []
        if problem is not None and rubric is not None and table is not None:
            items = list(self._items(table, problem.strip(), rubric))
        if self.problems:
            raise GoldSetError(self.problems)
        return GoldSet(tuple(items), self.digest.hexdigest())


def load_gold_set(folder: Path) -> GoldSet:
    return _Reader(folder).read()
