"""Extra reasons for a judge: invented quotations, weak evidence, a score near a limit (DEC-125).

They look at answers that have passed all seven gates and change nothing about them. The only thing
they return are reasons, and the routing can only add those. A check that breaks is itself a reason.
"""

import logging
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from decimal import Decimal
from functools import partial
from typing import Final

from app.guard.injection import normalize
from app.package.models import FrozenPackage
from app.verification.models import CriterionAssessment, EvaluatorOutput
from app.verification.numeric import exact_abs_diff, exact_mul, exact_sum
from app.verification.reasons import Reason, ReasonCode
from app.verification.scoring import server_total

# Fewer words are a term like "Strong", and not something that somebody has written.
MIN_QUOTED_WORDS: Final = 3
HEAVY_MARKS: Final = Decimal(25)
CUT_OFF_MARGIN: Final = Decimal(2)
_HALF: Final = Decimal("0.5")
# Single quotation marks are left out: they cannot be told from apostrophes.
_QUOTATION: Final = re.compile(r'"([^"]+)"|“([^”]+)”|«([^»]+)»|„([^“”]+)[“”]')
_INCHES: Final = re.compile(r'(?<=\d)"')
_LEFT_OUT: Final = re.compile(r"\[?(?:\.{3,}|…)\]?")
_WORD: Final = re.compile(r"\w+")

logger = logging.getLogger("dual_lens.extensions")


@dataclass(frozen=True, slots=True)
class ExtraChecks:
    """Which checks are switched on. ``cut_off`` is a limit that matters, such as the pass mark."""

    quotes: bool = False
    weak_evidence: bool = False
    cut_off: Decimal | None = None

    @property
    def names(self) -> tuple[str, ...]:
        switches = (
            ("quotes", self.quotes),
            ("weak_evidence", self.weak_evidence),
            ("cut_off", self.cut_off is not None),
        )
        return tuple(name for name, is_on in switches if is_on)


def _words(text: str) -> str:
    """Only the words, without capitals, marks and line breaks, with a space around each."""
    return f" {' '.join(_WORD.findall(normalize(text)))} "


def quotes_in(text: str) -> Iterator[str]:
    """What stands in quotation marks. Where something is left out, each part counts alone."""
    for match in _QUOTATION.finditer(_INCHES.sub("", text)):
        quoted = next(group for group in match.groups() if group is not None)
        for part in _LEFT_OUT.split(quoted):
            if len(_WORD.findall(part)) >= MIN_QUOTED_WORDS:
                yield part.strip()


def _assessments(outputs: Iterable[EvaluatorOutput]) -> Iterator[CriterionAssessment]:
    for output in outputs:
        yield from output.criteria


def _quotes(package: FrozenPackage, outputs: tuple[EvaluatorOutput, ...]) -> list[Reason]:
    """The quotation has to be in the evidence that the evaluator names for it. It may also be from
    the rubric or the problem statement: an evaluator can quote what it was asked.
    """
    units = {unit.unit_id: unit.text for unit in package.units}
    task = [package.problem_statement]
    for criterion in package.rubric.criteria:
        bands = (f"{band.label} {band.description}" for band in criterion.bands)
        task += [criterion.name, criterion.description, *bands]
    asked = [_words(text) for text in task]
    return [
        Reason(ReasonCode.QUOTE_NOT_FOUND, one.criterion_id)
        for one in _assessments(outputs)
        for named in (_words(" ".join(units[unit] for unit in one.evidence_refs)),)
        if any(
            not any(_words(quote) in text for text in (named, *asked))
            for quote in quotes_in(one.justification)
        )
    ]


def _weak_evidence(package: FrozenPackage, outputs: tuple[EvaluatorOutput, ...]) -> list[Reason]:
    criteria = package.rubric.criteria_by_id
    return [
        Reason(ReasonCode.WEAK_EVIDENCE, one.criterion_id)
        for one in _assessments(outputs)
        if one.insufficient_evidence and criteria[one.criterion_id].max_marks >= HEAVY_MARKS
    ]


def _cut_off(cut_off: Decimal, outputs: tuple[EvaluatorOutput, ...]) -> list[Reason]:
    """The unrounded mean of both, as close as ``CUT_OFF_MARGIN`` or closer."""
    if len(outputs) < 2:  # noqa: PLR2004 - a mean of two
        return []
    mean = exact_mul(exact_sum(server_total(output) for output in outputs), _HALF)
    is_near = exact_abs_diff(mean, cut_off) <= CUT_OFF_MARGIN
    return [Reason(ReasonCode.NEAR_CUT_OFF)] if is_near else []


def extra_reasons(
    checks: ExtraChecks,
    package: FrozenPackage,
    a: EvaluatorOutput | None,
    b: EvaluatorOutput | None,
) -> tuple[Reason, ...]:
    """``a`` and ``b`` are the answers that have passed all gates. Each reason is there once."""
    outputs = tuple(output for output in (a, b) if output is not None)
    wanted: list[tuple[str, Callable[[], list[Reason]]]] = []
    if checks.quotes:
        wanted.append(("quotes", partial(_quotes, package, outputs)))
    if checks.weak_evidence:
        wanted.append(("weak_evidence", partial(_weak_evidence, package, outputs)))
    if checks.cut_off is not None:
        wanted.append(("cut_off", partial(_cut_off, checks.cut_off, outputs)))
    found: dict[Reason, None] = {}
    for name, check in wanted:
        try:
            reasons = check()
        except Exception as exc:  # noqa: BLE001 - fail closed: a defect means review
            logger.error("the extra check %s failed: %s", name, type(exc).__name__)
            reasons = [Reason(ReasonCode.EXTENSION_FAILED, name)]
        found.update(dict.fromkeys(reasons))
    return tuple(found)
