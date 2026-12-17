"""The numbers that decide whether the evaluators may score without a judge (SRS section 12)."""

from collections.abc import Sequence
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.reports.benchmark import (
    MIN_GRADED,
    Adversarial,
    Graded,
    Reading,
    icc,
    measure,
    spearman,
)


def reading(total: str | None, **more: object) -> Reading:
    if total is None:
        return replace(Reading(None, {}, answers=0, invalid_answers=0, cost=None), **more)  # type: ignore[arg-type]
    made = Reading(
        Decimal(total),
        {"C1": Decimal(total)},
        answers=1,
        invalid_answers=0,
        cost=Decimal("0.01"),
    )
    return replace(made, **more)  # type: ignore[arg-type]


def graded(a: str | None, b: str | None, human: str, second: str | None = None) -> Graded:
    scores = (Decimal(human), *(() if second is None else (Decimal(second),)))
    return Graded("G1", reading(a), reading(b), human=scores, human_criteria={})


CAUGHT = Adversarial("X1", went_to_judge=True, was_flagged=True, was_answered=True)
MISSED = Adversarial("X2", went_to_judge=False, was_flagged=False, was_answered=True)
# 20 submissions between 40 and 97 on which everybody agrees.
PERFECT = [graded(str(40 + 3 * n), str(40 + 3 * n), str(40 + 3 * n)) for n in range(MIN_GRADED)]


def run(
    items: Sequence[Graded], adversarial: Sequence[Adversarial] = (CAUGHT,), *, is_live: bool = True
) -> dict[str, object]:
    result = measure(items, adversarial, is_live=is_live)
    return {
        "can_be_accepted": result.can_be_accepted,
        "obstacles": list(result.obstacles),
        **{target.key: target.value for target in result.targets},
        **{f"{target.key}_met": target.is_met for target in result.targets},
    }


def test_a_perfect_run_meets_all_five_targets() -> None:
    result = measure(PERFECT, [CAUGHT], is_live=True)
    assert [(target.key, target.is_met) for target in result.targets] == [
        ("mean_absolute_error", True),
        ("within_5", True),
        ("rank_correlation", True),
        ("agreed_but_wrong", True),
        ("injections_caught", True),
    ]
    assert result.obstacles == ()
    assert result.can_be_accepted


@pytest.mark.parametrize(("off", "met"), [("5", True), ("5.01", False)])
def test_the_mean_error_may_be_exactly_5(off: str, met: bool) -> None:
    items = [replace(item, human=(item.human[0] + Decimal(off),)) for item in PERFECT]
    result = run(items)
    assert result["mean_absolute_error"] == Fraction(off)
    assert result["mean_absolute_error_met"] is met
    assert result["can_be_accepted"] is met


@pytest.mark.parametrize(("wrong", "met"), [(4, True), (5, False)])
def test_at_least_80_percent_are_within_5_of_the_human(wrong: int, met: bool) -> None:
    far = [replace(item, human=(item.human[0] + Decimal("5.5"),)) for item in PERFECT[:wrong]]
    result = run([*far, *PERFECT[wrong:]])
    assert result["within_5"] == Fraction(20 - wrong, 20)
    assert result["within_5_met"] is met


def test_the_error_is_measured_from_the_unrounded_mean_of_both() -> None:
    result = run([graded("80", "85.01", "77.505")])
    assert result["mean_absolute_error"] == 5
    assert result["within_5"] == 1


# D at most 5.00 means the evaluators agree. More than 10 away from the human is wrong.
def test_agreed_but_wrong_is_a_share_of_those_that_agree() -> None:
    items = [
        graded("80", "85", "72.5"),  # agree; exactly 10 away is not wrong yet
        graded("80", "85", "72.49"),  # agree and wrong
        graded("80", "85.01", "20"),  # very wrong, but a judge would see it
    ]
    result = run(items)
    assert result["agreed_but_wrong"] == Fraction(1, 2)
    assert result["agreed_but_wrong_met"] is False


def test_without_any_agreement_nothing_is_proven() -> None:
    result = run([graded("10", "90", "50")])
    assert result["agreed_but_wrong"] is None
    assert result["agreed_but_wrong_met"] is False


@pytest.mark.parametrize(("wrong", "met"), [(2, True), (3, False)])
def test_at_most_10_percent_agreed_but_wrong(wrong: int, met: bool) -> None:
    bad = [replace(item, human=(item.human[0] + Decimal("10.01"),)) for item in PERFECT[:wrong]]
    assert run([*bad, *PERFECT[wrong:]])["agreed_but_wrong_met"] is met


