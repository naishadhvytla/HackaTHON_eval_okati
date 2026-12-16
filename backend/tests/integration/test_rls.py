"""The database hides other people's rows, even if an endpoint forgets to ask (SEC-02, M9).

Every query here asks for everything. What comes back is what the database lets this person see.
"""

import asyncio
import re
import uuid
from dataclasses import dataclass
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.audit.store import append_audit, verify_stored_chain
from app.db.models import Base
from app.db.person import as_person
from app.domain.states import SUBMISSION, JobState, StateMachine
from tests.support.builders import A82, B85, raw_output
from tests.support.database import Seed
from tests.support.worker import NOW, at, change, config, ready, rows
from worker.runner import process_next

pytestmark = pytest.mark.integration

RESULTS = (
    "evaluations",
    "criterion_scores",
    "evidence_references",
    "verification_results",
    "evaluation_jobs",
)
J = JobState
STORED_JOB = StateMachine(
    "stored job",
    JobState,
    {
        J.PENDING: frozenset({J.AUTO_FINALIZED, J.SENT_FOR_REVIEW}),
        J.SENT_FOR_REVIEW: frozenset({J.FINALIZED}),
    },
)
GIVE = "INSERT INTO user_roles (user_id, role) VALUES (:u, :r)"


@dataclass(frozen=True)
class World:
    """One hackathon with two evaluated teams, and another hackathon with one."""

    first: Seed
    second: Seed
    elsewhere: Seed
    member: uuid.UUID  # of the first team
    judge: uuid.UUID
    administrator: uuid.UUID
    stranger: uuid.UUID


async def _person(engine: AsyncEngine, *roles: str) -> uuid.UUID:
    user = uuid.uuid4()
    await change(
        engine, "INSERT INTO users (id, email) VALUES (:u, :e)", u=user, e=f"{user}@x.test"
    )
    await change(
        engine, "INSERT INTO user_profiles (user_id, display_name) VALUES (:u, 'Someone')", u=user
    )
    for role in roles:
        await change(engine, GIVE, u=user, r=role)
    return user


@pytest.fixture
async def world(engine: AsyncEngine) -> World:
    first = await ready(engine)
    second = await ready(engine, like=first)
    elsewhere = await ready(engine)
    for _ in range(3):
        await process_next(engine, config(raw_output(A82), raw_output(B85)), clock=at(NOW))
    for seed in (first, elsewhere):
        await change(engine, GIVE, u=seed.user, r="ORGANIZER")
    (member,) = await rows(
        engine, "SELECT user_id FROM team_members WHERE team_id = :t", t=first.team
    )
    judge = await _person(engine, "JUDGE")
    await change(
        engine,
        "INSERT INTO review_assignments (job_id, judge_id, assigned_by) "
        "SELECT id, :j, :u FROM evaluation_jobs WHERE submission_id = :s",
        j=judge,
        u=first.user,
        s=first.submission,
    )
    administrator = await _person(engine, "ADMINISTRATOR")
    stranger = await _person(engine, "STUDENT")
    return World(first, second, elsewhere, member["user_id"], judge, administrator, stranger)


async def _count(engine: AsyncEngine, person: uuid.UUID, table: str) -> int:
    async with as_person(engine, person) as connection:
        count = await connection.execute(text(f"SELECT count(*) FROM {table}"))
        number: int = count.scalar_one()
    return number


async def _ids(engine: AsyncEngine, person: uuid.UUID, sql: str) -> set[uuid.UUID]:
    async with as_person(engine, person) as connection:
        return set(await connection.scalars(text(sql)))


async def _open(engine: AsyncEngine, state: str = "PUBLISHED", hours: int = 1) -> None:
    """Every hackathon gets this stage, and a deadline this many hours from now."""
    await change(engine, "ALTER TABLE hackathons DISABLE TRIGGER USER")
    await change(
        engine,
        "UPDATE hackathons SET state = :s, starts_at = now() - interval '9 days', "
        "submission_deadline = now() + make_interval(hours => :h)",
        s=state,
        h=hours,
    )
    await change(engine, "ALTER TABLE hackathons ENABLE TRIGGER USER")


async def test_tc02_a_student_sees_only_the_own_team(app_engine: AsyncEngine, world: World) -> None:
    member = world.member
    assert await _ids(app_engine, member, "SELECT id FROM submissions") == {world.first.submission}
    assert await _ids(app_engine, member, "SELECT id FROM teams") == {world.first.team}
    assert await _ids(app_engine, member, "SELECT user_id FROM user_profiles") == {member}
    for table in ("submissions", "teams", "team_members", "evaluation_packages"):
        assert await _count(app_engine, world.stranger, table) == 0, table


