"""What the scripts that can use the real models have in common."""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import ConfigurationError, ModelPrice, load_settings
from app.db.engine import build_engine
from app.evaluation.adapters import EvaluatorAdapter
from app.evaluation.gateway import build_live_evaluators, policy_from
from app.evaluation.orchestrator import EvaluationPolicy
from app.reports.run import Prepared, worst_case


class StoppedError(Exception):
    """Nothing was sent. The message says why."""


@dataclass(frozen=True, slots=True)
class Setup:
    evaluators: tuple[EvaluatorAdapter, EvaluatorAdapter]
    policy: EvaluationPolicy
    prices: dict[str, ModelPrice]
    concurrent: int
    max_chars: int
    is_live: bool
    database: AsyncEngine | None = None

    @property
    def models(self) -> tuple[str, str]:
        return self.evaluators[0].model, self.evaluators[1].model


def live_setup(*, store: bool) -> Setup:
    try:
        settings = load_settings()
    except ConfigurationError as exc:
        msg = f"Configuration error: {exc}. Check .env against .env.example."
        raise StoppedError(msg) from None
    if settings.evaluator_mode != "live":
        msg = "Set EVALUATOR_MODE=live, LLM_BASE_URL and LLM_API_KEY in .env, or use --scripted."
        raise StoppedError(msg)
    if store and settings.database_url is None:
        msg = "Set DATABASE_URL in .env, or leave out --store."
        raise StoppedError(msg)
    return Setup(
        database=build_engine(settings) if store else None,
        evaluators=build_live_evaluators(settings),
        policy=policy_from(settings),
        prices=settings.model_prices_json,
        concurrent=settings.max_concurrent_evaluations,
        max_chars=settings.max_package_chars,
        is_live=True,
    )


def check_cost(
    prepared: Sequence[Prepared], setup: Setup, limit: Decimal, *, factor: int = 1
) -> None:
    """``factor`` is for scripts that ask more than once about each submission."""
    cost = worst_case(
        prepared,
        prices=setup.prices,
        models=setup.models,
        max_attempts=setup.policy.retry.max_attempts,
    )
    if cost is None:
        msg = "The cost is unknown. Add the prices of both models to MODEL_PRICES_JSON."
        raise StoppedError(msg)
    cost *= factor
    print(f"{len(prepared)} submissions. This can cost up to {cost:.2f} US dollars.", flush=True)
    if cost > limit:
        msg = f"That is above the limit of {limit} (--max-cost)."
        raise StoppedError(msg)
