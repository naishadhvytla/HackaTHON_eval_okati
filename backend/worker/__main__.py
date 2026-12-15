"""Run the evaluation worker:  cd backend; uv run python -m worker

It needs EVALUATOR_MODE=live, the gateway settings and DATABASE_URL. Ctrl+C (or SIGTERM) finishes
the running jobs and then stops. A second Ctrl+C stops at once, and those jobs are recovered when
their leases expire.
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
from app.evaluation.gateway import build_client, build_live_evaluators, policy_from
from worker.runner import WorkerConfig, run_worker


async def _serve(settings: Settings, engine: AsyncEngine) -> None:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()

    def request_stop(number: int, _frame: FrameType | None) -> None:
        signal.signal(number, signal.SIG_DFL)
        loop.call_soon_threadsafe(stop.set)

    for number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(number, request_stop)

    clients: list[AsyncOpenAI] = []

    def tracked_client(for_settings: Settings) -> AsyncOpenAI:
        clients.append(build_client(for_settings))
        return clients[-1]

    try:
        config = WorkerConfig(
            evaluators=build_live_evaluators(settings, tracked_client),
            providers=(settings.evaluator_a_provider, settings.evaluator_b_provider),
            policy=policy_from(settings),
            prices=settings.model_prices_json,
            auto_finalization_enabled=settings.auto_finalization_enabled,
            concurrency=settings.max_concurrent_evaluations,
        )
        await run_worker(engine, config, stop)
    finally:
        for client in clients:
            await client.close()
        await engine.dispose()


def main() -> int:
    try:
        settings = app_config.load_settings()
        engine = build_engine(settings)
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
    asyncio.run(_serve(settings, engine))
    return 0


if __name__ == "__main__":
    sys.exit(main())