async def test_teams_never_read_the_result_tables(
    engine: AsyncEngine, app_engine: AsyncEngine, world: World
) -> None:
    """Also after the release: they hold raw outputs and the judge's notes. The API picks out what
    a team may know.
    """
    mine = "SELECT current_score(id) IS NULL AND release_waits_for(id) IS NULL FROM submissions"
    everyone = f"SELECT current_score('{world.first.submission}')"
    for state in ("AUTO_FINALIZED", "RELEASED"):
        await _force(engine, "submissions", state, world.first.submission)
        for table in (*RESULTS, "evaluation_packages", "spot_checks", "review_assignments"):
            assert await _count(app_engine, world.member, table) == 0, table
        async with as_person(app_engine, world.member) as connection:
            assert (await connection.execute(text(mine))).scalar_one() is True
        async with as_person(app_engine, world.stranger) as connection:
            assert (await connection.execute(text(everyone))).scalar_one() is None
        for person in (world.first.user, world.judge, world.administrator):
            async with as_person(app_engine, person) as connection:
                assert str((await connection.execute(text(everyone))).scalar_one()) == "83.5"


async def test_the_spot_check_is_drawn_once_and_only_from_results_by_the_rule(
    engine: AsyncEngine, app_engine: AsyncEngine, world: World
) -> None:
    organizer, where = world.first.user, f"WHERE id = '{world.first.hackathon}'"
    sample = (
        "INSERT INTO spot_checks (job_id, method, share) SELECT id, 'm', 1 FROM evaluation_jobs "
        f"WHERE submission_id = '{world.first.submission}'"
    )
    await _force(engine, "evaluation_jobs", "SENT_FOR_REVIEW", world.first.submission)
    with pytest.raises(DBAPIError, match="only a result by the rule"):
        await change(engine, sample)
    draw = f"UPDATE hackathons SET spot_check_drawn_at = now() {where}"
    assert await _changed(app_engine, organizer, draw) == 1
    for again in (draw, f"UPDATE hackathons SET spot_check_drawn_at = NULL {where}"):
        with pytest.raises(DBAPIError, match="is drawn once"):
            await change(engine, again)


async def test_a_judge_is_not_assigned_while_losing_the_role(
    engine: AsyncEngine, app_engine: AsyncEngine, world: World
) -> None:
    await _force(engine, "evaluation_jobs", "SENT_FOR_REVIEW", world.second.submission)
    sql = (
        "INSERT INTO review_assignments (job_id, judge_id, assigned_by) "
        f"SELECT id, '{world.judge}', '{world.first.user}' FROM evaluation_jobs "
        f"WHERE submission_id = '{world.second.submission}'"
    )
    async with engine.begin() as revoking:
        await revoking.execute(text("DELETE FROM user_roles WHERE role = 'JUDGE'"))
        assigning = asyncio.create_task(_changed(app_engine, world.first.user, sql))
        await asyncio.sleep(0.5)
        assert not assigning.done()
    assert await assigning == 0


async def test_the_database_lets_nobody_judge_where_they_take_part(
    engine: AsyncEngine, app_engine: AsyncEngine, world: World
) -> None:
    await _force(engine, "evaluation_jobs", "SENT_FOR_REVIEW", world.second.submission)
    await change(engine, GIVE, u=world.member, r="JUDGE")

    def assign(judge: uuid.UUID) -> str:
        return (
            "INSERT INTO review_assignments (job_id, judge_id, assigned_by) "
            f"SELECT id, '{judge}', '{world.first.user}' FROM evaluation_jobs "
            f"WHERE submission_id = '{world.second.submission}'"
        )

    assert await _changed(app_engine, world.first.user, assign(world.member)) == 0
    assert await _changed(app_engine, world.first.user, assign(world.judge)) == 1


async def test_the_database_releases_only_what_is_ready(
    engine: AsyncEngine, app_engine: AsyncEngine, world: World
) -> None:
    organizer = world.first.user
    release = f"UPDATE submissions SET state = 'RELEASED' WHERE id = '{world.first.submission}'"
    assert await _changed(app_engine, organizer, release) == 0  # the spot check is not drawn
    await change(engine, "UPDATE hackathons SET spot_check_drawn_at = now()")
    assert await _changed(app_engine, organizer, release) == 1


