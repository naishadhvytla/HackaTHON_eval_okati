"""Run the evaluation worker:  cd backend; uv run python -m worker

It needs EVALUATOR_MODE=live, the gateway settings, DATABASE_URL and a place for uploaded files:
STORAGE_DIR, or the Supabase settings. It also sends the queued emails. In production it refuses a
database login that could rewrite history: use a member of ``dual_lens_app`` (DEC-63).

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
from app.db.engine import build_engine
from app.evaluation.gateway import (
    build_client,
    build_live_advisor,
    build_live_evaluators,
    policy_from,
)
from app.intake.github import github_client
from app.intake.storage import FileStorage, open_storage
from app.notifications.mail import Mailer, open_mailer
from app.notifications.outbox import run_mailer
from app.startup import check_login, configure_logging
from worker.runner import WorkerConfig, run_worker

logger = logging.getLogger("dual_lens.worker")


async def _serve(
    settings: Settings, engine: AsyncEngine, storage: FileStorage, mailer: Mailer
) -> int:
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
        refused = await check_login(settings, engine, logger)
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
            advisor=build_live_advisor(settings, tracked_client),
            advisor_enabled=settings.advisor_enabled,
            concurrency=settings.max_concurrent_evaluations,
        )
        site = settings.cors_allowed_origins[0]
        async with asyncio.TaskGroup() as group:
            group.create_task(run_worker(engine, config, stop))
            group.create_task(run_mailer(engine, mailer, stop, site=site))
        return 0
    finally:
        closing = [client.close() for client in clients]
        await asyncio.gather(
            *closing,
            github.aclose(),
            storage.aclose(),
            engine.dispose(),
            return_exceptions=True,
        )


def main() -> int:
    try:
        settings = app_config.load_settings()
        if settings.evaluator_mode != "live":
            print(
                "The worker calls the real evaluators. Set EVALUATOR_MODE=live in .env to run it."
            )
            return 2
        engine = build_engine(settings)
        storage = open_storage(settings)
        mailer = open_mailer(settings)
    except ConfigurationError as exc:
        print(f"Configuration error: {exc}. Check .env against .env.example.")
        return 2
    configure_logging()
    return asyncio.run(_serve(settings, engine, storage, mailer))


if __name__ == "__main__":
    sys.exit(main())
