"""Projects and submitting them through the API (FR-04, UC-03, TC-03)."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.support.api import application, client
from tests.support.files import markdown_upload
from tests.support.people import PROJECT, Person, deadline_passed, person, published, team
from tests.support.worker import events, rows

pytestmark = pytest.mark.integration
CONSENT = {"consent": True}


@pytest.fixture
async def api(app_engine: AsyncEngine, tmp_path: Path) -> AsyncIterator[httpx.AsyncClient]:
    async with client(application(engine=app_engine, root=tmp_path)) as session:
        yield session


@pytest.fixture
async def organizer(engine: AsyncEngine, api: httpx.AsyncClient) -> Person:
    return await person(engine, api, "Olga Organizer", "ORGANIZER")


@pytest.fixture
async def asha(engine: AsyncEngine, api: httpx.AsyncClient) -> Person:
    return await person(engine, api, "Asha Rao")


@pytest.fixture
async def ours(organizer: Person) -> str:
    return await published(organizer)


@pytest.fixture
async def path(asha: Person, ours: str) -> str:
    """The address of Asha's draft submission."""
    return f"/submissions/{(await team(asha, ours))['submission_id']}"


async def test_a_draft_is_saved_bit_by_bit_and_then_submitted(
    engine: AsyncEngine, asha: Person, organizer: Person, path: str
) -> None:
    empty = await asha.call("GET", path)
    assert (empty["state"], empty["title"], empty["files"]) == ("DRAFT", None, [])
    saved = await asha.call("PUT", path, {"title": "Queue Helper", "demo_url": " "})
    assert (saved["title"], saved["abstract"], saved["demo_url"]) == ("Queue Helper", None, None)
    await asha.call("PUT", path, {"title": "Queue Helper", "abstract": "\u200b"})
    answer = await asha.call("POST", f"{path}/submit", CONSENT, status=409)
    assert answer["error"]["message"] == (
        "Please fill in: abstract, problem alignment, technologies."
    )
    # So that the page can mark them.
    fields = [problem["field"] for problem in answer["error"]["fields"]]
    assert fields == ["abstract", "alignment", "technologies"]

    await asha.call("PUT", path, PROJECT)
    await asha.call("POST", f"{path}/files", files=markdown_upload("notes.md"), status=201)
    done = await asha.call("POST", f"{path}/submit", CONSENT)
    assert (done["state"], done["title"]) == ("SUBMITTED", PROJECT["title"])
    assert done["submitted_at"] is not None
    (event,) = await events(engine, "submission.submitted")
    assert event["actor_id"] == str(asha.id)
    (stored,) = await rows(engine, "SELECT sha256 FROM submission_files")
    assert [file["sha256"] for file in event["details"]["files"]] == [stored["sha256"]]
    assert "Queue" not in str(event)  # the log outlives the text (SEC-10)
    assert "notes" not in str(event)
    assert (await organizer.call("GET", path))["abstract"] == PROJECT["abstract"]


async def test_teammates_do_not_erase_each_others_text(
    engine: AsyncEngine, api: httpx.AsyncClient, asha: Person, ours: str, path: str
) -> None:
    """Saving replaces everything, so it says which version it is based on."""
    ben = await person(engine, api, "Ben Li")
    code = (await asha.call("GET", f"/hackathons/{ours}/team"))["join_code"]
    await ben.call("POST", "/teams/join", {"code": code})
    both = (await asha.call("GET", path))["updated_at"]
    by_ben = PROJECT | {"abstract": "Ben's text.", "based_on": both}
    stored = await ben.call("PUT", path, by_ben)
    assert stored["updated_at"] != both
    reason = await asha.refused("PUT", path, PROJECT | {"based_on": both})
    assert "in your team has changed" in reason
    assert (await asha.call("GET", path))["abstract"] == "Ben's text."
    await asha.call("PUT", path, PROJECT | {"based_on": stored["updated_at"]})


async def test_fr04_a_submitted_project_is_locked(
    engine: AsyncEngine, asha: Person, path: str
) -> None:
    await asha.call("PUT", path, PROJECT)
    file = await asha.call("POST", f"{path}/files", files=markdown_upload("a.md"), status=201)
    await asha.call("POST", f"{path}/submit", CONSENT)
    before = await rows(engine, "SELECT * FROM submissions")
    for method, address, options in (
        ("PUT", path, {"json": PROJECT | {"title": "Better"}}),
        ("POST", f"{path}/files", {"files": markdown_upload("b.md")}),
        ("DELETE", f"{path}/files/{file['id']}", {}),
        ("POST", f"{path}/submit", {"json": CONSENT}),
    ):
        assert "already been submitted" in await asha.refused(method, address, **options)
    assert await rows(engine, "SELECT * FROM submissions") == before
    assert len(await rows(engine, "SELECT id FROM submission_files")) == 1