async def test_settings_have_fixed_names_and_the_real_time(
    engine: AsyncEngine, world: World
) -> None:
    sql = (
        "INSERT INTO config_changes (key, new_value, justification, changed_by, changed_at) "
        "VALUES (:k, '0.2', 'x', :u, now() + interval '9 years')"
    )
    with pytest.raises(DBAPIError, match="key_valid"):
        await change(engine, sql, k="d_threshold", u=world.administrator)
    await change(engine, sql, k="spot_check_share", u=world.administrator)
    assert await rows(engine, "SELECT 1 FROM config_changes WHERE changed_at > now()") == []


async def test_an_organizer_sees_the_own_hackathon_only(
    engine: AsyncEngine, app_engine: AsyncEngine, world: World
) -> None:
    own, organizer = {world.first.submission, world.second.submission}, world.first.user
    for column, table in (
        ("id", "submissions"),
        ("submission_id", "evaluation_jobs"),
        ("submission_id", "evaluation_packages"),
    ):
        assert await _ids(app_engine, organizer, f"SELECT {column} FROM {table}") == own
    seen = await _ids(app_engine, organizer, "SELECT user_id FROM user_profiles")
    assert {world.judge, world.member} <= seen  # to assign reviews, and the own teams
    assert world.stranger not in seen
    await change(engine, "DELETE FROM user_roles WHERE role = 'ORGANIZER'")
    assert await _count(app_engine, organizer, "submissions") == 0


async def test_a_judge_sees_the_assigned_submission_and_not_whose_it_is(
    app_engine: AsyncEngine, world: World
) -> None:
    for table in ("submissions", "evaluation_packages", "evaluation_jobs", "review_assignments"):
        assert await _count(app_engine, world.judge, table) == 1, table
    for table in ("teams", "team_members"):
        assert await _count(app_engine, world.judge, table) == 0, table
    people = await _ids(app_engine, world.judge, "SELECT user_id FROM user_profiles")
    assert people == {world.judge}


async def test_an_administrator_and_the_worker_see_everything(
    engine: AsyncEngine, app_engine: AsyncEngine, world: World
) -> None:
    for table in Base.metadata.tables:
        (everything,) = await rows(engine, f"SELECT count(*) AS n FROM {table}")
        (worker,) = await rows(app_engine, f"SELECT count(*) AS n FROM {table}")
        assert worker["n"] == everything["n"], table
        assert await _count(app_engine, world.administrator, table) == everything["n"], table


async def test_students_do_not_see_drafts(
    engine: AsyncEngine, app_engine: AsyncEngine, world: World
) -> None:
    """FR-02(a), and a rubric that is still being written."""
    await _open(engine)
    await change(
        engine,
        "INSERT INTO hackathons (title, problem_statement, owner_id) VALUES ('draft', 'p', :u)",
        u=world.first.user,
    )
    await change(
        engine,
        "INSERT INTO rubrics (hackathon_id, version) SELECT id, 'v1' FROM hackathons "
        "WHERE title = 'draft'",
    )
    for person, seen in ((world.member, 2), (world.first.user, 3), (world.elsewhere.user, 2)):
        assert await _count(app_engine, person, "hackathons") == seen
        assert await _count(app_engine, person, "rubrics") == seen


# ---------------------------------------------------------------- changing
async def _changed(engine: AsyncEngine, person: uuid.UUID, sql: str, **params: object) -> int:
    """How many rows this person could change. A refusal counts as none."""
    try:
        async with as_person(engine, person) as connection:
            return (await connection.execute(text(sql), params)).rowcount
    except DBAPIError as exc:
        reasons = ("row-level security", "may not", "permission denied")
        assert any(reason in str(exc) for reason in reasons)  # noqa: PT017
        return 0


