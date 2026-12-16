"""The queue of emails (SRS 6.2).

An email is queued in the transaction of the action it belongs to, so nobody is told about
something that was not stored. The worker sends it. If that fails, it is tried again later, and
given up after the last wait in ``RETRY_AFTER``.

Each try is counted before it is made. If the worker stops or the database is away just after an
email was sent, it is sent again after ``LEASE``: an email may arrive twice, but never without end.
"""

import asyncio
import contextlib
import logging
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.db.engine import describe_error
from app.db.jobs import database_time
from app.db.models import notification_outbox, users
from app.notifications.mail import Email, Mailer, UnsendableError
from app.notifications.templates import render

RETRY_AFTER: Final = (
    timedelta(minutes=1),
    timedelta(minutes=10),
    timedelta(hours=1),
    timedelta(hours=6),
)
# Sending takes at most about 110 s, also in a thread that nobody waits for any more. Only after
# ``LEASE`` may another worker try.
SEND_SECONDS: Final = 150.0
LEASE: Final = timedelta(minutes=5)

type Clock = Callable[[AsyncConnection], Awaitable[datetime]]

logger = logging.getLogger("dual_lens.mail")
_outbox = notification_outbox.c


async def queue_emails(
    connection: AsyncConnection,
    *,
    recipients: Sequence[uuid.UUID],
    template: str,
    hackathon: str,
    now: datetime,
) -> None:
    """The same email for everyone, in one statement: the database works out once, and not for
    every single one, whom this person may write to.
    """
    if not recipients:
        return
    await connection.execute(
        insert(notification_outbox)
        .values(
            [
                {
                    "recipient_id": recipient,
                    "template": template,
                    "payload": {"hackathon": hackathon},
                    "next_attempt_at": now,
                }
                for recipient in recipients
            ]
        )
        .inline()  # without asking for the new ID: people may add an email, not read the queue
    )


@dataclass(frozen=True, slots=True, repr=False)
class _Due:
    id: uuid.UUID
    attempt: int
    to: str
    template: str
    payload: Mapping[str, str]


async def _claim(engine: AsyncEngine, clock: Clock) -> _Due | None:
    """Count the try before it is made, and keep the email for this worker for a while."""
    async with engine.begin() as connection:
        now = await clock(connection)
        found = await connection.execute(
            select(notification_outbox, users.c.email)
            .join(users, users.c.id == _outbox.recipient_id)
            .where(_outbox.status == "PENDING")
            .where(_outbox.next_attempt_at <= now)
            .order_by(_outbox.next_attempt_at, _outbox.id)
            .limit(1)
            .with_for_update(of=notification_outbox, skip_locked=True)
        )
        row = found.one_or_none()
        if row is None:
            return None
        attempt = row.attempts + 1
        await connection.execute(
            update(notification_outbox)
            .where(_outbox.id == row.id)
            .values(attempts=attempt, next_attempt_at=now + LEASE)
        )
    return _Due(row.id, attempt, row.email, row.template, row.payload)


async def _record(
    engine: AsyncEngine, clock: Clock, due: _Due, problem: Exception | None, *, is_over: bool
) -> None:
    async with engine.begin() as connection:
        now = await clock(connection)
        values: dict[str, object]
        if problem is None and not is_over:
            values = {"status": "SENT", "sent_at": now}
        elif is_over or isinstance(problem, UnsendableError) or due.attempt > len(RETRY_AFTER):
            values = {"status": "FAILED"}
        else:
            values = {"next_attempt_at": now + RETRY_AFTER[due.attempt - 1]}
        await connection.execute(
            update(notification_outbox)
            .where(_outbox.id == due.id)
            .where(_outbox.attempts == due.attempt)  # not if a later try has begun
            .values(values)
        )


async def send_next(
    engine: AsyncEngine, mailer: Mailer, *, site: str, clock: Clock = database_time
) -> bool:
    """Send the email that has waited longest. Return False if none is due."""
    due = await _claim(engine, clock)
    if due is None:
        return False
    # Every earlier try ended without a word, so the worker stopped each time.
    is_over = due.attempt > len(RETRY_AFTER) + 1
    problem: Exception | None = None
    if not is_over:
        try:
            subject, body = render(due.template, due.payload, site=site)
            async with asyncio.timeout(SEND_SECONDS):
                await mailer.send(Email(to=due.to, subject=subject, text=body))
        except Exception as exc:  # noqa: BLE001 - recorded, and tried again later
            problem = exc
            logger.warning("email %s was not sent: %s", due.id, describe_error(exc))
    await _record(engine, clock, due, problem, is_over=is_over)
    return True


async def run_mailer(
    engine: AsyncEngine,
    mailer: Mailer,
    stop: asyncio.Event,
    *,
    site: str,
    poll_seconds: float = 5.0,
) -> None:
    """Send what is due until ``stop`` is set."""
    while not stop.is_set():
        try:
            if await send_next(engine, mailer, site=site):
                continue
        except Exception as exc:  # noqa: BLE001 - the mailer must outlive any one failure
            logger.error("the mailer pauses after %s", describe_error(exc))
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=poll_seconds)
