"""Hackathons and rubrics through the API (FR-02, FR-03, UC-02, UC-05, UC-06)."""

import hashlib
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.support.api import application, client
from tests.support.people import (
    CRITERIA,
    Person,
    approved,
    deadline_passed,
    hackathon,
    person,
    published,
    submitted,
    team,
)
from tests.support.worker import events, rows

pytestmark = pytest.mark.integration
LATER = (datetime.now(UTC) + timedelta(days=9)).isoformat()
EARLIER = (datetime.now(UTC) - timedelta(days=9)).isoformat()


@pytest.fixture
async def api(app_engine: AsyncEngine) -> AsyncIterator[httpx.AsyncClient]:
    async with client(application(engine=app_engine)) as session:
        yield session


@pytest.fixture
async def organizer(engine: AsyncEngine, api: httpx.AsyncClient) -> Person:
    return await person(engine, api, "Olga Organizer", "ORGANIZER")


@pytest.fixture
async def student(engine: AsyncEngine, api: httpx.AsyncClient) -> Person:
    return await person(engine, api, "Asha Rao")


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


async def _ids(someone: Person, query: str = "") -> list[str]:
    answer = await someone.call("GET", f"/hackathons{query}")
    return [row["id"] for row in answer["hackathons"]]


# ---------------------------------------------------------------- hackathons
async def test_students_see_only_published_hackathons(organizer: Person, student: Person) -> None:
    made = await organizer.call("POST", "/hackathons", hackathon(budget_cap="12.50"), status=201)
    path = f"/hackathons/{made['id']}"
    assert (made["state"], made["budget_cap"], made["is_own"]) == ("DRAFT", "12.5", True)
    assert await _ids(student) == []
    await student.refused("GET", path, status=403)

    assert (await organizer.call("POST", f"{path}/publish"))["state"] == "PUBLISHED"
    assert await _ids(student) == [made["id"]]
    seen = await student.call("GET", path)
    # What may be spent on the evaluation is nobody else's business.
    assert (seen["title"], seen["budget_cap"], seen["is_own"]) == ("Campus Hack", None, False)

    await organizer.call("POST", f"{path}/close")
    assert await _ids(student) == []
    await student.refused("GET", path, status=403)


async def test_a_team_still_sees_its_hackathon_after_it_is_closed(
    organizer: Person, student: Person
) -> None:
    ours = await published(organizer)
    await team(student, ours)
    await organizer.call("POST", f"/hackathons/{ours}/close")
    assert await _ids(student) == [ours]
    assert (await student.call("GET", f"/hackathons/{ours}"))["state"] == "SUBMISSIONS_CLOSED"


