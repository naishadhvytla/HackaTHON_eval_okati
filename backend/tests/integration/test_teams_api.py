"""Teams through the API (FR-04, UC-03, DEC-31)."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.support.api import application, client
from tests.support.files import markdown_upload
from tests.support.people import (
    PROJECT,
    Person,
    deadline_passed,
    person,
    published,
    submitted,
    team,
)
from tests.support.worker import events, rows

pytestmark = pytest.mark.integration
JOIN = "/teams/join"


@pytest.fixture
async def api(app_engine: AsyncEngine, tmp_path: Path) -> AsyncIterator[httpx.AsyncClient]:
    async with client(application(engine=app_engine, root=tmp_path)) as session:
        yield session


@pytest.fixture
async def organizer(engine: AsyncEngine, api: httpx.AsyncClient) -> Person:
    return await person(engine, api, "Olga Organizer", "ORGANIZER")


@pytest.fixture
async def students(engine: AsyncEngine, api: httpx.AsyncClient) -> list[Person]:
    return [await person(engine, api, name) for name in ("Asha Rao", "Ben Li", "Chitra Das")]


async def test_students_form_a_team_and_others_join_with_its_code(
    engine: AsyncEngine, organizer: Person, students: list[Person]
) -> None:
    asha, ben, chitra = students
    ours = await published(organizer, max_team_size=2)
    path = f"/hackathons/{ours}/team"
    assert await asha.call("GET", path) is None
    made = await team(asha, ours)
    assert (made["name"], [m["name"] for m in made["members"]]) == ("Alpha", ["Asha Rao"])
    assert len(made["join_code"]) == 10

    # People type a code as they hear it.
    typed = f" {made['join_code'][:5].lower()}-{made['join_code'][5:]} "
    joined = await ben.call("POST", JOIN, {"code": typed})
    assert [m["name"] for m in joined["members"]] == ["Asha Rao", "Ben Li"]
    assert joined == await asha.call("GET", path)
    assert "full" in await chitra.refused("POST", JOIN, {"code": made["join_code"]})
    assert [e["action"] for e in await events(engine) if e["entity_type"] == "team"] == [
        "team.formed",
        "team.joined",
    ]
    (submission,) = await rows(engine, "SELECT id, state FROM submissions")
    assert (str(submission["id"]), submission["state"]) == (made["submission_id"], "DRAFT")


async def test_tc03_a_student_is_in_one_team_per_hackathon(
    engine: AsyncEngine, organizer: Person, students: list[Person]
) -> None:
    asha, ben, _ = students
    ours = await published(organizer)
    code = (await team(asha, ours))["join_code"]
    await team(ben, ours, "Beta")
    for reason in (
        await asha.refused("POST", f"/hackathons/{ours}/team", {"name": "Gamma"}),
        await ben.refused("POST", JOIN, {"code": code}),
        await asha.refused("POST", JOIN, {"code": code}),
    ):
        assert reason == "You are already in a team for this hackathon."
    assert len(await rows(engine, "SELECT id FROM teams")) == 2
    assert len(await rows(engine, "SELECT id FROM submissions")) == 2
    await team(asha, await published(organizer), "Alpha")  # another hackathon is no problem


async def test_two_people_cannot_take_the_last_place(
    engine: AsyncEngine, organizer: Person, students: list[Person]
) -> None:
    asha, *others = students
    code = (await team(asha, await published(organizer, max_team_size=2)))["join_code"]
    answers = await asyncio.gather(*(one.send("POST", JOIN, {"code": code}) for one in others))
    assert sorted(answer.status_code for answer in answers) == [200, 409]
    assert len(await rows(engine, "SELECT user_id FROM team_members")) == 2


async def test_teams_form_only_while_the_hackathon_is_open(
    engine: AsyncEngine, organizer: Person, students: list[Person]
) -> None:
    asha, ben, _ = students
    ours = await published(organizer)
    code = (await team(asha, ours))["join_code"]
    path = f"/hackathons/{ours}/team"
    await deadline_passed(engine, ours)
    assert "deadline" in await ben.refused("POST", path, {"name": "Beta"})
    assert "deadline" in await ben.refused("POST", JOIN, {"code": code})
    assert "deadline" in await asha.refused("DELETE", f"{path}/me")
    await organizer.call("POST", f"/hackathons/{ours}/close")
    assert "not open" in await ben.refused("POST", JOIN, {"code": code})


async def test_a_team_needs_a_name_of_its_own(organizer: Person, students: list[Person]) -> None:
    asha, ben, _ = students
    ours = await published(organizer)
    await team(asha, ours)
    path = f"/hackathons/{ours}/team"
    for name in (" Alpha ", "ALPHA"):
        assert "this name" in await ben.refused("POST", path, {"name": name})
    await ben.refused("POST", path, {"name": "   "}, status=422)
    assert await ben.call("GET", path) is None


async def test_codes_cannot_be_guessed(organizer: Person, students: list[Person]) -> None:
    asha, ben, _ = students
    code = (await team(asha, await published(organizer)))["join_code"]
    answers = [await ben.send("POST", JOIN, {"code": f"WRONG{n:05}"}) for n in range(12)]
    assert [answer.status_code for answer in answers] == [409] * 10 + [429] * 2
    await ben.refused("POST", JOIN, {"code": code}, status=429)


async def test_the_organizer_does_not_take_part(
    engine: AsyncEngine, organizer: Person, students: list[Person]
) -> None:
    ours = await published(organizer)
    code = (await team(students[0], ours))["join_code"]
    for path, body in (
        (f"/hackathons/{ours}/team", {"name": "Insiders"}),
        (JOIN, {"code": code}),
    ):
        assert "you cannot take part" in await organizer.refused("POST", path, body)
    assert len(await rows(engine, "SELECT user_id FROM team_members")) == 1


async def test_people_can_leave_until_the_project_is_submitted(
    engine: AsyncEngine, organizer: Person, students: list[Person]
) -> None:
    asha, ben, chitra = students
    ours = await published(organizer)
    path = f"/hackathons/{ours}/team"
    made = await team(asha, ours)
    await ben.call("POST", JOIN, {"code": made["join_code"]})
    await asha.call("DELETE", f"{path}/me", status=204)
    assert [m["name"] for m in (await ben.call("GET", path))["members"]] == ["Ben Li"]
    await asha.refused("DELETE", f"{path}/me", status=403)
    await asha.refused("GET", f"/submissions/{made['submission_id']}", status=403)

    # The last one takes the team along, but first has to delete what was uploaded.
    files = f"/submissions/{made['submission_id']}/files"
    uploaded = await ben.call("POST", files, files=markdown_upload("notes.md"), status=201)
    assert "files first" in await ben.refused("DELETE", f"{path}/me")
    await ben.call("DELETE", f"{files}/{uploaded['id']}", status=204)
    await ben.call("DELETE", f"{path}/me", status=204)
    assert await rows(engine, "SELECT id FROM teams") == []
    assert await rows(engine, "SELECT id FROM submissions") == []

    await submitted(chitra, ours)
    assert "submitted" in await chitra.refused("DELETE", f"{path}/me")
    code = (await chitra.call("GET", path))["join_code"]
    assert "submitted" in await ben.refused("POST", JOIN, {"code": code})


@pytest.mark.parametrize("others", [0, 1])
async def test_leaving_twice_at_once_happens_once(
    engine: AsyncEngine, organizer: Person, students: list[Person], others: int
) -> None:
    ours = await published(organizer)
    code = (await team(students[0], ours))["join_code"]
    for someone in students[1 : 1 + others]:
        await someone.call("POST", JOIN, {"code": code})
    path = f"/hackathons/{ours}/team/me"
    async with engine.begin() as busy:  # both requests find the team and then have to wait
        await busy.execute(text("SELECT FROM submissions FOR UPDATE"))
        clicks = [asyncio.create_task(students[0].send("DELETE", path)) for _ in range(2)]
        await asyncio.sleep(0.5)
    answers = [await click for click in clicks]
    assert sorted(answer.status_code for answer in answers) == [204, 403]
    assert len(await rows(engine, "SELECT user_id FROM team_members")) == others
    assert len(await rows(engine, "SELECT id FROM teams")) == others
    assert len(await events(engine, "team.left")) == 1


async def test_nobody_outside_sees_a_team_or_its_project(
    engine: AsyncEngine, api: httpx.AsyncClient, organizer: Person, students: list[Person]
) -> None:
    """TC-02. An ID that does not exist gets the same answer."""
    asha, ben, _ = students
    ours = await published(organizer)
    project = f"/submissions/{(await team(asha, ours))['submission_id']}"
    assert await ben.call("GET", f"/hackathons/{ours}/team") is None
    judge = await person(engine, api, "Jo Judge", "JUDGE")
    answers = [
        await someone.refused("GET", path, status=403)
        for someone in (ben, judge)
        for path in (project, f"/submissions/{uuid.uuid4()}")
    ]
    assert len(set(answers)) == 1
    await ben.refused("PUT", project, PROJECT, status=403)


async def test_nobody_fills_the_log_with_teams(
    engine: AsyncEngine, organizer: Person, students: list[Person]
) -> None:
    path = f"/hackathons/{await published(organizer)}/team"
    answers = []
    for _ in range(6):
        answers.append((await students[0].send("POST", path, {"name": "Alpha"})).status_code)
        answers.append((await students[0].send("DELETE", f"{path}/me")).status_code)
    assert answers == [201, 204] * 5 + [429] * 2


async def test_nobody_joins_while_the_hackathon_is_being_closed(
    engine: AsyncEngine, organizer: Person, students: list[Person]
) -> None:
    ours = await published(organizer)
    code = (await team(students[0], ours))["join_code"]
    async with engine.begin() as closing:
        await closing.execute(text("UPDATE hackathons SET state = 'SUBMISSIONS_CLOSED'"))
        joining = asyncio.create_task(students[1].send("POST", JOIN, {"code": code}))
        await asyncio.sleep(0.5)
        assert not joining.done()
    assert (await joining).status_code == 409
