"""The daily clean-up:  cd backend; uv run python -m scripts.daily --anchors D:\\safe\\anchors.txt

Run it once a day, for example with the Windows Task Scheduler or a cron job of the host. It does
three things, in this order:

1. It checks the audit log, against the last anchor in the file if there is one. If the log was
   changed, it stops: nothing is deleted while the history cannot be trusted.
2. It deletes the text and the files of submissions whose 180 days are over (SEC-10, DEC-86). The
   files go first. If that fails, the text stays, and the next run tries again.
3. It deletes stored files that no submission names and that are older than a day (DEC-103). A
   younger one may belong to an upload that is still on its way. A file whose age the storage does
   not state clearly is reported and kept.

At the end it adds the newest anchor to the file (DEC-74). Keep that file outside the database, for
example on another disk. Without ``--anchors`` the anchor is only printed.

Exit code 0: all done. 1: the audit log was changed. 2: not configured. 3: something could not be
done, and the next run tries again.
"""

import argparse
import asyncio
import sys
from collections.abc import Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import Final, Protocol, cast

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app import config
from app.audit.store import append_audit, last_row
from app.db.engine import build_engine, describe_error
from app.db.retention import delete_raw_text, expired_texts, known_files
from app.intake.storage import StorageError, StoredFile, open_storage
from scripts.audit_check import Anchor, audit_problem, parse_anchor

ORPHAN_AGE: Final = timedelta(days=1)
# Above this, and above half of all stored files, the database was most likely read wrongly.
MAX_ORPHANS: Final = 10


class Storage(Protocol):
    async def delete(self, paths: Sequence[str]) -> None: ...

    async def stored_files(self) -> list[StoredFile]: ...


def _count(number: int, word: str) -> str:
    return f"{number} {word}" if number == 1 else f"{number} {word}s"


def _was(number: int) -> str:
    return "was" if number == 1 else "were"


class _BadAnchorError(Exception):
    pass