async def test_the_list_has_pages_and_can_show_only_the_own_ones(
    engine: AsyncEngine, api: httpx.AsyncClient, organizer: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.db.hackathons.PAGE_SIZE", 1)
    other = await person(engine, api, "Omar Organizer", "ORGANIZER")
    first, second = await published(organizer), await published(other)
    pages = [await organizer.call("GET", f"/hackathons?page={n}") for n in (1, 2)]
    assert [page["hackathons"][0]["id"] for page in pages] == [second, first]
    assert [page["has_more"] for page in pages] == [True, False]
    assert await _ids(organizer, "?owned=true") == [first]


async def test_fr17_administrators_find_every_hackathon_that_is_no_draft(
    engine: AsyncEngine, api: httpx.AsyncClient, organizer: Person
) -> None:
    """Its report matters most after it has closed, when it is in no list of open ones."""
    closed, is_open = await published(organizer), await published(organizer)
    await deadline_passed(engine, closed)
    await organizer.call("POST", f"/hackathons/{closed}/close")
    await organizer.call("POST", "/hackathons", hackathon(), status=201)  # a draft
    admin = await person(engine, api, "Ada Admin", "ADMINISTRATOR")
    student = await person(engine, api, "Sam Student")
    assert set(await _ids(admin, "?every=true")) == {closed, is_open}
    assert await _ids(admin) == [is_open]
    assert await _ids(student, "?every=true") == [is_open]  # the rules of the database decide


@pytest.mark.parametrize(
    ("values", "field"),
    [
        ({"submission_deadline": EARLIER}, "submission_deadline"),
        ({"min_team_size": 5, "max_team_size": 4}, "max_team_size"),
        ({"min_team_size": 0}, "min_team_size"),
        ({"title": " \u200b "}, "title"),
        ({"problem_statement": ""}, "problem_statement"),
        ({"problem_statement": "a\x00b"}, "problem_statement"),
        ({"problem_statement": "\u200b"}, "problem_statement"),
        ({"starts_at": "2026-12-01T10:00:00"}, "starts_at"),  # in which timezone?
        ({"starts_at": "0001-01-01T00:00:00+05:00"}, "starts_at"),
        ({"submission_deadline": "9999-12-31T23:59:59-05:00"}, "submission_deadline"),
        ({"submision_deadline": LATER}, "submision_deadline"),  # it would wipe the real one
        ({"budget_cap": "-1"}, "budget_cap"),
        ({"budget_cap": "NaN"}, "budget_cap"),
    ],
)
async def test_wrong_details_are_named(
    engine: AsyncEngine, organizer: Person, values: dict[str, Any], field: str
) -> None:
    answer = await organizer.call("POST", "/hackathons", hackathon(**values), status=422)
    assert [problem["field"] for problem in answer["error"]["fields"]] == [field]
    assert await rows(engine, "SELECT id FROM hackathons") == []


async def test_a_draft_can_wait_for_its_dates(organizer: Person) -> None:
    draft = hackathon(starts_at=None, submission_deadline=None)
    path = f"/hackathons/{(await organizer.call('POST', '/hackathons', draft, status=201))['id']}"
    assert "start and the deadline" in await organizer.refused("POST", f"{path}/publish")
    late = hackathon(starts_at="2026-01-01T00:00:00Z", submission_deadline="2026-01-02T00:00:00Z")
    await organizer.call("PUT", path, late)
    assert "already passed" in await organizer.refused("POST", f"{path}/publish")
    await organizer.call("PUT", path, hackathon())
    await organizer.call("POST", f"{path}/publish")


async def test_a_published_hackathon_stays_fair_to_its_teams(
    engine: AsyncEngine, organizer: Person
) -> None:
    ours = hackathon(min_team_size=2, max_team_size=3)
    path = f"/hackathons/{await published(organizer, **ours)}"
    for values, reason in (
        ({"submission_deadline": EARLIER, "starts_at": "2026-01-01T00:00:00Z"}, "in the future"),
        ({"submission_deadline": None}, "needs a start and a deadline"),
        ({"min_team_size": 3}, "only be widened"),
        ({"max_team_size": 2}, "only be widened"),
    ):
        assert reason in await organizer.refused("PUT", path, ours | values)
    changed = await organizer.call(
        "PUT", path, ours | {"submission_deadline": LATER, "max_team_size": 4, "title": "New"}
    )
    assert (changed["max_team_size"], changed["title"]) == (4, "New")
    (event,) = await events(engine, "hackathon.edited")
    assert event["details"]["max_team_size"] == ["3", "4"]
    assert event["details"]["submission_deadline"][0].startswith(ours["submission_deadline"][:19])
    assert event["details"]["title"] == [_hash("Campus Hack"), _hash("New")]
    # Saving the same again changes nothing, and the log says nothing.
    await organizer.call(
        "PUT", path, ours | {"submission_deadline": LATER, "max_team_size": 4, "title": "New"}
    )
    assert len(await events(engine, "hackathon.edited")) == 1


async def test_after_closing_only_the_budget_changes(
    engine: AsyncEngine, organizer: Person
) -> None:
    ours = hackathon()
    path = f"/hackathons/{await published(organizer, **ours)}"
    await organizer.call("POST", f"{path}/close")
    assert "only the budget" in await organizer.refused("PUT", path, ours | {"title": "New"})
    assert (await organizer.call("PUT", path, ours | {"budget_cap": "5"}))["budget_cap"] == "5"
    (closed,) = [
        e
        for e in await events(engine, "hackathon.moved")
        if e["details"].get("to") == "SUBMISSIONS_CLOSED"
    ]
    assert closed["details"]["before_deadline"] is True
    for move in ("publish", "close"):
        assert "already closed" in await organizer.refused("POST", f"{path}/{move}")


async def test_nobody_changes_someone_elses_hackathon(
    engine: AsyncEngine, api: httpx.AsyncClient, organizer: Person, student: Person
) -> None:
    """TC-02 and FR-02(c). Administrators look after people, not after hackathons."""
    path = f"/hackathons/{await published(organizer)}"
    other = await person(engine, api, "Omar Organizer", "ORGANIZER")
    admin = await person(engine, api, "Ada Admin", "ADMINISTRATOR", "ORGANIZER")
    before = await rows(engine, "SELECT * FROM hackathons")
    for someone in (other, admin, student):
        await someone.refused("PUT", path, hackathon(title="Mine"), status=403)
        await someone.refused("POST", f"{path}/close", status=403)
        await someone.refused("PUT", f"{path}/rubrics/draft", {"criteria": CRITERIA}, status=403)
    await student.refused("POST", "/hackathons", hackathon(), status=403)
    await organizer.refused("GET", f"/hackathons/{uuid.uuid4()}", status=403)
    assert await rows(engine, "SELECT * FROM hackathons") == before


# ---------------------------------------------------------------- rubrics
async def test_a_rubric_is_written_approved_and_then_fixed(
    engine: AsyncEngine, organizer: Person, student: Person
) -> None:
    ours = await published(organizer)
    path = f"/hackathons/{ours}/rubrics"
    draft = await organizer.call("PUT", f"{path}/draft", {"criteria": CRITERIA})
    assert (draft["version"], draft["state"], draft["total"]) == ("v1", "DRAFT", "100")
    assert draft["fingerprint"].startswith("sha256:")
    assert [c["criterion_id"] for c in draft["criteria"]] == ["C1", "C2"]
    assert (await student.call("GET", path))["rubrics"] == []

    version = await organizer.call(
        "POST", f"{path}/{draft['id']}/approve", {"fingerprint": draft["fingerprint"]}
    )
    assert (version["state"], version["fingerprint"]) == ("APPROVED", draft["fingerprint"])
    (event,) = await events(engine, "rubric.approved")
    assert event["actor_id"] == str(organizer.id)
    assert event["details"]["fingerprint"] == draft["fingerprint"]
    # Teams may know what they are scored on.
    assert (await student.call("GET", path))["rubrics"] == [version]


async def test_tc06_a_rubric_is_approved_only_if_it_totals_100(organizer: Person) -> None:
    path = f"/hackathons/{await published(organizer)}/rubrics"
    for marks, total in (("59", "99"), ("61", "101"), ("59.99", "99.99")):
        criteria = [CRITERIA[0] | {"max_marks": marks}, CRITERIA[1]]
        draft = await organizer.call("PUT", f"{path}/draft", {"criteria": criteria})
        assert (draft["total"], draft["fingerprint"]) == (total, None)
        reason = await organizer.refused(
            "POST", f"{path}/{draft['id']}/approve", {"fingerprint": "sha256:" + "0" * 64}
        )
        assert total in reason
    empty = await organizer.call("PUT", f"{path}/draft", {"criteria": []})
    assert (empty["total"], empty["fingerprint"]) == ("0", None)


async def test_tc06_an_approved_version_stays_and_a_change_makes_a_new_one(
    engine: AsyncEngine, organizer: Person
) -> None:
    ours = await published(organizer)
    path = f"/hackathons/{ours}/rubrics"
    first = await approved(organizer, ours)
    changed = [CRITERIA[0] | {"max_marks": 50}, CRITERIA[1] | {"max_marks": 50}]
    second = await organizer.call("PUT", f"{path}/draft", {"criteria": changed})
    assert (second["version"], second["id"] != first["id"]) == ("v2", True)
    again = await organizer.call("PUT", f"{path}/draft", {"criteria": changed})
    assert again["id"] == second["id"]
    await organizer.call(
        "POST", f"{path}/{second['id']}/approve", {"fingerprint": second["fingerprint"]}
    )
    versions = (await organizer.call("GET", path))["rubrics"]
    assert [(v["version"], v["state"]) for v in versions] == [
        ("v2", "APPROVED"),
        ("v1", "SUPERSEDED"),
    ]
    assert versions[1]["criteria"] == first["criteria"]
    assert (await events(engine, "rubric.approved"))[1]["details"]["supersedes"] == "v1"
    for version, reason in ((first, "a newer version"), (second, "already approved")):
        approve = f"{path}/{version['id']}/approve"
        assert reason in await organizer.refused(
            "POST", approve, {"fingerprint": version["fingerprint"]}
        )


async def test_nobody_approves_what_they_have_not_seen(organizer: Person) -> None:
    ours = await published(organizer)
    path = f"/hackathons/{ours}/rubrics"
    seen = await organizer.call("PUT", f"{path}/draft", {"criteria": CRITERIA})
    changed = [CRITERIA[0] | {"name": "Novelty"}, CRITERIA[1]]
    await organizer.call("PUT", f"{path}/draft", {"criteria": changed})
    approve = f"{path}/{seen['id']}/approve"
    assert "has changed" in await organizer.refused(
        "POST", approve, {"fingerprint": seen["fingerprint"]}
    )
    elsewhere = f"/hackathons/{await published(organizer)}/rubrics/{seen['id']}/approve"
    await organizer.refused("POST", elsewhere, {"fingerprint": seen["fingerprint"]}, status=403)


@pytest.mark.parametrize(
    "wrong",
    [
        {"criterion_id": "C2"},
        {"name": " execution "},
        {"max_marks": 0},
        {"max_marks": "33.333"},
        {"max_marks": "NaN"},
        {"criterion_id": "no spaces"},
        {"name": ""},
        {"bands": [{"label": "High"}]},
        {"bands": [{"label": "High", "description": "\u200b"}]},
        {"marks": 60},
    ],
)
async def test_a_criterion_must_make_sense(organizer: Person, wrong: dict[str, Any]) -> None:
    path = f"/hackathons/{await published(organizer)}/rubrics"
    criteria = [CRITERIA[0] | wrong, CRITERIA[1]]
    await organizer.call("PUT", f"{path}/draft", {"criteria": criteria}, status=422)
    assert (await organizer.call("GET", path))["rubrics"] == []


async def test_the_rubric_is_fixed_once_the_evaluation_has_started(
    engine: AsyncEngine, organizer: Person, student: Person
) -> None:
    """Every team of a hackathon is scored with the same rubric."""
    ours = await published(organizer)
    path = f"/hackathons/{ours}/rubrics"
    await approved(organizer, ours)
    draft = await organizer.call("PUT", f"{path}/draft", {"criteria": CRITERIA})
    await submitted(student, ours)
    await deadline_passed(engine, ours)
    await organizer.call("POST", f"/hackathons/{ours}/close")
    await organizer.call("POST", f"/hackathons/{ours}/evaluations", {}, status=202)
    for method, address, body in (
        ("PUT", f"{path}/draft", {"criteria": CRITERIA}),
        ("POST", f"{path}/{draft['id']}/approve", {"fingerprint": draft["fingerprint"]}),
    ):
        assert "can no longer change" in await organizer.refused(method, address, body)


async def test_the_task_is_fixed_once_a_team_has_submitted(
    organizer: Person, student: Person
) -> None:
    ours = hackathon()
    hackathon_id = await published(organizer, **ours)
    path = f"/hackathons/{hackathon_id}"
    changed = ours | {"problem_statement": "Another task."}
    await organizer.call("PUT", path, changed)
    await submitted(student, hackathon_id)
    assert "already submitted" in await organizer.refused("PUT", path, ours)
    await organizer.call("PUT", path, changed | {"title": "New title"})


async def test_rubrics_of_a_hidden_hackathon_are_hidden(organizer: Person, student: Person) -> None:
    draft = await organizer.call("POST", "/hackathons", hackathon(), status=201)
    await approved(organizer, draft["id"])
    await student.refused("GET", f"/hackathons/{draft['id']}/rubrics", status=403)
