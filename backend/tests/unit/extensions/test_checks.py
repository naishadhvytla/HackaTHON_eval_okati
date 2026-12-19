"""The extra checks. Whatever they find, they can only send a project to a judge (DEC-05)."""

import itertools
from dataclasses import replace
from decimal import Decimal

import pytest

from app.evaluation.routing import Route, route
from app.extensions import checks
from app.extensions.checks import ExtraChecks, extra_reasons, quotes_in
from app.package.models import FrozenPackage
from app.verification.decide import decide
from app.verification.gates import validate_output
from app.verification.models import EvaluatorOutput
from app.verification.outcomes import Completed
from tests.support.builders import A80, A82, B85, B85_01, raw_output, sample_package

ALL = ExtraChecks(quotes=True, weak_evidence=True, cut_off=Decimal(83))


@pytest.fixture
def package() -> FrozenPackage:
    return sample_package()


def output(
    package: FrozenPackage, scores: dict[str, str] = A82, **first: object
) -> EvaluatorOutput:
    """A valid answer. ``first`` changes its first criterion."""
    validation = validate_output(raw_output(scores), package.rubric, package.evidence_ids)
    assert validation.is_valid
    made = validation.output
    assert made is not None
    changed = made.criteria[0].model_copy(update=first)
    return made.model_copy(update={"criteria": (changed, *made.criteria[1:])})


def reasons(
    package: FrozenPackage, extra: ExtraChecks, a: EvaluatorOutput | None, b: EvaluatorOutput | None
) -> list[str]:
    return [str(reason) for reason in extra_reasons(extra, package, a, b)]


def quoted(package: FrozenPackage, text: str) -> EvaluatorOutput:
    """Evaluator A gives this reason for its first criterion and names the first evidence unit."""
    unit = package.units[0].unit_id
    return output(package, justification=text, evidence_refs=(unit,))


# ---------------------------------------------------------------- quotes
@pytest.mark.parametrize(
    ("text", "found"),
    [
        ('It says "the wait fell a lot" and more.', ["the wait fell a lot"]),
        ("It says “the wait fell” and “it was short now”.", ["the wait fell", "it was short now"]),
        ("«le temps a baissé»", ["le temps a baissé"]),
        ('A "Strong" idea with a "clear plan".', []),  # one or two words are no quotation
        ("It doesn't say how it's done, and that's all.", []),  # these are apostrophes
        ('"the first part ... and the last part"', ["the first part", "and the last part"]),
        ('An opening " that never ends', []),
        ('The 5" screen and "words that nobody wrote" here', ["words that nobody wrote"]),
    ],
)
def test_what_counts_as_a_quotation(text: str, found: list[str]) -> None:
    assert list(quotes_in(text)) == found


def test_a_real_quotation_is_found_in_the_evidence(package: FrozenPackage) -> None:
    words = package.units[0].text.split()
    real = " ".join(words[:6])
    for text in (real, real.upper(), real.replace(" ", "\u00a0\n"), f"{real},", f"**{real}**"):
        a = quoted(package, f"The team writes “{text}”, which is clear.")
        assert reasons(package, ExtraChecks(quotes=True), a, None) == []


def test_an_invented_quotation_goes_to_a_judge(package: FrozenPackage) -> None:
    criterion = package.rubric.criteria[0].criterion_id
    a = quoted(package, 'The team writes "we asked two thousand people".')
    assert reasons(package, ExtraChecks(quotes=True), a, output(package)) == [
        f"QUOTE_NOT_FOUND:{criterion}"
    ]
    # Both evaluators, one reason.
    assert len(reasons(package, ExtraChecks(quotes=True), a, a)) == 1


def test_a_quotation_has_to_be_in_the_evidence_that_is_named(package: FrozenPackage) -> None:
    other = package.units[1]
    real = " ".join(other.text.split()[:6])
    wrong_place = quoted(package, f'It says "{real}".')
    assert len(reasons(package, ExtraChecks(quotes=True), wrong_place, None)) == 1
    right_place = output(
        package, justification=f'It says "{real}".', evidence_refs=(other.unit_id,)
    )
    assert reasons(package, ExtraChecks(quotes=True), right_place, None) == []


def test_an_evaluator_may_quote_what_it_was_asked(package: FrozenPackage) -> None:
    for asked in (package.problem_statement, package.rubric.criteria[0].bands[0].description):
        words = " ".join(asked.split()[:4])
        assert reasons(package, ExtraChecks(quotes=True), quoted(package, f'"{words}"'), None) == []


def test_a_quotation_may_go_over_two_units_that_are_both_named(package: FrozenPackage) -> None:
    first, second = package.units[:2]
    across = f"{' '.join(first.text.split()[-3:])} {' '.join(second.text.split()[:3])}"
    both = (first.unit_id, second.unit_id)
    made = output(package, justification=f'"{across}"', evidence_refs=both)
    assert reasons(package, ExtraChecks(quotes=True), made, None) == []
    assert (
        len(reasons(package, ExtraChecks(quotes=True), quoted(package, f'"{across}"'), None)) == 1
    )