async def test_nobody_can_give_themselves_a_role(app_engine: AsyncEngine, world: World) -> None:
    for person in (world.member, world.first.user, world.judge):
        for sql in (
            "INSERT INTO user_roles (user_id, role) VALUES (:p, 'ADMINISTRATOR')",
            "UPDATE user_roles SET role = 'ADMINISTRATOR' WHERE user_id = :p",
            "DELETE FROM user_roles WHERE user_id = :p OR true",
        ):
            assert await _changed(app_engine, person, sql, p=person) == 0, sql
    grant = "INSERT INTO user_roles (user_id, role) VALUES (:p, 'JUDGE')"
    assert await _changed(app_engine, world.administrator, grant, p=world.stranger) == 1


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE submissions SET updated_at = now()",
        "UPDATE teams SET name = 'x'",
        "DELETE FROM team_members",
        "DELETE FROM user_profiles WHERE user_id <> CAST(:p AS uuid)",
        "UPDATE users SET email = 'x@y.z' WHERE id <> CAST(:p AS uuid)",
        "UPDATE evaluation_jobs SET updated_at = now()",
        "UPDATE hackathons SET title = 'x'",
        "DELETE FROM review_assignments",
        "INSERT INTO verification_results (job_id, decision, reasons, gap_limit) "
        "SELECT gen_random_uuid(), 'MANUAL_REVIEW', '[]', 0.4",
    ],
)
async def test_a_stranger_can_change_nothing(
    app_engine: AsyncEngine, world: World, sql: str
) -> None:
    params = {"p": str(world.stranger)} if ":p" in sql else {}
    assert await _changed(app_engine, world.stranger, sql, **params) == 0


async def test_a_judge_cannot_assign_reviews_or_finalize_for_someone_else(
    engine: AsyncEngine, app_engine: AsyncEngine, world: World
) -> None:
    await _force(engine, "evaluation_jobs", "SENT_FOR_REVIEW", world.first.submission)
    assign = (
        "INSERT INTO review_assignments (job_id, judge_id, assigned_by) "
        "SELECT id, CAST(:other AS uuid), CAST(:me AS uuid) FROM evaluation_jobs"
    )
    review = (
        "INSERT INTO manual_reviews (job_id, judge_id, final_score, justification) "
        "SELECT id, CAST(:other AS uuid), 80, 'A justification that is long enough.' "
        "FROM evaluation_jobs"
    )
    other, me = str(world.stranger), str(world.judge)
    assert await _changed(app_engine, world.judge, assign, other=other, me=me) == 0
    assert await _changed(app_engine, world.judge, review, other=other) == 0


async def test_the_person_does_not_stay_on_the_connection(
    app_engine: AsyncEngine, world: World
) -> None:
    """Connections are used again, by other requests and for other people."""
    await _count(app_engine, world.stranger, "submissions")
    assert len(await rows(app_engine, "SELECT id FROM submissions")) == 3


async def test_no_rule_has_a_parameter_that_is_also_a_column(engine: AsyncEngine) -> None:
    """Postgres would compare the column with itself, and let everyone through."""
    clashes = await rows(
        engine,
        "SELECT p.proname, name FROM pg_proc p, unnest(p.proargnames) AS name "
        "WHERE p.pronamespace = 'public'::regnamespace AND name IN ("
        "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public')",
    )
    assert clashes == []


async def test_every_table_has_its_personal_rules(engine: AsyncEngine) -> None:
    (row,) = await rows(
        engine,
        "SELECT count(*) AS n FROM (SELECT tablename FROM pg_policies WHERE schemaname = 'public' "
        "GROUP BY tablename HAVING count(DISTINCT cmd) = 4) AS complete",
    )
    assert row["n"] == len(Base.metadata.tables)


# ---------------------------------------------------------------- who may take which step
async def _force(engine: AsyncEngine, table: str, state: str, submission: uuid.UUID) -> None:
    key = "id" if table == "submissions" else "submission_id"
    released = ", released_at = CASE WHEN :s = 'RELEASED' THEN now() END"
    await change(engine, f"ALTER TABLE {table} DISABLE TRIGGER USER")
    await change(
        engine,
        f"UPDATE {table} SET state = :s{released if table == 'submissions' else ''} "
        f"WHERE {key} = :id",
        s=state,
        id=submission,
    )
    await change(engine, f"ALTER TABLE {table} ENABLE TRIGGER USER")


SUBMISSION_STEPS = {
    "member": {("DRAFT", "SUBMITTED")},
    "organizer": {
        ("SUBMITTED", "UNDER_EVALUATION"),
        ("AUTO_FINALIZED", "RELEASED"),
        ("FINALIZED", "RELEASED"),
    },
    "administrator": {
        ("SUBMITTED", "UNDER_EVALUATION"),
        ("AUTO_FINALIZED", "RELEASED"),
        ("FINALIZED", "RELEASED"),
    },
    "judge": {("PENDING_HUMAN_REVIEW", "FINALIZED")},
    "stranger": set(),
}
JOB_STEPS = {
    "member": set(),
    "organizer": set(),
    "administrator": set(),
    "judge": {("SENT_FOR_REVIEW", "FINALIZED")},
    "stranger": set(),
}


