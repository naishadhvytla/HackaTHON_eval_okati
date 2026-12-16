"""Run the evaluation worker:  cd backend; uv run python -m worker

It needs EVALUATOR_MODE=live, the gateway settings, DATABASE_URL and STORAGE_DIR. In production it
refuses a database login that could rewrite history: use a member of ``dual_lens_app`` (DEC-63).

Ctrl+C (or SIGTERM, on Linux) finishes the running jobs and then stops. A second Ctrl+C stops at
once, and those jobs are recovered when their leases expire.

Exit code 0: stopped normally. 1: the database cannot be reached. 2: refused to start.
"""

import asyncio
import logging
import signal
import sys
from types import FrameType

from openai import AsyncOpenAI
from sqlalchemy.ext.asyncio import AsyncEngine

from app import config as app_config
from app.config import ConfigurationError, Settings
from app.db.engine import build_engine, describe_error, role_problem
from app.evaluation.gateway import build_client, build_live_evaluators, policy_from
from app.intake.github import github_client
from app.intake.storage import FileStorage, open_storage
from worker.runner import WorkerConfig, run_worker

logger = logging.getLogger("dual_lens.worker")


async def _refusal(settings: Settings, engine: AsyncEngine) -> int:
    """Check the database login. Return an exit code, or 0 to go on."""
    try:
        problem = await role_problem(engine)
    except Exception as exc:  # noqa: BLE001 - whatever it is, its text may name the login
        logger.error("the database cannot be reached: %s", describe_error(exc))
        return 1
    if problem is None:
        return 0
    if settings.app_env == "production":
        logger.error("refusing to start: %s; use a member of dual_lens_app", problem)
        return 2
    logger.warning("%s; production refuses this", problem)
    return 0


async def _serve(settings: Settings, engine: AsyncEngine, storage: FileStorage) -> int:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()

    def request_stop(number: int, _frame: FrameType | None) -> None:
        signal.signal(number, signal.SIG_DFL)
        loop.call_soon_threadsafe(stop.set)

    for number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(number, request_stop)

    clients: list[AsyncOpenAI] = []
    github = github_client(settings.github_token)

    def tracked_client(for_settings: Settings) -> AsyncOpenAI:
        clients.append(build_client(for_settings))
        return clients[-1]

    try:
        refused = await _refusal(settings, engine)
        if refused:
            return refused
        config = WorkerConfig(
            evaluators=build_live_evaluators(settings, tracked_client),
            providers=(settings.evaluator_a_provider, settings.evaluator_b_provider),
            storage=storage,
            github=github,
            max_package_chars=settings.max_package_chars,
            policy=policy_from(settings),
            prices=settings.model_prices_json,
            auto_finalization_enabled=settings.auto_finalization_enabled,
            concurrency=settings.max_concurrent_evaluations,
        )
        await run_worker(engine, config, stop)
        return 0
    finally:
        closing = [client.close() for client in clients]
        await asyncio.gather(*closing, github.aclose(), engine.dispose(), return_exceptions=True)


def main() -> int:
    try:
        settings = app_config.load_settings()
        engine = build_engine(settings)
        storage = open_storage(settings.storage_dir)
    except ConfigurationError as exc:
        print(f"Configuration error: {exc}. Check .env against .env.example.")
        return 2
    if settings.evaluator_mode != "live":
        print("The worker calls the real evaluators. Set EVALUATOR_MODE=live in .env to run it.")
        return 2
    # Only this application logs at INFO: the HTTP client would log the gateway's address.
    logging.basicConfig(
        level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    logging.getLogger("dual_lens").setLevel(logging.INFO)
    return asyncio.run(_serve(settings, engine, storage))


if __name__ == "__main__":
    sys.exit(main())
