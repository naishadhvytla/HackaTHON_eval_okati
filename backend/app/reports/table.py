"""The report of a hackathon as a table for Excel: one line for each submission (FR-17)."""

import csv
import io
from collections.abc import Iterable
from decimal import Decimal
from typing import Final

from app.reports.hackathon import Project
from app.verification.decide import Decision

COLUMNS: Final = (
    "team",
    "project",
    "state",
    "score",
    "scored_by",
    "evaluator_a",
    "evaluator_b",
    "difference",
    "reasons_for_a_judge",
    "judge",
    "spot_check",
    "corrections",
    "cost_usd",
)
# Excel marks a file as UTF-8 only by this.
_BYTE_ORDER_MARK: Final = "\ufeff"
_FORMULA_STARTS: Final = ("=", "+", "-", "@", "\t", "\r")


def _safe(value: str) -> str:
    """Excel runs a cell that begins like a formula, and teams choose their own names."""
    return f"'{value}" if value.lstrip().startswith(_FORMULA_STARTS) else value


def _number(value: Decimal | None) -> str:
    return "" if value is None else f"{value:f}"


def _scored_by(project: Project) -> str:
    if project.score is None:
        return ""
    if project.corrections:
        return "correction"
    return "judge" if project.decision is Decision.MANUAL_REVIEW else "rule"


def write_table(projects: Iterable[Project]) -> str:
    file = io.StringIO(newline="")
    file.write(_BYTE_ORDER_MARK)
    writer = csv.writer(file)
    writer.writerow(COLUMNS)
    for project in projects:
        check = project.spot_check
        writer.writerow(
            [
                _safe(project.team),
                _safe(project.title or ""),
                project.state.value,
                _number(project.score),
                _scored_by(project),
                _number(project.sa),
                _number(project.sb),
                _number(project.d),
                _safe(" ".join(project.reasons)),
                _safe(project.judge or ""),
                check.value if check else "open" if project.is_spot_check else "",
                project.corrections,
                _number(project.cost),
            ]
        )
    return file.getvalue()
