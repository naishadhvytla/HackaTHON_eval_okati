"""People who use the API in a test, each with an account, and what they usually do first."""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.support.auth import bearer
from tests.support.worker import change

PROJECT: dict[str, Any] = {
    "title": "Queue Helper",
    "abstract": "Shorter queues on campus.",
    "alignment": "It answers the problem statement.",
    "technologies": "Python, Postgres",
    "github_url": "https://github.com/example/project",
    "demo_url": "https://example.test/demo",
}
CRITERIA: list[dict[str, Any]] = [
    {"criterion_id": "C1", "name": "Innovation", "max_marks": 60},
    {
        "criterion_id": "C2",
        "name": "Execution",
        "description": "Does it work?",
        "max_marks": 40,
        "bands": [{"label": "High", "description": "It works in every case."}],
    },
]


@dataclass
class Person:
    """Calls the API as this person."""

    api: httpx.AsyncClient
    name: str
    id: uuid.UUID = field(default_factory=uuid.uuid4)

    async def send(
        self, method: str, path: str, body: Any = None, **options: Any
    ) -> httpx.Response:
        if body is not None:
            options["json"] = body
        headers = bearer(self.id, f"{self.id.hex[:12]}@people.example")
        headers |= options.pop("extra_headers", {})
        return await self.api.request(method, path, headers=headers, **options)

    async def call(
        self, method: str, path: str, body: Any = None, *, status: int = 200, **options: Any
    ) -> Any:
        """The answer. The test fails if its status is not the expected one."""
        response = await self.send(method, path, body, **options)
        assert response.status_code == status, f"{method} {path}: {response.text}"
        return response.json() if response.content else None

    async def refused(
        self, method: str, path: str, body: Any = None, *, status: int = 409, **options: Any
    ) -> str:
        """The message of a refusal."""
        answer = await self.call(method, path, body, status=status, **options)
        message: str = answer["error"]["message"]
        return message


async def person(engine: AsyncEngine, api: httpx.AsyncClient, name: str, *roles: str) -> Person:
    someone = Person(api, name)
    await someone.call("POST", "/account", {"display_name": name}, status=201)
    for role in roles:
        await change(
            engine,
            "INSERT INTO user_roles (user_id, role) VALUES (:u, :r)",
            u=someone.id,
            r=role,
        )
    return someone


def hackathon(**values: Any) -> dict[str, Any]:
    """The database's own clock decides what is late, so the dates are around the real time."""
    now = datetime.now(UTC)
    return {
        "title": "Campus Hack",
        "problem_statement": "Make queues shorter.",
        "starts_at": (now - timedelta(days=1)).isoformat(),
        "submission_deadline": (now + timedelta(days=1)).isoformat(),
        "max_team_size": 2,
    } | values


async def published(organizer: Person, **values: Any) -> str:
    """The ID of a hackathon that is open for submissions."""
    made = await organizer.call("POST", "/hackathons", hackathon(**values), status=201)
    await organizer.call("POST", f"/hackathons/{made['id']}/publish")
    hackathon_id: str = made["id"]
    return hackathon_id


async def approved(organizer: Person, hackathon_id: str) -> dict[str, Any]:
    rubrics = f"/hackathons/{hackathon_id}/rubrics"
    draft = await organizer.call("PUT", f"{rubrics}/draft", {"criteria": CRITERIA})
    version: dict[str, Any] = await organizer.call(
        "POST", f"{rubrics}/{draft['id']}/approve", {"fingerprint": draft["fingerprint"]}
    )
    return version


async def team(student: Person, hackathon_id: str, name: str = "Alpha") -> dict[str, Any]:
    made: dict[str, Any] = await student.call(
        "POST", f"/hackathons/{hackathon_id}/team", {"name": name}, status=201
    )
    return made


async def submitted(student: Person, hackathon_id: str, name: str = "Alpha") -> str:
    """A team of one with a submitted project. The ID of the submission."""
    submission: str = (await team(student, hackathon_id, name))["submission_id"]
    await student.call("PUT", f"/submissions/{submission}", PROJECT)
    await student.call("POST", f"/submissions/{submission}/submit", {"consent": True})
    return submission


async def deadline_passed(engine: AsyncEngine, hackathon_id: str) -> None:
    await change(
        engine,
        "UPDATE hackathons SET submission_deadline = now() - interval '1 second' WHERE id = :h",
        h=uuid.UUID(hackathon_id),
    )
