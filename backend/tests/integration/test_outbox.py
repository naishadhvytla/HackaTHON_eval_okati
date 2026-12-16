"""Emails are queued with the action they belong to, and sent by the worker (SRS 6.2)."""

import asyncio
import logging
import ssl
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.models import APP_ROLE
from app.notifications.mail import Email
from app.notifications.outbox import LEASE, RETRY_AFTER, queue_emails, run_mailer, send_next
from tests.support.database import Seed, seed_draft
from tests.support.worker import NOW, at, change, rows

pytestmark = pytest.mark.integration
SITE = "https://duallens.example"


@dataclass
class Mailer:
    problem: Exception | None = None
    sent: list[Email] = field(default_factory=list)
    slow: float = 0

    async def send(self, email: Email) -> None:
        await asyncio.sleep(self.slow)
        if self.problem is not None:
            raise self.problem
        self.sent.append(email)


async def _queue(engine: AsyncEngine, *, template: str = "results_released") -> Seed:
    async with engine.begin() as connection:
        await connection.execute(text(f"SET LOCAL ROLE {APP_ROLE}"))
        seed = await seed_draft(connection)
        await queue_emails(
            connection, recipients=[seed.user], template=template, hackathon="Smart Campus", now=NOW
        )
    return seed


async def _send(engine: AsyncEngine, mailer: Mailer, moment: datetime = NOW) -> bool:
    return await send_next(engine, mailer, site=SITE, clock=at(moment))


async def _status(engine: AsyncEngine) -> dict[str, Any]:
    (row,) = await rows(
        engine, "SELECT status, attempts, next_attempt_at, sent_at FROM notification_outbox"
    )
    return dict(row)


async def test_a_queued_email_is_sent_once(engine: AsyncEngine) -> None:
    seed = await _queue(engine)
    mailer = Mailer()
    assert await _send(engine, mailer)
    assert not await _send(engine, mailer)
    (email,) = mailer.sent
    assert email.to == f"{seed.user}@example.test"
    assert "Smart Campus" in email.subject
    assert (await _status(engine))["status"] == "SENT"
    assert (await _status(engine))["sent_at"] == NOW


async def test_an_email_is_queued_only_if_its_action_is_stored(engine: AsyncEngine) -> None:
    async with engine.connect() as connection:
        seed = await seed_draft(connection)
        await queue_emails(
            connection,
            recipients=[seed.user],
            template="results_released",
            hackathon="x",
            now=NOW,
        )
        await connection.rollback()
    assert not await _send(engine, Mailer())


async def test_a_failed_email_is_tried_again_later_and_then_given_up(
    engine: AsyncEngine, caplog: pytest.LogCaptureFixture
) -> None:
    await _queue(engine)
    mailer = Mailer(problem=ConnectionError("asha@student.example refused"))
    moment = NOW
    with caplog.at_level(logging.INFO, logger="dual_lens"):
        for number, wait in enumerate(RETRY_AFTER, start=1):
            assert await _send(engine, mailer, moment)
            status = await _status(engine)
            assert (status["status"], status["attempts"]) == ("PENDING", number)
            assert status["next_attempt_at"] == moment + wait
            assert not await _send(engine, mailer, moment + wait - timedelta(seconds=1))
            moment += wait
        assert await _send(engine, mailer, moment)
    assert (await _status(engine))["status"] == "FAILED"
    assert not await _send(engine, mailer, moment + timedelta(days=9))
    assert "ConnectionError" in caplog.text
    assert "asha@student.example" not in caplog.text


@pytest.mark.parametrize(
    "damage",
    ["template = 'nothing'", "payload = '{}'"],
)
async def test_an_email_that_can_never_be_written_is_given_up_at_once(
    engine: AsyncEngine, damage: str
) -> None:
    await _queue(engine)
    await change(engine, f"UPDATE notification_outbox SET {damage}")
    mailer = Mailer()
    assert await _send(engine, mailer)
    assert mailer.sent == []
    assert (await _status(engine))["status"] == "FAILED"


async def test_a_certificate_problem_is_tried_again(engine: AsyncEngine) -> None:
    """The mail server's owner can fix it. (For Python it is also a ValueError.)"""
    await _queue(engine)
    assert await _send(engine, Mailer(problem=ssl.SSLCertVerificationError("expired")))
    assert (await _status(engine))["status"] == "PENDING"


