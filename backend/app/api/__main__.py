"""Run the API:  cd backend; uv run python -m app.api

It needs DATABASE_URL and a place for uploaded files: STORAGE_DIR, or the Supabase settings. It
listens on API_HOST and PORT, by default http://127.0.0.1:8000. Without SUPABASE_URL nobody can sign
in.

Behind a proxy, the caller's address comes from that proxy. TRUSTED_PROXIES names it; by default
only this computer is believed.

Exit code 0: stopped normally. 1: the database cannot be reached. 2: refused to start.
"""

import asyncio
import logging
import sys
from typing import Final

import uvicorn
from sqlalchemy.ext.asyncio import AsyncEngine

from app import config as app_config
from app.api.main import create_app
from app.api.services import Services, defaults_from
from app.auth.tokens import open_verifier
from app.config import ConfigurationError, Settings
from app.db.engine import build_engine
from app.intake.storage import FileStorage, open_storage
from app.startup import check_login, configure_logging

MAX_CONNECTIONS: Final = 500
STOP_SECONDS: Final = 10  # then open connections are closed

logger = logging.getLogger("dual_lens.api")


async def _serve(settings: Settings, engine: AsyncEngine, storage: FileStorage) -> int:
    tokens = open_verifier(settings)
    try:
        refused = await check_login(settings, engine, logger)
        if refused:
            return refused
        services = Services(
            engine=engine,
            storage=storage,
            tokens=tokens,
            link_seconds=settings.signed_url_ttl_seconds,
            defaults=defaults_from(settings),
            models=(settings.evaluator_a_model, settings.evaluator_b_model),
            prices=settings.model_prices_json,
            has_advisor=settings.advisor_model in settings.model_prices_json,
        )
        config = uvicorn.Config(
            create_app(settings, services),
            host=settings.api_host,
            port=settings.port,
            log_config=None,
            access_log=False,  # it would log addresses with IDs; Shield logs the route
            server_header=False,
            lifespan="off",
            forwarded_allow_ips=settings.trusted_proxies,
            limit_concurrency=MAX_CONNECTIONS,
            timeout_graceful_shutdown=STOP_SECONDS,
        )
        if tokens is None:
            logger.warning("SUPABASE_URL is not set, so nobody can sign in")
        logger.info("the API listens on %s:%s", settings.api_host, settings.port)
        await uvicorn.Server(config).serve()
        return 0
    finally:
        closing = [storage.aclose(), engine.dispose()]
        if tokens is not None:
            closing.append(tokens.aclose())
        await asyncio.gather(*closing, return_exceptions=True)


def main() -> int:
    try:
        settings = app_config.load_settings()
        engine = build_engine(settings)
        storage = open_storage(settings)
    except ConfigurationError as exc:
        print(f"Configuration error: {exc}. Check .env against .env.example.")
        return 2
    configure_logging()
    return asyncio.run(_serve(settings, engine, storage))


if __name__ == "__main__":
    sys.exit(main())
