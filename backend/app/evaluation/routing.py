"""Monotone, escalate-only routing of one evaluation job (FR-05, FR-11, BD-14, DEC-07).

``route`` combines the verification result with the system gates:
- UNSUPPORTED: the submission is never given an AI score.
- BUDGET_CAP: the job was never sent.
- VERIFICATION_MISSING: no verification result exists, so fail closed.
- AUTO_FINALIZATION_ENABLED: defaults to false until an accepted benchmark run exists.
- escalations: later extensions may add reasons.

Every input can only add reasons. The route is AUTO_FINALIZE only if verification decided
AUTO_FINALIZED and nothing was added, so no input can turn MANUAL_REVIEW into AUTO_FINALIZE.
AUTO_FINALIZATION_DISABLED is recorded only when the switch is the sole blocker, so it always
means: this job would otherwise have been auto-finalized.
"""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from app.verification.decide import Decision, VerificationResult
from app.verification.reasons import Reason, ReasonCode


class Route(StrEnum):
    """Where a job goes next."""

    AUTO_FINALIZE = "AUTO_FINALIZE"
    MANUAL_REVIEW = "MANUAL_REVIEW"


@dataclass(frozen=True, slots=True)
class RoutingDecision:
    route: Route
    reasons: tuple[Reason, ...]
    final_score: Decimal | None
    method: str | None

    def __post_init__(self) -> None:
        auto = self.route is Route.AUTO_FINALIZE
        if auto == bool(self.reasons):
            msg = (
                "an AUTO_FINALIZE route has no reasons; "
                "a MANUAL_REVIEW route has at least one reason"
            )
            raise ValueError(msg)
        has_score = self.final_score is not None and self.method is not None
        no_score = self.final_score is None and self.method is None
        if (auto and not has_score) or (not auto and not no_score):
            msg = "a final score and method exist only on an AUTO_FINALIZE route"
            raise ValueError(msg)


def _require_bool(name: str, value: object) -> None:
    """Refuse anything but a real bool: a config string such as "false" is truthy."""
    if not isinstance(value, bool):
        msg = f"{name} must be a bool, got {type(value).__name__}"
        raise TypeError(msg)


def _base_reasons(
    verification: VerificationResult | None,
    *,
    submission_supported: bool,
    budget_blocked: bool,
) -> list[Reason]:
    if not submission_supported:
        reasons = [Reason(ReasonCode.UNSUPPORTED)]
    elif budget_blocked:
        reasons = [Reason(ReasonCode.BUDGET_CAP)]
    elif verification is None:
        return [Reason(ReasonCode.VERIFICATION_MISSING)]
    else:
        return list(verification.reasons)
    if verification is not None:
        # An unsupported or budget-blocked job should never have been evaluated.
        reasons.append(Reason(ReasonCode.DATA_INCONSISTENT))
    return reasons


def route(
    verification: VerificationResult | None,
    *,
    submission_supported: bool,
    budget_blocked: bool,
    auto_finalization_enabled: bool,
    escalations: tuple[Reason, ...] = (),
) -> RoutingDecision:
    """Return AUTO_FINALIZE with the final score, or MANUAL_REVIEW with every reason."""
    _require_bool("submission_supported", submission_supported)
    _require_bool("budget_blocked", budget_blocked)
    _require_bool("auto_finalization_enabled", auto_finalization_enabled)
    reasons = _base_reasons(
        verification, submission_supported=submission_supported, budget_blocked=budget_blocked
    )
    reasons.extend(escalations)
    if (
        verification is not None
        and not reasons
        and verification.decision is Decision.AUTO_FINALIZED
    ):
        if auto_finalization_enabled:
            return RoutingDecision(
                route=Route.AUTO_FINALIZE,
                reasons=(),
                final_score=verification.final_score,
                method=verification.method,
            )
        reasons.append(Reason(ReasonCode.AUTO_FINALIZATION_DISABLED))
    return RoutingDecision(
        route=Route.MANUAL_REVIEW, reasons=tuple(reasons), final_score=None, method=None
    )
