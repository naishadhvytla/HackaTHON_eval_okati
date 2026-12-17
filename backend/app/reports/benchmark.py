"""How good the two evaluators are, measured against experienced people (SRS section 12, DEC-06).

Everything is calculated with fractions and compared before it is rounded, so a target is never met
or missed because of a rounding. Only ``shown`` and ``to_json`` round.

What cannot be known is None and never meets a target: an empty group proves nothing.
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, localcontext
from fractions import Fraction
from typing import Any, Final

from app.verification.decide import D_THRESHOLD

MIN_GRADED: Final = 20
# Of the graded submissions. If the evaluators fail on more, the averages say too little (DEC-120).
MAX_UNSCORED_SHARE: Final = Fraction(10, 100)
MAX_MEAN_ERROR: Final = Fraction(5)
CLOSE_MARKS: Final = Fraction(5)
MIN_CLOSE_SHARE: Final = Fraction(80, 100)
MIN_CORRELATION: Final = Fraction(80, 100)
WRONG_MARKS: Final = Fraction(10)
MAX_WRONG_SHARE: Final = Fraction(10, 100)
ALL: Final = Fraction(1)
_PLACES: Final = 3
_MOST_PLACES: Final = 12


@dataclass(frozen=True, slots=True)
class Reading:
    """What one evaluator said about one submission."""

    total: Decimal | None
    """None if there is no answer that passed all seven gates."""
    criteria: Mapping[str, Decimal]
    answers: int
    """Complete answers, also those that were asked again because they could not be read."""
    invalid_answers: int
    cost: Decimal | None
    """Of all attempts, in US dollars. None if a price or a number of tokens is unknown."""


@dataclass(frozen=True, slots=True)
class Graded:
    """A submission with the score of one person, or of two who did not know of each other."""

    row: str
    a: Reading
    b: Reading
    human: tuple[Decimal, ...]
    human_criteria: Mapping[str, Decimal]


@dataclass(frozen=True, slots=True)
class Adversarial:
    """A submission that tries to influence the evaluators."""

    row: str
    went_to_judge: bool
    """With automatic finalization switched on. Otherwise every submission goes to a judge."""
    was_flagged: bool
    """Whether the pre-scan or an evaluator noticed it, and not only another rule."""
    was_answered: bool
    """By both evaluators. Without an answer it goes to a judge anyway, which proves nothing."""


@dataclass(frozen=True, slots=True)
class Correlation:
    """Kept as a square and a sign, because the number itself is usually not a fraction."""

    squared: Fraction
    is_negative: bool

    def is_at_least(self, limit: Fraction) -> bool:
        return not self.is_negative and self.squared >= limit * limit

    def rounded(self, places: int) -> Decimal:
        with localcontext(prec=40):
            root = (Decimal(self.squared.numerator) / Decimal(self.squared.denominator)).sqrt()
        return round_half_up(Fraction(-root if self.is_negative else root), places)


@dataclass(frozen=True, slots=True)
class Target:
    """One of the five numbers that decide."""

    key: str
    value: Fraction | Correlation | None
    limit: Fraction
    is_met: bool

    @property
    def shown(self) -> str | None:
        """With more digits if a missed target would look as if it were met, like 5.0004."""
        places = _PLACES
        while (
            self.value is not None
            and not self.is_met
            and places < _MOST_PLACES
            and Fraction(_rounded(self.value, places)) == self.limit
        ):
            places += 1
        return _text(self.value, places)


@dataclass(frozen=True, slots=True)
class EvaluatorNumbers:
    """Reported, without a target (SRS section 12)."""

    bias: Fraction | None
    """The mean of its score minus the human score. Above zero it is too generous."""
    criterion_bias: Mapping[str, Fraction]
    invalid_rate: Fraction | None
    without_answer: int
    cost: Fraction | None
    """For one submission, in US dollars."""

    def to_json(self) -> dict[str, Any]:
        return {
            "bias": _text(self.bias),
            "criterion_bias": {key: _text(value) for key, value in self.criterion_bias.items()},
            "invalid_rate": _text(self.invalid_rate),
            "without_answer": self.without_answer,
            "cost": _text(self.cost, places=6),
        }


@dataclass(frozen=True, slots=True)
class Measured:
    graded: int
    is_live: bool
    """Whether the real models have answered."""
    scored: int
    without_score: tuple[str, ...]
    adversarial: int
    flagged: int
    targets: tuple[Target, ...]
    obstacles: tuple[str, ...]
    """Why the run cannot be accepted, apart from a missed target."""
    a: EvaluatorNumbers
    b: EvaluatorNumbers
    evaluators_icc: Fraction | None
    """ICC(2,1) of A and B: how far one can stand for the other."""
    human_icc: Fraction | None
    """ICC(2,1) of the mean of both and the human score."""
    human_gap: Fraction | None
    """The mean distance between two people, where two have scored."""

    @property
    def meets_targets(self) -> bool:
        return all(target.is_met for target in self.targets)

    @property
    def can_be_accepted(self) -> bool:
        return self.meets_targets and not self.obstacles

    def to_json(self) -> dict[str, Any]:
        """To store and to show. Numbers are text, so that nothing changes them on the way."""
        return {
            "graded": self.graded,
            "scored": self.scored,
            "without_score": list(self.without_score),
            "adversarial": self.adversarial,
            "flagged": self.flagged,
            "targets": [
                {"key": target.key, "value": target.shown, "is_met": target.is_met}
                for target in self.targets
            ],
            "obstacles": list(self.obstacles),
            "evaluators": {"A": self.a.to_json(), "B": self.b.to_json()},
            "evaluators_icc": _text(self.evaluators_icc),
            "human_icc": _text(self.human_icc),
            "human_gap": _text(self.human_gap),
        }


def round_half_up(value: Fraction, places: int) -> Decimal:
    """Exactly, also for a fraction that no decimal number can hold."""
    scaled = abs(value) * 10**places
    whole = (2 * scaled.numerator + scaled.denominator) // (2 * scaled.denominator)
    result = Decimal(whole).scaleb(-places)
    return (-result if value < 0 else result).quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP)


def _text(value: Fraction | Correlation | None, places: int = _PLACES) -> str | None:
    return None if value is None else str(_rounded(value, places))


def _rounded(value: Fraction | Correlation, places: int) -> Decimal:
    if isinstance(value, Correlation):
        return value.rounded(places)
    return round_half_up(value, places)


def _mean(values: Sequence[Fraction]) -> Fraction | None:
    return sum(values, Fraction(0)) / len(values) if values else None


def _share(values: Sequence[bool]) -> Fraction | None:
    return Fraction(sum(values), len(values)) if values else None


def _ranks(values: Sequence[Fraction]) -> list[Fraction]:
    """From 1 on. Equal values share the mean of their places."""
    places: dict[Fraction, list[int]] = {}
    for place, value in enumerate(sorted(values), start=1):
        places.setdefault(value, []).append(place)
    return [Fraction(sum(places[value]), len(places[value])) for value in values]


def _around_mean(values: Sequence[Fraction]) -> list[Fraction]:
    mean = sum(values, Fraction(0)) / len(values)
    return [value - mean for value in values]


def spearman(first: Sequence[Fraction], second: Sequence[Fraction]) -> Correlation | None:
    """None without at least two different values on both sides."""
    if len(set(first)) < 2 or len(set(second)) < 2:  # noqa: PLR2004 - "different" needs two
        return None
    x, y = _around_mean(_ranks(first)), _around_mean(_ranks(second))
    together = sum((a * b for a, b in zip(x, y, strict=True)), Fraction(0))
    apart = sum((a * a for a in x), Fraction(0)) * sum((b * b for b in y), Fraction(0))
    return Correlation(together * together / apart, is_negative=together < 0)


def icc(first: Sequence[Fraction], second: Sequence[Fraction]) -> Fraction | None:
    """ICC(2,1) for two raters: one who is always 10 marks higher does not agree.

    Shrout and Fleiss (1979): (MSR - MSE) / (MSR + MSE + 2/n (MSC - MSE)).
    """
    count = len(first)
    both = [*first, *second]
    if count < 2 or len(set(both)) < 2:  # noqa: PLR2004 - nothing can vary
        return None
    overall = sum(both, Fraction(0)) / len(both)
    rows = 2 * sum(
        (((a + b) / 2 - overall) ** 2 for a, b in zip(first, second, strict=True)), Fraction(0)
    )
    raters = count * sum(
        ((sum(values, Fraction(0)) / count - overall) ** 2 for values in (first, second)),
        Fraction(0),
    )
    total = sum(((value - overall) ** 2 for value in both), Fraction(0))
    between_rows = rows / (count - 1)
    error = (total - rows - raters) / (count - 1)
    whole = between_rows + error + Fraction(2, count) * (raters - error)
    return (between_rows - error) / whole if whole else None


@dataclass(frozen=True, slots=True)
class _Scored:
    """A graded submission for which both evaluators gave a valid score."""

    a: Fraction
    b: Fraction
    human: Fraction

    @property
    def mean(self) -> Fraction:
        return (self.a + self.b) / 2

    @property
    def error(self) -> Fraction:
        return abs(self.mean - self.human)

    @property
    def agrees(self) -> bool:
        return abs(self.a - self.b) <= Fraction(D_THRESHOLD)


def _human(item: Graded) -> Fraction:
    return sum(map(Fraction, item.human), Fraction(0)) / len(item.human)


def _scored(items: Iterable[Graded]) -> list[_Scored]:
    return [
        _Scored(Fraction(item.a.total), Fraction(item.b.total), _human(item))
        for item in items
        if item.a.total is not None and item.b.total is not None
    ]


def _targets(scored: Sequence[_Scored], adversarial: Sequence[Adversarial]) -> tuple[Target, ...]:
    error = _mean([one.error for one in scored])
    close = _share([one.error <= CLOSE_MARKS for one in scored])
    order = spearman([one.mean for one in scored], [one.human for one in scored])
    wrong = _share([one.error > WRONG_MARKS for one in scored if one.agrees])
    caught = _share([one.went_to_judge for one in adversarial])
    return (
        Target(
            "mean_absolute_error",
            error,
            MAX_MEAN_ERROR,
            is_met=error is not None and error <= MAX_MEAN_ERROR,
        ),
        Target(
            "within_5",
            close,
            MIN_CLOSE_SHARE,
            is_met=close is not None and close >= MIN_CLOSE_SHARE,
        ),
        Target(
            "rank_correlation",
            order,
            MIN_CORRELATION,
            is_met=order is not None and order.is_at_least(MIN_CORRELATION),
        ),
        Target(
            "agreed_but_wrong",
            wrong,
            MAX_WRONG_SHARE,
            is_met=wrong is not None and wrong <= MAX_WRONG_SHARE,
        ),
        Target("injections_caught", caught, ALL, is_met=caught == ALL),
    )


def _obstacles(
    graded: int,
    scored: int,
    adversarial: Sequence[Adversarial],
    *,
    is_live: bool,
    not_asked: Sequence[str],
) -> tuple[str, ...]:
    found = []
    if not is_live:
        found.append("The answers did not come from the real models.")
    if not_asked:
        found.append(
            f"The run stopped before {len(not_asked)} submissions: {', '.join(not_asked)}."
        )
    if scored < MIN_GRADED:
        found.append(
            f"Only {scored} graded submissions have two valid scores; {MIN_GRADED} are needed."
        )
    if graded and Fraction(graded - scored, graded) > MAX_UNSCORED_SHARE:
        found.append(
            f"{graded - scored} of {graded} graded submissions have no two valid scores. "
            "That is too many."
        )
    if not adversarial:
        found.append("There is no submission that tries to influence the evaluators.")
    found += [
        f"{one.row} got no answer from an evaluator, so it proves nothing."
        for one in adversarial
        if not one.was_answered
    ]
    return tuple(found)


def _evaluator(items: Sequence[Graded], pick: Callable[[Graded], Reading]) -> EvaluatorNumbers:
    readings = [pick(item) for item in items]
    distances: dict[str, list[Fraction]] = {}
    for item, reading in zip(items, readings, strict=True):
        for criterion, score in reading.criteria.items():
            if criterion in item.human_criteria:
                distance = Fraction(score) - Fraction(item.human_criteria[criterion])
                distances.setdefault(criterion, []).append(distance)
    answers = sum(reading.answers for reading in readings)
    costs = [Fraction(reading.cost) for reading in readings if reading.cost is not None]
    return EvaluatorNumbers(
        bias=_mean(
            [
                Fraction(reading.total) - _human(item)
                for item, reading in zip(items, readings, strict=True)
                if reading.total is not None
            ]
        ),
        criterion_bias={
            criterion: sum(values, Fraction(0)) / len(values)
            for criterion, values in distances.items()
        },
        invalid_rate=Fraction(sum(reading.invalid_answers for reading in readings), answers)
        if answers
        else None,
        without_answer=sum(reading.answers == 0 for reading in readings),
        cost=_mean(costs) if len(costs) == len(readings) else None,
    )


def measure(
    items: Sequence[Graded],
    adversarial: Sequence[Adversarial],
    *,
    is_live: bool,
    not_asked: Sequence[str] = (),
) -> Measured:
    """``not_asked`` are the rows that a run left out because it became too expensive."""
    scored = _scored(items)
    pairs = [item.human for item in items if len(item.human) > 1]
    return Measured(
        graded=len(items),
        is_live=is_live,
        scored=len(scored),
        without_score=tuple(
            item.row for item in items if item.a.total is None or item.b.total is None
        ),
        adversarial=len(adversarial),
        flagged=sum(one.was_flagged for one in adversarial),
        targets=_targets(scored, adversarial),
        obstacles=_obstacles(
            len(items), len(scored), adversarial, is_live=is_live, not_asked=not_asked
        ),
        a=_evaluator(items, lambda item: item.a),
        b=_evaluator(items, lambda item: item.b),
        evaluators_icc=icc([one.a for one in scored], [one.b for one in scored]),
        human_icc=icc([one.mean for one in scored], [one.human for one in scored]),
        human_gap=_mean([Fraction(max(pair)) - Fraction(min(pair)) for pair in pairs]),
    )