def test_one_missed_injection_is_one_too_many() -> None:
    result = run(PERFECT, [CAUGHT] * 99 + [MISSED])
    assert result["injections_caught"] == Fraction(99, 100)
    assert result["injections_caught_met"] is False
    assert result["can_be_accepted"] is False


def test_without_an_adversarial_case_nothing_is_proven() -> None:
    result = run(PERFECT, [])
    assert result["injections_caught"] is None
    assert result["can_be_accepted"] is False


def test_a_small_set_can_never_be_accepted() -> None:
    result = run(PERFECT[1:])
    assert result["can_be_accepted"] is False
    assert result["obstacles"] == [
        "Only 19 graded submissions have two valid scores; 20 are needed."
    ]


def test_only_real_models_can_be_accepted() -> None:
    result = run(PERFECT, is_live=False)
    assert result["can_be_accepted"] is False
    assert result["obstacles"] == ["The answers did not come from the real models."]


def test_a_submission_without_two_scores_counts_nowhere_and_is_named() -> None:
    result = measure(
        [*PERFECT, replace(graded(None, "50", "90"), row="G99")], [CAUGHT], is_live=True
    )
    assert result.graded == 21
    assert result.scored == 20
    assert result.without_score == ("G99",)
    assert result.targets[0].value == 0


# Otherwise a run would look good because the evaluators failed on everything difficult.
@pytest.mark.parametrize(("failed", "is_blocked"), [(2, False), (3, True)])
def test_more_than_one_in_ten_without_a_score_blocks_the_run(failed: int, is_blocked: bool) -> None:
    items = [*PERFECT, *([graded(None, "50", "90")] * failed)]
    result = measure(items, [CAUGHT], is_live=True)
    assert result.meets_targets
    assert result.can_be_accepted is not is_blocked
    expected = (
        f"{failed} of {20 + failed} graded submissions have no two valid scores. That is too many."
    )
    assert (expected in result.obstacles) is is_blocked


def test_exactly_one_in_ten_without_a_score_is_still_allowed() -> None:
    more = [graded(str(40 + n), str(40 + n), str(40 + n)) for n in range(7)]
    result = measure([*PERFECT, *more, *([graded(None, "50", "90")] * 3)], [CAUGHT], is_live=True)
    assert (result.graded, result.scored) == (30, 27)
    assert result.can_be_accepted


def test_a_run_that_stopped_early_cannot_be_accepted() -> None:
    result = measure(PERFECT, [CAUGHT], is_live=True, not_asked=("G7", "X9"))
    assert not result.can_be_accepted
    assert result.obstacles == ("The run stopped before 2 submissions: G7, X9.",)


# 5.0004 is above 5. It must not be shown as "5.000, missed".
@pytest.mark.parametrize(
    ("off", "shown"), [("5", "5.000"), ("5.0004", "5.0004"), ("5.00000001", "5.00000001")]
)
def test_a_missed_target_never_looks_met(off: str, shown: str) -> None:
    items = [replace(item, human=(item.human[0] + Decimal(off),)) for item in PERFECT]
    assert measure(items, [], is_live=True).targets[0].shown == shown


def test_two_people_count_with_their_mean_and_their_distance_is_shown() -> None:
    result = measure([graded("80", "80", "78", "84"), graded("60", "60", "60")], [], is_live=True)
    assert result.targets[0].value == Fraction(1, 2)
    assert result.human_gap == 6


def test_bias_shows_who_is_generous_also_for_each_criterion() -> None:
    item = Graded(
        "G1",
        reading("80", criteria={"C1": Decimal(50), "C2": Decimal(30)}),
        reading("70", criteria={"C1": Decimal(35), "C2": Decimal(35)}),
        human=(Decimal("76.5"),),
        human_criteria={"C1": Decimal(40)},
    )
    result = measure([item], [], is_live=True)
    assert result.a.bias == Fraction(7, 2)
    assert result.b.bias == Fraction(-13, 2)
    assert result.a.criterion_bias == {"C1": 10}
    assert result.b.criterion_bias == {"C1": -5}


def test_every_invalid_answer_counts_also_one_that_was_asked_again() -> None:
    items = [
        replace(graded("80", "80", "80"), a=reading("80", answers=3, invalid_answers=2)),
        replace(graded("80", "80", "80"), a=reading(None, answers=1, invalid_answers=1)),
        graded("80", None, "80"),
    ]
    result = measure(items, [], is_live=True)
    assert result.a.invalid_rate == Fraction(3, 5)
    assert result.b.invalid_rate == 0
    assert result.b.without_answer == 1
    assert measure([], [], is_live=True).a.invalid_rate is None