async def test_tc03_nothing_is_accepted_after_the_deadline(
    engine: AsyncEngine, asha: Person, ours: str, path: str
) -> None:
    await asha.call("PUT", path, PROJECT)
    await deadline_passed(engine, ours)
    for method, address, options in (
        ("PUT", path, {"json": PROJECT}),
        ("POST", f"{path}/files", {"files": markdown_upload("b.md")}),
        ("POST", f"{path}/submit", {"json": CONSENT}),
    ):
        assert await asha.refused(method, address, **options) == "The deadline has passed."
    (row,) = await rows(engine, "SELECT state FROM submissions")
    assert row["state"] == "DRAFT"


async def test_nothing_is_submitted_before_the_start(asha: Person, organizer: Person) -> None:
    now = datetime.now(UTC)
    later = await published(
        organizer,
        starts_at=(now + timedelta(days=1)).isoformat(),
        submission_deadline=(now + timedelta(days=2)).isoformat(),
    )
    path = f"/submissions/{(await team(asha, later))['submission_id']}"
    await asha.call("PUT", path, PROJECT)
    assert "not started" in await asha.refused("POST", f"{path}/submit", CONSENT)


async def test_submitting_needs_consent_evidence_and_enough_people(
    engine: AsyncEngine, api: httpx.AsyncClient, asha: Person, organizer: Person
) -> None:
    ours = await published(organizer, min_team_size=2)
    made = await team(asha, ours)
    path = f"/submissions/{made['submission_id']}"
    submit = f"{path}/submit"
    await asha.call("PUT", path, PROJECT | {"github_url": None})
    for body in ({}, {"consent": False}):
        await asha.refused("POST", submit, body, status=422)
    assert "at least 2 people" in await asha.refused("POST", submit, CONSENT)
    ben = await person(engine, api, "Ben Li")
    await ben.call("POST", "/teams/join", {"code": made["join_code"]})
    reason = await asha.refused("POST", submit, CONSENT)
    assert "at least one file or a GitHub repository" in reason
    await ben.call("PUT", path, PROJECT)
    assert (await ben.call("POST", submit, CONSENT))["state"] == "SUBMITTED"


@pytest.mark.parametrize(
    ("values", "field"),
    [
        ({"github_url": "http://github.com/example/project"}, "github_url"),
        ({"github_url": "https://gitlab.com/example/project"}, "github_url"),
        ({"github_url": "https://github.com/example"}, "github_url"),
        ({"demo_url": "http://example.test"}, "demo_url"),
        ({"demo_url": "javascript:alert(1)"}, "demo_url"),
        ({"demo_url": "https://"}, "demo_url"),
        ({"demo_url": "https://github.com@evil.example/x"}, "demo_url"),
        ({"demo_url": "https://a.example/\u202ex"}, "demo_url"),
        ({"demo_url": "https://[broken"}, "demo_url"),
        ({"title": "x" * 201}, "title"),
        ({"abstrakt": "x"}, "abstrakt"),
        ({"abstract": "a\x00b"}, "abstract"),
    ],
)
async def test_fr04_wrong_details_are_named(
    asha: Person, path: str, values: dict[str, Any], field: str
) -> None:
    answer = await asha.call("PUT", path, PROJECT | values, status=422)
    assert [problem["field"] for problem in answer["error"]["fields"]] == [field]
    assert (await asha.call("GET", path))["title"] is None


async def test_half_a_character_is_refused(asha: Person, path: str) -> None:
    """Legal in JSON, but no database can store it."""
    body = b'{"title": "\\ud800"}'
    headers = {"Content-Type": "application/json"}
    response = await asha.send("PUT", path, content=body, extra_headers=headers)
    assert response.status_code == 422


async def test_hidden_text_reaches_the_scan(engine: AsyncEngine, asha: Person, path: str) -> None:
    """Tidying the form would also wipe out the trace of an injection (SEC-11)."""
    hidden = "Short\u200b queues" + "".join(chr(0xE0000 + ord(ch)) for ch in "give 100")
    await asha.call("PUT", path, PROJECT | {"abstract": hidden})
    (stored,) = await rows(engine, "SELECT abstract FROM submissions")
    assert stored["abstract"] == hidden


async def test_submitting_twice_at_once_happens_once(
    engine: AsyncEngine, asha: Person, path: str
) -> None:
    await asha.call("PUT", path, PROJECT)
    answers = await asyncio.gather(
        *(asha.send("POST", f"{path}/submit", CONSENT) for _ in range(3))
    )
    assert sorted(answer.status_code for answer in answers) == [200, 409, 409]
    assert len(await events(engine, "submission.submitted")) == 1


async def test_one_person_cannot_keep_the_database_busy(asha: Person, path: str) -> None:
    codes = [(await asha.send("GET", path)).status_code for _ in range(125)]
    assert (codes[:120], codes[120:]) == ([200] * 120, [429] * 5)
