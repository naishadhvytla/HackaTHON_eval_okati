"""Property tests: nothing doubtful ever reaches AUTO (INV-01 to INV-04, INV-07, INV-11).

Rubrics are random (1 to 8 criteria, marks in tenths, totalling exactly 100). Score pairs are
either close together (so the AUTO path is exercised) or independent.
"""

import math
from decimal import Decimal
from fractions import Fraction

from hypothesis import given
from hypothesis import strategies as st

from app.evaluation.routing import Route, RoutingDecision, route
from app.verification.decide import D_THRESHOLD, Decision, VerificationResult, decide
from app.verification.models import Criterion, Rubric
from app.verification.outcomes import Completed, EvaluatorOutcome, Failed, FailureKind, Missing
from app.verification.reasons import Reason, ReasonCode
from tests.support.builders import completed

Scores = dict[str, Decimal]


@st.composite
def rubrics(draw: st.DrawFn) -> Rubric:
    count = draw(st.integers(min_value=1, max_value=8))
    cuts = draw(
        st.lists(
            st.integers(min_value=1, max_value=999),
            min_size=count - 1,
            max_size=count - 1,
            unique=True,
        )
    )
    points = [0, *sorted(cuts), 1000]
    marks = [Decimal(points[i + 1] - points[i]) / 10 for i in range(count)]
    return Rubric(
        rubric_id="R",
        version="R@1",
        criteria=tuple(
            Criterion(criterion_id=f"C{i}", name=f"Criterion {i}", max_marks=m)
            for i, m in enumerate(marks, start=1)
        ),
    )


@st.composite
def cases(draw: st.DrawFn) -> tuple[Rubric, Scores, Scores]:
    rubric = draw(rubrics())
    close = draw(st.booleans())
    a: Scores = {}
    b: Scores = {}
    for c in rubric.criteria:
        a[c.criterion_id] = draw(st.decimals(min_value=0, max_value=c.max_marks, places=2))
        if close:
            delta = draw(st.decimals(min_value=-2, max_value=2, places=2))
            b[c.criterion_id] = min(max(a[c.criterion_id] + delta, Decimal(0)), c.max_marks)
        else:
            b[c.criterion_id] = draw(st.decimals(min_value=0, max_value=c.max_marks, places=2))
    return rubric, a, b


gap_limits = st.decimals(min_value=Decimal("0.01"), max_value=Decimal("0.99"), places=2)


def outcome(rubric: Rubric, scores: Scores, *, injection: bool = False) -> Completed:
    return completed(
        scores,
        rubric,
        rubric_version=rubric.version,
        suspected_injection=injection,
        injection_reason="flagged" if injection else None,
    )


def half_up_mean(sa: Decimal, sb: Decimal) -> Decimal:
    """An independent oracle: half-up rounding of the mean to one decimal, via Fraction."""
    tenths = math.floor((Fraction(sa) + Fraction(sb)) / 2 * 10 + Fraction(1, 2))
    return Decimal(tenths) / 10


@given(cases(), gap_limits)
def test_swapping_a_and_b_never_changes_the_outcome(
    case: tuple[Rubric, Scores, Scores], gap_limit: Decimal
) -> None:
    rubric, a, b = case
    forward = decide(outcome(rubric, a), outcome(rubric, b), rubric, gap_limit=gap_limit)
    backward = decide(outcome(rubric, b), outcome(rubric, a), rubric, gap_limit=gap_limit)
    assert forward.decision is backward.decision
    assert forward.final_score == backward.final_score
    assert forward.comparison is not None
    assert backward.comparison is not None
    assert forward.comparison.d == backward.comparison.d
    assert [str(r) for r in forward.reasons] == [str(r) for r in backward.reasons]


@given(cases(), gap_limits)
def test_auto_if_and_only_if_d_and_every_gap_are_within_limits(
    case: tuple[Rubric, Scores, Scores], gap_limit: Decimal
) -> None:
    rubric, a, b = case
    result = decide(outcome(rubric, a), outcome(rubric, b), rubric, gap_limit=gap_limit)
    assert result.comparison is not None
    within = result.comparison.d <= D_THRESHOLD and all(
        g.gap <= gap_limit * g.max_marks for g in result.comparison.gaps
    )
    assert (result.decision is Decision.AUTO_FINALIZED) is within
    if result.comparison.d > D_THRESHOLD:
        assert result.decision is Decision.MANUAL_REVIEW


