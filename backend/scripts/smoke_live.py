"""Live smoke test: one real evaluation of the synthetic fixture package. Never run in CI.

Run from backend/ with a live .env:  uv run python -m scripts.smoke_live

It sends only the synthetic campus-queue package (no student data). It prints the decision,
the attempts and the reported models. It never prints the key or the prompt.
"""

import asyncio
import sys
from pathlib import Path
from typing import Final

from app import config
from app.config import Settings
from app.evaluation.gateway import ClientFactory, build_client, build_live_evaluators, policy_from
from app.evaluation.orchestrator import JobEvaluation, evaluate
from app.package.models import load_package

FIXTURE: Final = (
    Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "packages" / "campus_queue.json"
)


async def run_smoke(
    settings: Settings, client_factory: ClientFactory = build_client
) -> JobEvaluation:
    evaluator_a, evaluator_b = build_live_evaluators(settings, client_factory)
    return await evaluate(
        load_package(FIXTURE), evaluator_a, evaluator_b, policy=policy_from(settings)
    )


def summarize(job: JobEvaluation) -> str:
    verification = job.verification
    score = "-" if verification.final_score is None else str(verification.final_score)
    lines = [
        f"Package {job.package_hash}  prompt {job.prompt_version}",
        f"Decision {verification.decision.value}  final score {score}",
        "Reasons " + (", ".join(str(r) for r in verification.reasons) or "none"),
    ]
    lines.extend(
        f"  {slot} attempt {a.attempt}: {a.outcome}, {a.latency_ms} ms, "
        f"model {a.reported_model or '-'}, tokens {a.prompt_tokens}/{a.completion_tokens}, "
        f"mode {a.mode or '-'}"
        for slot, run in (("A", job.run_a), ("B", job.run_b))
        for a in run.attempts
    )
    return "\n".join(lines)


def load_settings() -> Settings:
    return config.load_settings()


def main() -> int:
    try:
        settings = load_settings()
    except config.ConfigurationError as exc:
        print(f"Configuration error: {exc}. Check .env against .env.example.")
        return 2
    if settings.evaluator_mode != "live":
        print(
            "Set EVALUATOR_MODE=live, LLM_BASE_URL and LLM_API_KEY in .env to run the smoke test."
        )
        return 2
    print(summarize(asyncio.run(run_smoke(settings))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