def _last_anchor(anchors: Path | None) -> Anchor | None:
    if anchors is None or not anchors.exists():
        return None
    lines = [line for line in anchors.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not lines:
        return None
    try:
        return parse_anchor(lines[-1].strip())
    except argparse.ArgumentTypeError:
        raise _BadAnchorError from None


async def _now(connection: AsyncConnection) -> datetime:
    """The database's clock, like everywhere else."""
    return cast("datetime", await connection.scalar(select(func.now())))


async def _texts(engine: AsyncEngine, storage: Storage) -> tuple[list[str], list[str]]:
    """What was done, and what could not be done."""
    async with engine.connect() as connection:
        due = await expired_texts(connection)
    done, files, problems = 0, 0, []
    for one in due:
        try:
            await storage.delete(one.storage_paths)
            async with engine.begin() as connection:
                await delete_raw_text(connection, one.submission_id, now=await _now(connection))
        except Exception as exc:  # noqa: BLE001 - the others still go, and tomorrow this one
            reason = (
                "the storage did not answer"
                if isinstance(exc, StorageError)
                else (describe_error(exc))
            )
            problems.append(
                f"The text of submission {one.submission_id} could not be deleted: {reason}."
            )
            continue
        done += 1
        files += len(one.storage_paths)
    if not due:
        return ["No text is due."], problems
    return [
        f"Text of {_count(done, 'submission')} deleted, with {_count(files, 'file')}."
    ], problems


async def _orphans(engine: AsyncEngine, storage: Storage) -> tuple[list[str], list[str]]:
    try:
        stored = await storage.stored_files()
    except StorageError:
        return [], ["The stored files could not be listed."]
    async with engine.connect() as connection:
        known = await known_files(connection)
        now = await _now(connection)
    unknown = [one for one in stored if one.path not in known]
    ageless = [one for one in unknown if one.created_at is None]
    old = [
        one.path
        for one in unknown
        if one.created_at is not None and now - one.created_at > ORPHAN_AGE
    ]
    report = [
        f"{_count(len(stored), 'stored file')} checked, "
        f"{len(stored) - len(unknown)} named by a submission."
    ]
    if len(old) > MAX_ORPHANS and len(old) > len(stored) / 2:
        return report, [
            f"{len(old)} of {_count(len(stored), 'stored file')} look as if no submission "
            "knew them. Nothing was deleted: the database may not have been read correctly."
        ]
    if old:
        try:
            await storage.delete(old)
        except StorageError:
            return [], [
                f"{_count(len(old), 'file')} that no submission knows could not be deleted."
            ]
        async with engine.begin() as connection:
            await append_audit(
                connection,
                occurred_at=now,
                actor_id=None,
                actor_role="system",
                action="storage.orphans_deleted",
                entity_type="storage",
                entity_id="submissions",
                details={"files": len(old)},
            )
        report.append(
            f"{_count(len(old), 'file')} that no submission knows {_was(len(old))} deleted."
        )
    if ageless:
        number = len(ageless)
        report.append(
            f"{_count(number, 'file')} that no submission knows "
            f"{'has' if number == 1 else 'have'} no clear age and {_was(number)} kept."
        )
    return report, []


async def _anchor(engine: AsyncEngine, anchors: Path | None) -> tuple[list[str], list[str]]:
    async with engine.connect() as connection:
        head = await last_row(connection)
    if head is None:
        return ["The audit log is empty."], []
    anchor = f"{head.sequence}:{head.row_hash}"
    if anchors is None:
        return [f"Keep this anchor outside the database: {anchor}"], []
    try:
        with anchors.open("a", encoding="utf-8", newline="\n") as file:
            file.write(f"{anchor}\n")
    except OSError as exc:
        return [], [f"The anchor could not be written to {anchors}: {exc.strerror}. It is {anchor}"]
    return [f"Anchor {anchor} added to {anchors}."], []


async def daily(
    engine: AsyncEngine, storage: Storage, anchors: Path | None
) -> tuple[int, list[str]]:
    """Return the exit code and what happened, one line each."""
    try:
        anchor = _last_anchor(anchors)
    except _BadAnchorError:
        return 1, [f"The last line of {anchors} is no anchor."]
    async with engine.connect() as connection:
        problem = await audit_problem(connection, anchor)
    if problem is not None:
        return 1, [problem]
    report: list[str] = ["Audit chain OK."]
    problems: list[str] = []
    # One after the other: the anchor comes last, so that it covers what the others recorded.
    for name, step in (
        ("Deleting text that is due", _texts),
        ("Looking for files that nobody knows", _orphans),
    ):
        try:
            done, failed = await step(engine, storage)
        except Exception as exc:  # noqa: BLE001 - the next step and the anchor still matter
            done, failed = [], [f"{name} stopped: {describe_error(exc)}."]
        report += done
        problems += failed
    done, failed = await _anchor(engine, anchors)
    return (3 if problems or failed else 0), report + done + problems + failed


async def _run(anchors: Path | None) -> tuple[int, list[str]]:
    settings = config.load_settings()
    engine = build_engine(settings)
    storage = open_storage(settings)
    try:
        return await daily(engine, storage, anchors)
    finally:
        await storage.aclose()
        await engine.dispose()


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The daily clean-up of Dual Lens.")
    parser.add_argument(
        "--anchors", type=Path, help="a file outside the database that keeps one anchor a day"
    )
    anchors: Path | None = parser.parse_args(arguments).anchors
    try:
        code, report = asyncio.run(_run(anchors))
    except config.ConfigurationError as exc:
        print(f"Configuration error: {exc}. Check .env against .env.example.")
        return 2
    except Exception as exc:  # noqa: BLE001 - an outage is reported, and the next run tries again
        print(f"The daily clean-up stopped: {describe_error(exc)}.")
        return 3
    print("\n".join(report))
    return code


if __name__ == "__main__":
    sys.exit(main())