async def test_two_workers_never_send_the_same_email(engine: AsyncEngine) -> None:
    await _queue(engine)
    second: list[bool] = []

    class Busy(Mailer):
        async def send(self, email: Email) -> None:
            second.append(await _send(engine, Mailer()))
            await super().send(email)

    mailer = Busy()
    assert await _send(engine, mailer)
    assert second == [False]
    assert len(mailer.sent) == 1


async def test_an_email_that_another_worker_is_just_taking_is_left_alone(
    engine: AsyncEngine,
) -> None:
    await _queue(engine)
    mailer = Mailer()
    async with engine.begin() as other:
        await other.execute(text("SELECT id FROM notification_outbox FOR UPDATE"))
        async with asyncio.timeout(5):  # it does not wait for the other worker either
            assert not await _send(engine, mailer)
    assert await _send(engine, mailer)
    assert len(mailer.sent) == 1


async def test_a_worker_that_stops_while_sending_uses_up_one_try(engine: AsyncEngine) -> None:
    """Nobody knows whether the email left. It is sent again, but not without end."""
    await _queue(engine)
    moment = NOW
    for number in range(1, len(RETRY_AFTER) + 2):
        sending = asyncio.create_task(_send(engine, Mailer(slow=30), moment))
        async with asyncio.timeout(10):
            while (await _status(engine))["attempts"] < number:  # noqa: ASYNC110
                await asyncio.sleep(0.02)
        sending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await sending
        status = await _status(engine)
        assert (status["status"], status["next_attempt_at"]) == ("PENDING", moment + LEASE)
        moment += LEASE
    mailer = Mailer()
    assert await _send(engine, mailer, moment)
    assert mailer.sent == []
    assert (await _status(engine))["status"] == "FAILED"


async def test_a_result_that_cannot_be_stored_does_not_send_the_email_at_once_again(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _queue(engine)
    mailer = Mailer()

    async def broken(*_: object, **__: object) -> None:
        raise ConnectionError

    with monkeypatch.context() as patch:
        patch.setattr("app.notifications.outbox._record", broken)
        with pytest.raises(ConnectionError):
            await _send(engine, mailer)
    assert not await _send(engine, mailer, NOW + LEASE - timedelta(seconds=1))
    assert len(mailer.sent) == 1


async def test_a_server_that_never_answers_is_given_up(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _queue(engine)
    monkeypatch.setattr("app.notifications.outbox.SEND_SECONDS", 0.05)
    assert await _send(engine, Mailer(slow=30))
    status = await _status(engine)
    assert (status["status"], status["attempts"]) == ("PENDING", 1)
    assert status["next_attempt_at"] == NOW + RETRY_AFTER[0]


async def test_the_time_of_sending_is_when_it_was_sent(engine: AsyncEngine) -> None:
    await _queue(engine)
    times = iter([NOW, NOW + timedelta(seconds=40)])

    async def clock(_: object) -> datetime:
        return next(times)

    assert await send_next(engine, Mailer(), site=SITE, clock=clock)
    assert (await _status(engine))["sent_at"] == NOW + timedelta(seconds=40)


async def test_the_mailer_runs_until_it_is_stopped_and_survives_errors(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    await _queue(engine)
    await _queue(engine)
    real, failures = send_next, [ConnectionError("secret")]
    idle = asyncio.Event()

    async def flaky(*args: Any, **kwargs: Any) -> bool:
        if failures:
            raise failures.pop()
        found = await real(*args, **kwargs)
        if not found:
            idle.set()
        return found

    monkeypatch.setattr("app.notifications.outbox.send_next", flaky)
    mailer, stop = Mailer(), asyncio.Event()
    running = asyncio.create_task(run_mailer(engine, mailer, stop, site=SITE, poll_seconds=0.01))
    async with asyncio.timeout(20):
        await idle.wait()
        assert len(mailer.sent) == 2
        await _queue(engine)  # it keeps looking for new ones
        while len(mailer.sent) < 3:  # noqa: ASYNC110 - the mailer has no event to wait for
            await asyncio.sleep(0.02)
    stop.set()
    await running
    assert "ConnectionError" in caplog.text
    assert "secret" not in caplog.text