@pytest.mark.parametrize(
    ("table", "rules"),
    [
        ("submissions", (SUBMISSION, SUBMISSION_STEPS)),
        ("evaluation_jobs", (STORED_JOB, JOB_STEPS)),
    ],
)
async def test_each_role_can_take_only_its_own_steps(
    engine: AsyncEngine,
    app_engine: AsyncEngine,
    world: World,
    table: str,
    rules: tuple[StateMachine[Any], dict[str, set[tuple[str, str]]]],
) -> None:
    """Otherwise a student could release the own result."""
    machine, steps = rules
    await _decided(engine, world)
    await change(engine, "UPDATE hackathons SET spot_check_drawn_at = now()")
    people = {
        "member": world.member,
        "organizer": world.first.user,
        "administrator": world.administrator,
        "judge": world.judge,
        "stranger": world.stranger,
    }
    await _open(engine)
    submission, taken = world.first.submission, {name: set[tuple[str, str]]() for name in people}
    key = "id" if table == "submissions" else "submission_id"
    for current, targets in machine.transitions.items():
        for target in targets:
            for name, person in people.items():
                await _force(engine, table, current.value, submission)
                sql = f"UPDATE {table} SET state = '{target.value}' WHERE {key} = '{submission}'"
                if await _changed(app_engine, person, sql):
                    taken[name].add((current.value, target.value))
    assert taken == steps


async def test_only_the_team_writes_its_draft(
    engine: AsyncEngine, app_engine: AsyncEngine, world: World
) -> None:
    await _open(engine)
    await _force(engine, "submissions", "DRAFT", world.first.submission)
    sql = f"UPDATE submissions SET title = 'New' WHERE id = '{world.first.submission}'"
    assert await _changed(app_engine, world.member, sql) == 1
    for person in (world.first.user, world.administrator, world.judge):
        assert await _changed(app_engine, person, sql) == 0


@pytest.mark.parametrize(
    "change_", ["cost = 0", "locked_until = now() + interval '9 years', locked_by = 'x'"]
)
async def test_nobody_touches_the_workers_side_of_a_job(
    app_engine: AsyncEngine, world: World, change_: str
) -> None:
    for person in (world.first.user, world.judge, world.administrator):
        sql = f"UPDATE evaluation_jobs SET {change_}"
        assert await _changed(app_engine, person, sql) == 0


async def _decided(engine: AsyncEngine, world: World) -> None:
    """The judge's decision is stored. What follows from it has not happened yet."""
    await _force(engine, "evaluation_jobs", "SENT_FOR_REVIEW", world.first.submission)
    await change(
        engine,
        "INSERT INTO manual_reviews (job_id, judge_id, final_score, justification) "
        "SELECT id, :j, 80, 'A reason that is certainly long enough.' FROM evaluation_jobs "
        "WHERE submission_id = :s",
        j=world.judge,
        s=world.first.submission,
    )


async def test_a_judge_decides_before_finishing_a_job(
    engine: AsyncEngine, app_engine: AsyncEngine, world: World
) -> None:
    submission = world.first.submission
    await _force(engine, "evaluation_jobs", "SENT_FOR_REVIEW", submission)
    await _force(engine, "submissions", "PENDING_HUMAN_REVIEW", submission)
    finish = (
        f"UPDATE evaluation_jobs SET state = 'FINALIZED' WHERE submission_id = '{submission}'",
        f"UPDATE submissions SET state = 'FINALIZED' WHERE id = '{submission}'",
    )
    for sql in finish:
        assert await _changed(app_engine, world.judge, sql) == 0
    await _decided(engine, world)
    for sql in finish:
        assert await _changed(app_engine, world.judge, sql) == 1


async def test_a_judge_changes_nothing_else_while_finishing_a_job(
    engine: AsyncEngine, app_engine: AsyncEngine, world: World
) -> None:
    await _decided(engine, world)
    await _force(engine, "evaluation_jobs", "SENT_FOR_REVIEW", world.first.submission)
    finish = "UPDATE evaluation_jobs SET state = 'FINALIZED'"
    assert await _changed(app_engine, world.judge, f"{finish}, cost = 7") == 0
    assert await _changed(app_engine, world.judge, finish) == 1


