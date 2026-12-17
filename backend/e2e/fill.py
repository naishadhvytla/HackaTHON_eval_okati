"""Put the demo pack into the running demo system, through the API like real people.

Afterwards the hackathon is evaluated: two projects have a score by the rule, seven wait for Jo
Judge, each for another reason. So the judge's pages can be shown at once.
"""

import asyncio
import csv
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final

import httpx

from e2e.recorded import DEMO

TITLE: Final = "Better Campus Hackathon"
PATIENCE: Final = 120  # seconds until everything has to be evaluated

type Token = Callable[[str], str]
"""From an address to the token of this person, who may be new."""


class _Person:
    def __init__(self, http: httpx.AsyncClient, token: str) -> None:
        self.http = http
        self.headers = {"Authorization": f"Bearer {token}"}

    async def __call__(self, method: str, path: str, body: Any = None, **options: Any) -> Any:
        if body is not None:
            options["json"] = body
        answer = await self.http.request(method, path, headers=self.headers, **options)
        if answer.is_error:
            msg = f"{method} {path}: {answer.text}"
            raise RuntimeError(msg)
        return answer.json() if answer.content else None


async def _prepare(organizer: _Person, folder: Path) -> str:
    now = datetime.now(UTC)
    hackathon = await organizer(
        "POST",
        "/hackathons",
        {
            "title": TITLE,
            "problem_statement": (folder / "problem.md").read_text(encoding="utf-8"),
            "starts_at": (now - timedelta(days=1)).isoformat(),
            "submission_deadline": (now + timedelta(days=1)).isoformat(),
            "max_team_size": 4,
        },
    )
    path = f"/hackathons/{hackathon['id']}"
    criteria = json.loads((folder / "rubric.json").read_text(encoding="utf-8"))["criteria"]
    draft = await organizer("PUT", f"{path}/rubrics/draft", {"criteria": criteria})
    approval = {"fingerprint": draft["fingerprint"]}
    await organizer("POST", f"{path}/rubrics/{draft['id']}/approve", approval)
    await organizer("POST", f"{path}/publish")
    return path


async def _hand_in(student: _Person, path: str, row: dict[str, str], folder: Path) -> None:
    team = await student("POST", f"{path}/team", {"name": row["team"]})
    project = f"/submissions/{team['submission_id']}"
    texts = ("title", "abstract", "alignment", "technologies")
    await student("PUT", project, {name: row[name] for name in texts})
    for name in filter(None, (part.strip() for part in row["files"].split(";"))):
        content = (folder / "files" / name).read_bytes()
        await student("POST", f"{project}/files", files={"file": (name, content)})
    await student("POST", f"{project}/submit", {"consent": True})


async def _wait(organizer: _Person, path: str) -> list[dict[str, Any]]:
    async with asyncio.timeout(PATIENCE):
        while True:
            page = await organizer("GET", f"{path}/submissions")
            if not page["counts"].get("UNDER_EVALUATION"):
                return list(page["submissions"])
            await asyncio.sleep(0.5)


async def fill(http: httpx.AsyncClient, token: Token, folder: Path = DEMO) -> None:
    organizer = _Person(http, token("organizer@demo.test"))
    path = await _prepare(organizer, folder)
    with (folder / "submissions.csv").open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    for row in rows:
        name, email = (row[column].split(";")[0].strip() for column in ("people", "emails"))
        student = _Person(http, token(email))
        await student("POST", "/account", {"display_name": name, "college": row["college"]})
        await _hand_in(student, path, row, folder)
    await organizer("POST", f"{path}/close")
    await organizer("POST", f"{path}/evaluations", {})
    await _wait(organizer, path)
    await organizer("POST", f"{path}/spot-check")
    judges = await organizer("GET", f"{path}/judges")
    jo = next((one["id"] for one in judges["judges"] if not one["takes_part"]), None)
    if jo is None:
        msg = "nobody can judge the projects of the demo"
        raise RuntimeError(msg)
    for project in await _wait(organizer, path):
        if project["waiting_for"] in {"JUDGE", "SPOT_CHECK"}:
            await organizer("PUT", f"/submissions/{project['id']}/judge", {"judge_id": jo})
