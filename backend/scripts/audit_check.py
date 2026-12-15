"""Check the stored audit log (UC-14, TC-26):  cd backend; uv run python -m scripts.audit_check

The check finds a row that was changed, relinked or removed from the middle, and a finished job
whose event is missing. Someone with full control of the database could still rebuild the whole
chain. To catch that, keep the printed anchor somewhere else and pass it to a later check:

    uv run python -m scripts.audit_check --anchor 120:<hash>

Exit code 0: nothing wrong. 1: the log was tampered with. 2: not configured. 3: it could not be
checked, for example because the database cannot be reached.
"""

import argparse
import asyncio
import re
import sys
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app import config
from app.audit.store import finished_jobs_without_audit, verify_stored_chain
from app.db.engine import build_engine, describe_error
from app.db.models import audit_logs

type Anchor = tuple[int, str]


async def _problem(connection: AsyncConnection, anchor: Anchor | None) -> str | None:
    report = await verify_stored_chain(connection)
    if not report.ok:
        return f"AUDIT CHAIN BROKEN at row {report.first_bad_sequence}: {report.problem}."
    if anchor is not None:
        row, expected = anchor
        stored = select(audit_logs.c.row_hash).where(audit_logs.c.sequence == row)
        if await connection.scalar(stored) != expected:
            return f"AUDIT CHAIN BROKEN: row {row} does not match the anchor."
    missing = await finished_jobs_without_audit(connection)
    if missing:
        return f"AUDIT LOG INCOMPLETE: {missing} finished job(s) have no audit event."
    return None


async def check(engine: AsyncEngine, anchor: Anchor | None = None) -> tuple[int, str]:
    """Return the exit code and one line for the administrator."""
    try:
        async with engine.connect() as connection:
            problem = await _problem(connection, anchor)
            last_row = select(audit_logs.c.sequence, audit_logs.c.row_hash)
            last_row = last_row.order_by(audit_logs.c.sequence.desc()).limit(1)
            head = (await connection.execute(last_row)).first()
    finally:
        await engine.dispose()
    if problem is not None:
        return 1, problem
    if head is None:
        return 0, "The audit log is empty."
    return 0, (
        f"Audit chain OK: {head.sequence} rows checked. "
        f"Keep this anchor outside the database: {head.sequence}:{head.row_hash}"
    )


def _anchor(value: str) -> Anchor:
    match = re.fullmatch(r"([0-9]+):([0-9a-f]{64})", value)
    if match is None:
        msg = "an anchor looks like 120:<64 hexadecimal characters>"
        raise argparse.ArgumentTypeError(msg)
    return int(match[1]), match[2]


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check the stored audit log.")
    parser.add_argument("--anchor", type=_anchor, help="an anchor printed by an earlier check")
    anchor: Anchor | None = parser.parse_args(arguments).anchor
    try:
        engine = build_engine(config.load_settings())
    except config.ConfigurationError as exc:
        print(f"Configuration error: {exc}. Check .env against .env.example.")
        return 2
    try:
        code, message = asyncio.run(check(engine, anchor))
    except Exception as exc:  # noqa: BLE001 - an outage must not look like tampering
        print(f"The audit log could not be checked: {describe_error(exc)}.")
        return 3
    print(message)
    return code


if __name__ == "__main__":
    sys.exit(main())