async def test_an_organizer_starts_a_job_only_from_the_beginning(
    app_engine: AsyncEngine, world: World
) -> None:
    """Who asks is checked first, so it does not matter that this submission has a job."""
    for column, value in (("cost", "1"), ("not_before", "now()"), ("issues", "'[1]'")):
        sql = (
            f"INSERT INTO evaluation_jobs (submission_id, rubric_id, idempotency_key, {column}) "
            f"VALUES ('{world.first.submission}', '{world.first.rubric}', 'another', {value})"
        )
        with pytest.raises(DBAPIError, match="this person may not change job"):
            async with as_person(app_engine, world.first.user) as connection:
                await connection.execute(text(sql))


async def test_a_role_that_was_taken_away_shows_nothing_any_more(
    engine: AsyncEngine, app_engine: AsyncEngine, world: World
) -> None:
    for person in (world.judge, world.first.user):
        assert await _count(app_engine, person, "submissions") > 0
        await change(engine, "DELETE FROM user_roles WHERE user_id = :p", p=person)
        assert await _count(app_engine, person, "submissions") == 0


async def test_nobody_corrects_a_score_in_someone_elses_name(
    engine: AsyncEngine, app_engine: AsyncEngine, world: World
) -> None:
    def correction(by: uuid.UUID) -> str:
        return (
            "INSERT INTO corrections "
            "(submission_id, previous_score, new_score, justification, corrected_by) "
            f"VALUES ('{world.first.submission}', 83.5, 80, 'A reason that is certainly long enough.', '{by}')"
        )

    organizer = world.first.user
    assert await _changed(app_engine, organizer, correction(world.judge)) == 0
    stale = correction(organizer).replace("83.5", "83.4")
    with pytest.raises(DBAPIError, match="cannot be corrected this way"):
        await change(engine, stale)
    assert await _changed(app_engine, organizer, correction(organizer)) == 1


async def test_teams_are_made_only_while_the_hackathon_is_open(
    engine: AsyncEngine, app_engine: AsyncEngine, world: World
) -> None:
    sql = (
        "INSERT INTO teams (hackathon_id, name, join_code, created_by) "
        f"VALUES ('{world.first.hackathon}', 'Late', 'late-code', '{world.stranger}')"
    )
    for state, made in (("SUBMISSIONS_CLOSED", 0), ("PUBLISHED", 1)):
        await _open(engine, state)
        assert await _changed(app_engine, world.stranger, sql) == made


async def test_nobody_joins_a_team_without_its_code(
    engine: AsyncEngine, app_engine: AsyncEngine, world: World
) -> None:
    await _open(engine)
    await _force(engine, "submissions", "DRAFT", world.elsewhere.submission)
    for ending in ("", " ON CONFLICT DO NOTHING"):
        sql = (
            "INSERT INTO team_members (team_id, hackathon_id, user_id) VALUES "
            f"('{world.elsewhere.team}', '{world.elsewhere.hackathon}', '{world.stranger}'){ending}"
        )
        assert await _changed(app_engine, world.stranger, sql) == 0


async def test_nobody_moves_a_membership_to_another_team(
    engine: AsyncEngine, app_engine: AsyncEngine, world: World
) -> None:
    """It would still be the own row, so only the missing right to change it stops this."""
    team = uuid.uuid4()
    await change(
        engine,
        "INSERT INTO teams (id, hackathon_id, name, join_code, created_by) "
        "VALUES (:t, :h, 'Other', 'other-code', :p)",
        t=team,
        h=world.first.hackathon,
        p=world.stranger,
    )
    sql = f"UPDATE team_members SET team_id = '{team}' WHERE user_id = '{world.member}'"
    assert await _changed(app_engine, world.member, sql) == 0


async def test_the_audit_log_is_for_administrators(
    engine: AsyncEngine, app_engine: AsyncEngine, world: World
) -> None:
    """It holds score differences before anything is released. Everyone can still add to it."""
    for person in (world.member, world.first.user, world.judge):
        assert await _count(app_engine, person, "audit_logs") == 0
        async with as_person(app_engine, person) as connection:
            await append_audit(
                connection,
                occurred_at=NOW,
                actor_id=str(person),
                actor_role="x",
                action="test.event",
                entity_type="x",
                entity_id="x",
                details={},
            )
    async with engine.connect() as connection:
        assert (await verify_stored_chain(connection)).ok


async def test_emails_go_only_to_people_one_works_with(
    app_engine: AsyncEngine, world: World
) -> None:
    def to(person: uuid.UUID) -> str:
        return (
            "INSERT INTO notification_outbox (recipient_id, template, payload) "
            f"VALUES ('{person}', 'results_released', '{{}}')"
        )

    organizer = world.first.user
    assert await _changed(app_engine, organizer, to(world.member)) == 1
    assert await _changed(app_engine, organizer, to(world.judge)) == 1
    assert await _changed(app_engine, organizer, to(world.stranger)) == 0
    assert await _changed(app_engine, world.stranger, to(world.member)) == 0