@given(cases())
def test_final_score_is_the_half_up_mean_rounded_once(case: tuple[Rubric, Scores, Scores]) -> None:
    rubric, a, b = case
    result = decide(outcome(rubric, a), outcome(rubric, b), rubric)
    if result.decision is Decision.AUTO_FINALIZED:
        assert result.comparison is not None
        assert result.final_score == half_up_mean(result.comparison.sa, result.comparison.sb)
        assert result.final_score is not None
        assert result.final_score.as_tuple().exponent == -1
    else:
        assert result.final_score is None


@given(
    cases(),
    st.sampled_from(["missing", "failed", "invalid"]),
    st.sampled_from(FailureKind),
    st.booleans(),
)
def test_failed_missing_or_invalid_never_auto_finalizes(
    case: tuple[Rubric, Scores, Scores], broken: str, kind: FailureKind, broken_is_a: bool
) -> None:
    rubric, a, b = case
    bad: EvaluatorOutcome
    if broken == "missing":
        bad = Missing()
    elif broken == "failed":
        bad = Failed(kind)
    else:
        first = rubric.criteria[0].criterion_id
        bad = outcome(rubric, {k: v for k, v in a.items() if k != first})
    good = outcome(rubric, b)
    result = decide(bad, good, rubric) if broken_is_a else decide(good, bad, rubric)
    assert result.decision is Decision.MANUAL_REVIEW
    assert result.final_score is None
    assert result.comparison is None


@given(cases(), st.sampled_from(["prescan", "a", "b"]))
def test_any_injection_flag_never_auto_finalizes(
    case: tuple[Rubric, Scores, Scores], source: str
) -> None:
    rubric, a, b = case
    result = decide(
        outcome(rubric, a, injection=source == "a"),
        outcome(rubric, b, injection=source == "b"),
        rubric,
        prescan_flags=("phrase",) if source == "prescan" else (),
    )
    assert result.decision is Decision.MANUAL_REVIEW
    expected = {"prescan": "INJECTION_PRESCAN", "a": "INJECTION_FLAG_A", "b": "INJECTION_FLAG_B"}
    assert expected[source] in [str(r) for r in result.reasons]


verifications = st.one_of(
    st.none(),
    cases().map(lambda c: decide(outcome(c[0], c[1]), outcome(c[0], c[2]), c[0])),
)


@given(verifications, st.booleans(), st.booleans(), st.booleans(), st.booleans())
def test_routing_is_auto_only_when_everything_allows_it(
    verification: VerificationResult | None,
    supported: bool,
    blocked: bool,
    enabled: bool,
    escalate: bool,
) -> None:
    escalations = (Reason(ReasonCode.INJECTION_PRESCAN, "ext"),) if escalate else ()
    decision = route(
        verification,
        submission_supported=supported,
        budget_blocked=blocked,
        auto_finalization_enabled=enabled,
        escalations=escalations,
    )
    if decision.route is Route.AUTO_FINALIZE:
        assert verification is not None
        assert verification.decision is Decision.AUTO_FINALIZED
        assert supported
        assert not blocked
        assert enabled
        assert not escalate
        assert decision.final_score == verification.final_score
    else:
        assert decision.final_score is None


@given(
    verifications,
    st.sampled_from(["unsupported", "budget_blocked", "auto_disabled"]),
)
def test_restricting_any_routing_input_always_gives_review(
    verification: VerificationResult | None, restriction: str
) -> None:
    decision = route(
        verification,
        submission_supported=restriction != "unsupported",
        budget_blocked=restriction == "budget_blocked",
        auto_finalization_enabled=restriction != "auto_disabled",
    )
    assert decision.route is Route.MANUAL_REVIEW
    assert decision.final_score is None


@given(verifications, st.booleans(), st.booleans(), st.booleans())
def test_routing_is_monotone_an_added_escalation_never_turns_review_into_auto(
    verification: VerificationResult | None, supported: bool, blocked: bool, enabled: bool
) -> None:
    def routed(escalations: tuple[Reason, ...]) -> RoutingDecision:
        return route(
            verification,
            submission_supported=supported,
            budget_blocked=blocked,
            auto_finalization_enabled=enabled,
            escalations=escalations,
        )

    before = routed(())
    after = routed((Reason(ReasonCode.INJECTION_PRESCAN),))
    assert after.route is Route.MANUAL_REVIEW
    # Every reason survives the escalation, except AUTO_FINALIZATION_DISABLED, which is recorded
    # only when the switch is the sole blocker ("this would have been auto-finalized").
    disabled = str(Reason(ReasonCode.AUTO_FINALIZATION_DISABLED))
    assert set(map(str, before.reasons)) - {disabled} <= set(map(str, after.reasons))