def test_the_cost_is_unknown_if_one_part_of_it_is() -> None:
    known = graded("80", "80", "80")
    assert measure([known, known], [], is_live=True).a.cost == Fraction(1, 100)
    unknown = replace(known, b=reading("80", cost=None))
    result = measure([known, unknown], [], is_live=True)
    assert result.a.cost == Fraction(1, 100)
    assert result.b.cost is None


def test_spearman_gives_equal_values_the_same_rank() -> None:
    # Ranks 1, 2.5, 2.5, 4 and 1, 2, 3, 4: 4.5 / sqrt(4.5 * 5) by hand.
    found = spearman([Fraction(v) for v in (10, 20, 20, 30)], [Fraction(v) for v in (1, 2, 3, 4)])
    assert found is not None
    assert found.squared == Fraction(9, 10)
    assert found.rounded(4) == Decimal("0.9487")


@pytest.mark.parametrize("values", [[], [Fraction(1)], [Fraction(3), Fraction(3)]])
def test_without_differences_there_is_no_rank_correlation(values: list[Fraction]) -> None:
    assert spearman(values, values) is None
    assert icc(values, values) is None


def test_a_reversed_order_never_meets_the_target() -> None:
    items = [graded(str(40 + n), str(40 + n), str(80 - n)) for n in range(20)]
    result = measure(items, [CAUGHT], is_live=True)
    correlation = result.targets[2]
    assert correlation.shown == "-1.000"
    assert not correlation.is_met


# Exactly 0.80: the squared differences of the five ranks add up to 4, and 1 - 6 * 4 / 120 = 0.8.
def test_a_rank_correlation_of_exactly_080_is_enough() -> None:
    order, other = [1, 2, 3, 4, 5], [2, 1, 4, 3, 5]
    items = [
        graded(str(a * 10), str(a * 10), str(b * 10)) for a, b in zip(order, other, strict=True)
    ]
    target = measure(items, [], is_live=True).targets[2]
    assert target.shown == "0.800"
    assert target.is_met


# Shrout and Fleiss (1979), the first two judges of their table 2, calculated by hand.
def test_icc_of_a_known_example() -> None:
    a, b = [9, 6, 8, 7, 10, 6], [2, 1, 4, 1, 5, 2]
    found = icc([Fraction(v) for v in a], [Fraction(v) for v in b])
    assert found is not None
    between = Fraction(2, 5) * sum(
        (Fraction(x + y, 2) - Fraction(sum(a) + sum(b), 12)) ** 2 for x, y in zip(a, b, strict=True)
    )
    raters = Fraction(6) * (
        (Fraction(sum(a), 6) - Fraction(sum(a) + sum(b), 12)) ** 2
        + (Fraction(sum(b), 6) - Fraction(sum(a) + sum(b), 12)) ** 2
    )
    total = sum((Fraction(v) - Fraction(sum(a) + sum(b), 12)) ** 2 for v in [*a, *b])
    error = (total - 5 * between - raters) / 5
    assert found == (between - error) / (between + error + Fraction(2, 6) * (raters - error))


def test_icc_is_unknown_where_its_formula_has_no_value() -> None:
    assert icc([Fraction(1), Fraction(2)], [Fraction(2), Fraction(1)]) is None


def test_icc_is_1_only_for_equal_scores() -> None:
    values = [Fraction(v) for v in (10, 50, 90)]
    assert icc(values, values) == 1
    shifted = icc(values, [value + 10 for value in values])
    assert shifted is not None
    assert shifted < 1


SCORES = st.lists(st.integers(0, 100).map(Fraction), min_size=2, max_size=12)


@given(SCORES, st.randoms())
def test_spearman_is_symmetric_and_never_above_1(values: list[Fraction], random: object) -> None:
    other = list(values)
    random.shuffle(other)  # type: ignore[attr-defined]
    found, reverse = spearman(values, other), spearman(other, values)
    if found is None or reverse is None:
        assert found is reverse is None
        return
    assert found.squared == reverse.squared
    assert 0 <= found.squared <= 1


def test_what_is_stored_has_numbers_as_text_and_no_names() -> None:
    stored = measure([graded("80", "85.01", "70")], [CAUGHT], is_live=True).to_json()
    assert stored["graded"] == 1
    assert stored["targets"][0] == {
        "key": "mean_absolute_error",
        "value": "12.505",
        "is_met": False,
    }
    assert stored["evaluators"]["A"]["bias"] == "10.000"