def test_a_part_of_a_word_is_no_quotation(package: FrozenPackage) -> None:
    words = package.units[0].text.split()
    cut = " ".join(words[:5])[:-1]
    assert cut.split()[-1] != words[4]
    assert len(reasons(package, ExtraChecks(quotes=True), quoted(package, f'"{cut}"'), None)) == 1


# ---------------------------------------------------------------- weak evidence
def test_too_little_evidence_matters_only_for_a_heavy_criterion(package: FrozenPackage) -> None:
    weak = {"insufficient_evidence": True, "insufficient_evidence_reason": "There is no test."}
    heavy = max(package.rubric.criteria, key=lambda criterion: criterion.max_marks)
    light = min(package.rubric.criteria, key=lambda criterion: criterion.max_marks)
    assert heavy.max_marks >= checks.HEAVY_MARKS > light.max_marks
    made = output(package)

    def with_weak(criterion_id: str) -> EvaluatorOutput:
        criteria = tuple(
            one.model_copy(update=weak) if one.criterion_id == criterion_id else one
            for one in made.criteria
        )
        return made.model_copy(update={"criteria": criteria})

    extra = ExtraChecks(weak_evidence=True)
    expected = [f"WEAK_EVIDENCE:{heavy.criterion_id}"]
    assert reasons(package, extra, made, with_weak(heavy.criterion_id)) == expected
    assert reasons(package, extra, with_weak(heavy.criterion_id), None) == expected
    assert reasons(package, extra, with_weak(light.criterion_id), made) == []


# ---------------------------------------------------------------- near a limit that matters
@pytest.mark.parametrize(
    ("cut_off", "is_near"),
    # The mean of 82 and 85 is 83.5.
    [("83.5", True), ("81.5", True), ("85.5", True), ("81.4", False), ("85.6", False)],
)
def test_a_mean_within_two_marks_of_the_limit_goes_to_a_judge(
    package: FrozenPackage, cut_off: str, is_near: bool
) -> None:
    extra = ExtraChecks(cut_off=Decimal(cut_off))
    found = reasons(package, extra, output(package, A82), output(package, B85))
    assert found == (["NEAR_CUT_OFF"] if is_near else [])


def test_without_two_scores_there_is_no_mean(package: FrozenPackage) -> None:
    assert reasons(package, ExtraChecks(cut_off=Decimal(83)), output(package), None) == []


# ---------------------------------------------------------------- what no extension can do
def test_nothing_is_checked_while_everything_is_switched_off(package: FrozenPackage) -> None:
    a = quoted(package, 'It says "we asked two thousand people".')
    assert reasons(package, ExtraChecks(), a, a) == []
    assert ExtraChecks().names == ()
    assert ALL.names == ("quotes", "weak_evidence", "cut_off")


@pytest.mark.parametrize("broken", ["_quotes", "_weak_evidence", "_cut_off"])
def test_a_check_that_breaks_sends_the_project_to_a_judge(
    package: FrozenPackage, monkeypatch: pytest.MonkeyPatch, broken: str
) -> None:
    def fails(*_: object) -> list[object]:
        msg = "a defect"
        raise RuntimeError(msg)

    monkeypatch.setattr(checks, broken, fails)
    found = reasons(package, replace(ALL, cut_off=Decimal(10)), output(package), output(package))
    assert found == [f"EXTENSION_FAILED:{broken.removeprefix('_')}"]


@pytest.mark.parametrize(("a", "b"), list(itertools.product([A80, A82, None], [B85, B85_01, None])))
def test_no_extension_ever_turns_a_review_into_a_score(
    package: FrozenPackage, a: dict[str, str] | None, b: dict[str, str] | None
) -> None:
    raws = [raw_output(scores) if scores else "nothing" for scores in (a, b)]
    validations = [validate_output(raw, package.rubric, package.evidence_ids) for raw in raws]
    first, second = (Completed(one) for one in validations)
    verification = decide(first, second, package.rubric)
    outputs = [one.output if one.is_valid else None for one in validations]

    def routed(extra: ExtraChecks) -> Route:
        decision = route(
            verification,
            submission_supported=True,
            budget_blocked=False,
            auto_finalization_enabled=True,
            escalations=extra_reasons(extra, package, *outputs),
        )
        if decision.route is Route.AUTO_FINALIZE:
            assert decision.final_score == verification.final_score
        return decision.route

    core = routed(ExtraChecks())
    for extra in (
        ExtraChecks(quotes=True),
        ExtraChecks(weak_evidence=True),
        ExtraChecks(cut_off=Decimal(50)),
        ALL,
    ):
        if core is Route.MANUAL_REVIEW:
            assert routed(extra) is Route.MANUAL_REVIEW