async def test_people_can_make_their_own_rows_and_get_them_back(
    engine: AsyncEngine, app_engine: AsyncEngine, world: World
) -> None:
    """A rule that looked the new row up in its table would not find it yet."""
    organizer, stranger = world.first.user, world.stranger
    async with as_person(app_engine, organizer) as connection:

        async def make(sql: str, **params: object) -> uuid.UUID:
            made: uuid.UUID = (await connection.execute(text(sql), params)).scalar_one()
            return made

        hackathon = await make(
            "INSERT INTO hackathons (title, problem_statement, owner_id, starts_at, "
            "submission_deadline) VALUES ('t', 'p', :u, now(), now() + interval '1 day') "
            "RETURNING id",
            u=organizer,
        )
        await make(
            "INSERT INTO rubrics (hackathon_id, version) VALUES (:h, 'v1') RETURNING id",
            h=hackathon,
        )
    new_team = (
        "INSERT INTO teams (hackathon_id, name, join_code, created_by) "
        f"VALUES ('{hackathon}', 'n', 'code', '{stranger}') RETURNING id"
    )
    assert await _changed(app_engine, stranger, new_team) == 0  # it is still a draft
    await change(engine, "UPDATE hackathons SET state = 'PUBLISHED' WHERE id = :h", h=hackathon)
    async with as_person(app_engine, stranger) as connection:
        team = (await connection.execute(text(new_team))).scalar_one()
        for sql in (
            "INSERT INTO team_members (team_id, hackathon_id, user_id) "
            f"VALUES ('{team}', '{hackathon}', '{stranger}') RETURNING team_id",
            "INSERT INTO submissions (team_id, hackathon_id) "
            f"VALUES ('{team}', '{hackathon}') RETURNING id",
        ):
            assert (await connection.execute(text(sql))).scalar_one()


async def test_what_a_person_sees_is_worked_out_once_for_each_query(
    engine: AsyncEngine, app_engine: AsyncEngine, world: World
) -> None:
    """Asking for every row took half a minute with 3,000 submissions."""
    hashed = {
        "submissions": world.member,
        "evaluation_jobs": world.first.user,
        "evaluations": world.first.user,
        "criterion_scores": world.judge,
        "user_profiles": world.first.user,
    }
    for table, person in hashed.items():
        async with as_person(app_engine, person) as connection:
            plan = await connection.scalars(text(f"EXPLAIN SELECT * FROM {table}"))
            text_ = "\n".join(plan)
        assert "hashed SubPlan" in text_, table
        per_row = re.search(r"Filter: .*(sees_|visible_|managed_|reviewed_|my_)", text_)
        assert per_row is None, text_


@pytest.mark.parametrize(
    ("state", "hours", "changed"),
    [("PUBLISHED", 1, 1), ("PUBLISHED", -1, 0), ("SUBMISSIONS_CLOSED", 1, 0)],
)
async def test_tc03_the_database_knows_the_deadline_too(  # noqa: PLR0917
    engine: AsyncEngine,
    app_engine: AsyncEngine,
    world: World,
    state: str,
    hours: int,
    changed: int,
) -> None:
    await _open(engine, state, hours)
    await _force(engine, "submissions", "DRAFT", world.first.submission)
    for change_ in ("title = 'New'", "state = 'SUBMITTED'"):
        sql = f"UPDATE submissions SET {change_} WHERE id = '{world.first.submission}'"
        assert await _changed(app_engine, world.member, sql) == changed


async def test_only_the_owner_approves_a_rubric(
    engine: AsyncEngine, app_engine: AsyncEngine, world: World
) -> None:
    """FR-03(d). Not even an administrator, and nobody in someone else's name."""
    owner, administrator = world.first.user, world.administrator
    await change(engine, "ALTER TABLE rubrics DISABLE TRIGGER USER")
    await change(engine, "UPDATE rubrics SET state = 'DRAFT'")
    await change(engine, "ALTER TABLE rubrics ENABLE TRIGGER USER")

    def approve(by: uuid.UUID) -> str:
        return (
            f"UPDATE rubrics SET state = 'APPROVED', fingerprint = 'f', approved_by = '{by}' "
            f"WHERE id = '{world.first.rubric}'"
        )

    assert await _changed(app_engine, administrator, approve(administrator)) == 0
    assert await _changed(app_engine, administrator, approve(owner)) == 0
    assert await _changed(app_engine, owner, approve(administrator)) == 0
    assert await _changed(app_engine, owner, approve(owner)) == 1


