"""Check the stored audit chain (UC-14, TC-26):  cd backend; uv run python -m scripts.audit_check

Exit code 0: the chain is intact. 1: a row was changed, removed or relinked. 2: not configured.
"""

import asyncio
import sys

from sqlalchemy.ext.asyncio import AsyncEngine

from app import config
from app.audit.store import verify_stored_chain
from app.db.engine import build_engine


async def check(engine: AsyncEngine) -> tuple[int, str]:
    try:
        async with engine.connect() as connection:
            report = await verify_stored_chain(connection)
    finally:
        await engine.dispose()
    if report.ok:
        return 0, f"Audit chain OK: {report.checked} rows checked."
    return 1, f"AUDIT CHAIN BROKEN at row {report.first_bad_sequence}: {report.problem}."


def main() -> int:
    try:
        engine = build_engine(config.load_settings())
    except config.ConfigurationError as exc:
        print(f"Configuration error: {exc}. Check .env against .env.example.")
        return 2
    code, message = asyncio.run(check(engine))
    print(message)
    return code


if __name__ == "__main__":
    sys.exit(main())
