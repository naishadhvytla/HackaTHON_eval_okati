"""What the API and the worker do alike when they start."""

import logging
from typing import Final

from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import Settings
from app.db.engine import describe_error, role_problem

STARTED: Final = 0
NO_DATABASE: Final = 1
REFUSED: Final = 2


def configure_logging() -> None:
    """Only this application logs at INFO: an HTTP client would log the addresses it calls."""
    logging.basicConfig(
        level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    logging.getLogger("dual_lens").setLevel(logging.INFO)


async def check_login(settings: Settings, engine: AsyncEngine, logger: logging.Logger) -> int:
    """Refuse a database login that could rewrite history (DEC-63). Return an exit code."""
    try:
        problem = await role_problem(engine)
    except Exception as exc:  # noqa: BLE001 - whatever it is, its text may name the login
        logger.error("the database cannot be reached: %s", describe_error(exc))
        return NO_DATABASE
    if problem is None:
        return STARTED
    if settings.app_env == "production":
        logger.error("refusing to start: %s; use a member of dual_lens_app", problem)
        return REFUSED
    logger.warning("%s; production refuses this", problem)
    return STARTED