async def test_students_see_open_hackathons_and_their_own(
    engine: AsyncEngine, app_engine: AsyncEngine, world: World
) -> None:
    """FR-02(a). Judges see those whose projects they review."""
    every = "SELECT id FROM hackathons"
    for person in (world.member, world.judge):
        assert await _ids(app_engine, person, every) == {world.first.hackathon}
    assert await _ids(app_engine, world.stranger, every) == set()
    await _open(engine)
    assert len(await _ids(app_engine, world.stranger, every)) == 2


async def test_the_one_who_made_a_team_has_no_special_way_in(
    engine: AsyncEngine, app_engine: AsyncEngine, world: World
) -> None:
    """After leaving, they could pass the size limit or rename the team of others."""
    await _open(engine)
    await _force(engine, "submissions", "DRAFT", world.first.submission)
    await change(engine, "UPDATE teams SET created_by = :p", p=world.stranger)
    team, hackathon = world.first.team, world.first.hackathon
    for sql in (
        "INSERT INTO team_members (team_id, hackathon_id, user_id) "
        f"VALUES ('{team}', '{hackathon}', '{world.stranger}')",
        f"UPDATE teams SET name = 'Ours' WHERE id = '{team}'",
    ):
        assert await _changed(app_engine, world.stranger, sql) == 0


async def test_the_database_knows_when_a_team_may_submit(
    engine: AsyncEngine, app_engine: AsyncEngine, world: World
) -> None:
    """Not before the start, not with too few people, and at the real time."""
    await _open(engine)
    await _force(engine, "submissions", "DRAFT", world.first.submission)
    submit = (
        "UPDATE submissions SET state = 'SUBMITTED', submitted_at = now() - interval '5 days', "
        f"consent_at = now() - interval '5 days' WHERE id = '{world.first.submission}'"
    )
    for wrong, right in (
        ("starts_at = now() + interval '1 minute'", "starts_at = now() - interval '1 day'"),
        ("min_team_size = 2, max_team_size = 4", "min_team_size = 1, max_team_size = 4"),
    ):
        await change(engine, f"UPDATE hackathons SET {wrong}")
        assert await _changed(app_engine, world.member, submit) == 0
        await change(engine, f"UPDATE hackathons SET {right}")
    assert await _changed(app_engine, world.member, submit) == 1
    (row,) = await rows(
        engine,
        "SELECT submitted_at > now() - interval '1 hour' AS real, "
        "consent_at > now() - interval '1 hour' AS also FROM submissions WHERE id = :s",
        s=world.first.submission,
    )
    assert (row["real"], row["also"]) == (True, True)


async def test_nobody_forms_a_team_late_or_in_their_own_hackathon(
    engine: AsyncEngine, app_engine: AsyncEngine, world: World
) -> None:
    def form(person: uuid.UUID) -> str:
        return (
            "INSERT INTO teams (hackathon_id, name, join_code, created_by) "
            f"VALUES ('{world.first.hackathon}', 'New', 'new-code', '{person}')"
        )

    await _open(engine, hours=-1)
    assert await _changed(app_engine, world.stranger, form(world.stranger)) == 0
    await _open(engine)
    assert await _changed(app_engine, world.first.user, form(world.first.user)) == 0
    assert await _changed(app_engine, world.stranger, form(world.stranger)) == 1


async def test_a_new_owner_can_replace_an_approved_rubric(
    engine: AsyncEngine, app_engine: AsyncEngine, world: World
) -> None:
    """The old version keeps the name of the person who approved it."""
    await _open(engine)
    await change(engine, GIVE, u=world.stranger, r="ORGANIZER")
    await change(
        engine,
        "UPDATE hackathons SET owner_id = :p WHERE id = :h",
        p=world.stranger,
        h=world.first.hackathon,
    )
    sql = f"UPDATE rubrics SET state = 'SUPERSEDED' WHERE id = '{world.first.rubric}'"
    assert await _changed(app_engine, world.stranger, sql) == 1


async def test_rubrics_are_as_visible_as_their_hackathon(
    app_engine: AsyncEngine, world: World
) -> None:
    for table in ("rubrics", "rubric_criteria"):
        assert await _count(app_engine, world.member, table) > 0
        assert await _count(app_engine, world.stranger, table) == 0
