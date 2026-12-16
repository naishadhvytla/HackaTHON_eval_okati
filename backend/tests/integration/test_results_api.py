"""Spot check, release, corrections and what a team sees (FR-13, FR-15, FR-16, TC-22 to TC-24)."""

import asyncio
from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.support.api import application, client
from tests.support.builders import A80, A82, B85, B85_01, raw_output
from tests.support.judging import REASON, Judged, adopt, evaluate, judged, with_feedback
from tests.support.people import Person, person
from tests.support.worker import change, events, ready, rows

pytestmark = pytest.mark.integration


@pytest.fixture
async def api(app_engine: AsyncEngine) -> AsyncIterator[httpx.AsyncClient]:
    app = application(engine=app_engine, spot_check_share=Decimal(1))
    async with client(app) as session:
        yield session


@pytest.fixture
async def world(engine: AsyncEngine, api: httpx.AsyncClient) -> Judged:
    return await judged(engine, api)


async def _states(engine: AsyncEngine) -> dict[str, str]:
    found = await rows(engine, "SELECT id, state FROM submissions")
    return {str(row["id"]): row["state"] for row in found}


async def _everything_decided(world: Judged) -> None:
    """All three projects are ready for release."""
    await world.decide(world.disputed)
    await world.decide(world.empty, None)
    await world.organizer.call("POST", f"{world.path}/spot-check")
    await world.assign(world.agreed)
    check = {"agrees": True, "note": ""}
    await world.judge.call("POST", f"{world.review(world.agreed)}/spot-check", check)


# ---------------------------------------------------------------- the spot check
async def test_the_sample_is_drawn_once_after_everything_is_evaluated(
    engine: AsyncEngine, world: Judged
) -> None:
    path = f"{world.path}/spot-check"
    late = await ready(engine, like=world.disputed)
    assert "still being evaluated" in await world.organizer.refused("POST", path)
    await change(engine, "ALTER TABLE evaluation_jobs DISABLE TRIGGER USER")
    await change(
        engine,
        "UPDATE evaluation_jobs SET state = 'SENT_FOR_REVIEW' WHERE submission_id = :s",
        s=late.submission,
    )
    for someone in (world.judge, world.student):
        await someone.refused("POST", path, status=403)
    drawn = await world.organizer.call("POST", path)
    assert drawn == {"population": 1, "selected": 1}
    assert "already been drawn" in await world.organizer.refused("POST", path)


async def test_no_project_may_miss_its_evaluation_because_of_the_draw(
    engine: AsyncEngine, world: Judged
) -> None:
    """After the draw nothing can be started any more (DEC-71)."""
    await change(engine, "ALTER TABLE submissions DISABLE TRIGGER USER")
    await change(
        engine,
        "UPDATE submissions SET state = 'SUBMITTED' WHERE id = :s",
        s=world.empty.submission,
    )
    reason = await world.organizer.refused("POST", f"{world.path}/spot-check")
    assert "have not been evaluated yet" in reason


async def test_the_sample_is_drawn_during_the_evaluation_only(
    engine: AsyncEngine, world: Judged
) -> None:
    await change(engine, "ALTER TABLE hackathons DISABLE TRIGGER USER")
    await change(engine, "UPDATE hackathons SET state = 'SUBMISSIONS_CLOSED'")
    reason = await world.organizer.refused("POST", f"{world.path}/spot-check")
    assert "has not started" in reason


async def test_a_judge_confirms_a_spot_check(engine: AsyncEngine, world: Judged) -> None:
    path = f"{world.review(world.agreed)}/spot-check"
    await world.organizer.call("POST", f"{world.path}/spot-check")
    await world.assign(world.agreed)
    ((queued),) = (await world.judge.call("GET", "/reviews"))["reviews"]
    assert (queued["kind"], queued["is_done"]) == ("SPOT_CHECK", False)
    decision = {"final_score": "90", "justification": REASON}
    wrong = f"{world.review(world.agreed)}/decision"
    assert "only to be checked" in await world.judge.refused("POST", wrong, decision)
    await world.organizer.refused("POST", path, {"agrees": True}, status=403)
    review = await world.judge.call("POST", path, {"agrees": True})
    assert review["spot_check"]["outcome"] == "AGREES"
    assert "already been checked" in await world.judge.refused("POST", path, {"agrees": True})
    (event,) = await events(engine, "spot_check.checked")
    assert (event["actor_id"], event["details"]["outcome"]) == (str(world.judge.id), "AGREES")


async def test_a_disagreement_needs_a_reason_and_then_a_correction(
    engine: AsyncEngine, world: Judged
) -> None:
    """FR-13: the organizer answers it with a justified correction, even if the score stays."""
    await world.organizer.call("POST", f"{world.path}/spot-check")
    await world.assign(world.agreed)
    path = f"{world.review(world.agreed)}/spot-check"
    for note in ("No.", None):
        answer = await world.judge.call("POST", path, {"agrees": False, "note": note}, status=422)
        assert answer["error"]["fields"][0]["field"] == "note"
    await world.judge.call("POST", path, {"agrees": False, "note": REASON})
    release = {"submission_ids": [str(world.agreed.submission)]}
    reason = await world.organizer.refused("POST", f"{world.path}/release", release)
    assert "disagrees" in reason
    correction = {"previous_score": "83.5", "new_score": "83.5", "justification": REASON}
    corrections = f"/submissions/{world.agreed.submission}/corrections"
    await world.organizer.call("POST", corrections, correction, status=201)
    assert (await world.organizer.call("POST", f"{world.path}/release", release))["released"] == 1


# ---------------------------------------------------------------- release
async def test_tc24_nothing_is_visible_before_the_release(world: Judged) -> None:
    await world.decide(world.disputed)
    result = f"/submissions/{world.disputed.submission}/result"
    assert "not been released" in await world.student.refused("GET", result)
    project = await world.student.call("GET", f"/submissions/{world.disputed.submission}")
    assert "score" not in str(project.keys())
    await world.other_student.refused("GET", result, status=403)


async def test_results_are_released_to_each_team(engine: AsyncEngine, world: Judged) -> None:
    release = f"{world.path}/release"
    nothing = await world.organizer.call("POST", release)
    assert nothing == {"released": 0, "waiting": 3}
    await _everything_decided(world)
    await change(engine, "DELETE FROM notification_outbox")
    assert await world.organizer.call("POST", release) == {"released": 3, "waiting": 0}
    assert set((await _states(engine)).values()) == {"RELEASED"}
    assert await world.organizer.call("POST", release) == {"released": 0, "waiting": 0}
    released = await events(engine, "result.released")
    assert {event["entity_id"]: event["details"]["score"] for event in released} == {
        str(world.disputed.submission): "81.5",
        str(world.agreed.submission): "83.5",
        str(world.empty.submission): None,
    }
    emails = await rows(engine, "SELECT recipient_id, template FROM notification_outbox")
    assert {email["template"] for email in emails} == {"results_released"}
    assert {world.student.id, world.other_student.id} < {e["recipient_id"] for e in emails}
    assert len(emails) == 3


async def test_a_project_without_a_score_says_so(engine: AsyncEngine, world: Judged) -> None:
    await world.assign(world.empty)
    decision = {"final_score": None, "justification": REASON, "student_comment": "No\u200b file."}
    await world.judge.call("POST", f"{world.review(world.empty)}/decision", decision)
    only = {"submission_ids": [str(world.empty.submission)]}
    await world.organizer.call("POST", f"{world.path}/release", only)
    sql = "SELECT user_id FROM team_members WHERE team_id = :t"
    (member,) = await rows(engine, sql, t=world.empty.team)
    student = await adopt(engine, world.student.api, member["user_id"], "Chitra Das")
    result = await student.call("GET", f"/submissions/{world.empty.submission}/result")
    assert (result["score"], result["judge_comment"]) == (None, "No file.")
    assert result["criteria"][0]["feedback"] == [None, None]


async def test_single_results_are_released_only_when_ready(
    engine: AsyncEngine, api: httpx.AsyncClient, world: Judged
) -> None:
    path = f"{world.path}/release"

    def only(seed: Any) -> dict[str, list[str]]:
        return {"submission_ids": [str(seed.submission)]}

    unknown = {"submission_ids": [str(world.organizer.id)]}
    await world.organizer.refused("POST", path, unknown, status=403)
    assert "spot check" in await world.organizer.refused("POST", path, only(world.agreed))
    assert "no final score" in await world.organizer.refused("POST", path, only(world.disputed))
    await world.decide(world.disputed)
    other = await person(engine, api, "Omar Organizer", "ORGANIZER")
    for someone in (other, world.judge, world.student):
        await someone.refused("POST", path, only(world.disputed), status=403)
    answer = await world.organizer.call("POST", path, only(world.disputed))
    assert answer == {"released": 1, "waiting": 0}
    await world.organizer.call("POST", f"{world.path}/spot-check")
    assert "not been checked" in await world.organizer.refused("POST", path, only(world.agreed))
    states = await _states(engine)
    assert states[str(world.agreed.submission)] == "AUTO_FINALIZED"


async def test_many_results_are_released_in_steps(
    engine: AsyncEngine, world: Judged, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.results.MOST_AT_ONCE", 2)
    await _everything_decided(world)
    path = f"{world.path}/release"
    assert await world.organizer.call("POST", path) == {"released": 2, "waiting": 1}
    assert await world.organizer.call("POST", path) == {"released": 1, "waiting": 0}


# ---------------------------------------------------------------- what a team sees
async def test_fr16_a_team_sees_its_score_and_clean_feedback(
    engine: AsyncEngine, api: httpx.AsyncClient
) -> None:
    a = with_feedback(
        A80,
        "See [F1:p1:s1] and F2:s2: add\u200b tests.",
        strengths=["Clear plan (F1:p2:s1)"],
        improvements=[],
    )
    world = await judged(engine, api, a=a, b=with_feedback(B85_01, "  "))
    await world.assign(world.disputed)
    await world.judge.call(
        "POST",
        f"{world.review(world.disputed)}/decision",
        {
            "final_score": "81.5",
            "justification": REASON,
            "student_comment": "Good work.",
            "judge_notes": "SECRET-NOTE",
        },
    )
    only = {"submission_ids": [str(world.disputed.submission)]}
    await world.organizer.call("POST", f"{world.path}/release", only)
    result = await world.student.call("GET", f"/submissions/{world.disputed.submission}/result")
    assert (result["score"], result["is_corrected"], result["judge_comment"]) == (
        "81.5",
        False,
        "Good work.",
    )
    first = result["criteria"][0]
    assert (first["name"], first["max_marks"]) == ("Problem understanding", "15")
    assert first["feedback"] == ["See and: add tests.", None]  # a missing one is not invented
    assert result["reviews"] == [
        {"strengths": ["Clear plan"], "improvements": []},
        {"strengths": ["Clear problem statement"], "improvements": ["Add tests"]},
    ]
    # The organizer may read the project, but this page is for its team.
    path = f"/submissions/{world.disputed.submission}/result"
    await world.organizer.refused("GET", path, status=403)
    everything = str(result)
    for hidden in ("SECRET-NOTE", REASON, "model-a", "5.01", "F1:", "justification", "raw"):
        assert hidden not in everything
    await world.other_student.refused(
        "GET", f"/submissions/{world.disputed.submission}/result", status=403
    )


async def test_feedback_of_an_invalid_answer_is_not_shown(
    engine: AsyncEngine, api: httpx.AsyncClient
) -> None:
    wrong = with_feedback(A80, "Never shown.", rubric_version="other")
    world = await judged(engine, api, a=wrong)
    await world.decide(world.disputed)
    only = {"submission_ids": [str(world.disputed.submission)]}
    await world.organizer.call("POST", f"{world.path}/release", only)
    result = await world.student.call("GET", f"/submissions/{world.disputed.submission}/result")
    assert result["criteria"][0]["feedback"] == [None, "Keep building on this."]
    assert result["reviews"][0] == {"strengths": [], "improvements": []}
    assert "Never shown" not in str(result)


# ---------------------------------------------------------------- corrections
def _correction(previous: str | None, new: str, **values: Any) -> dict[str, Any]:
    return {"previous_score": previous, "new_score": new, "justification": REASON} | values


async def test_tc23_a_correction_is_a_new_record(
    engine: AsyncEngine, api: httpx.AsyncClient, world: Judged
) -> None:
    await _everything_decided(world)
    await world.organizer.call("POST", f"{world.path}/release")
    await change(engine, "DELETE FROM notification_outbox")
    path = f"/submissions/{world.agreed.submission}/corrections"
    before = await rows(engine, "SELECT * FROM verification_results ORDER BY id")
    await world.organizer.call("POST", path, _correction("83.5", "85"), status=201)
    admin = await person(engine, api, "Ada Admin", "ADMINISTRATOR")
    await admin.call("POST", path, _correction("85", "84.5"), status=201)

    assert await rows(engine, "SELECT * FROM verification_results ORDER BY id") == before
    stored = await rows(
        engine, "SELECT previous_score, new_score FROM corrections ORDER BY corrected_at"
    )
    assert [(str(r["previous_score"]), str(r["new_score"])) for r in stored] == [
        ("83.5", "85"),
        ("85", "84.5"),
    ]
    logged = await events(engine, "score.corrected")
    assert [(e["actor_role"], e["details"]["new_score"]) for e in logged] == [
        ("ORGANIZER", "85"),
        ("ADMINISTRATOR", "84.5"),
    ]
    result = f"/submissions/{world.agreed.submission}/result"
    seen = await world.other_student.call("GET", result)
    assert (seen["score"], seen["is_corrected"]) == ("84.5", True)
    assert REASON not in str(seen)
    emails = await rows(engine, "SELECT template FROM notification_outbox")
    assert [email["template"] for email in emails] == ["result_corrected"] * 2


async def test_tc22_a_score_changes_in_no_other_way(
    engine: AsyncEngine, api: httpx.AsyncClient, world: Judged
) -> None:
    path = f"/submissions/{world.agreed.submission}/corrections"
    for values, status, reason in (
        (_correction("80", "85"), 409, "is now 83.5"),
        (_correction("83.5", "83.5"), 409, "is the same"),
        (_correction("83.5", "85", justification="Because."), 422, ""),
        (_correction("83.5", "101"), 422, ""),
        (_correction("83.5", "85.55"), 422, ""),
    ):
        assert reason in await world.organizer.refused("POST", path, values, status=status)
    other = await person(engine, api, "Omar Organizer", "ORGANIZER")
    for someone in (other, world.judge, world.other_student):
        await someone.refused("POST", path, _correction("83.5", "100"), status=403)
    disputed = f"/submissions/{world.disputed.submission}/corrections"
    reason = await world.organizer.refused("POST", disputed, _correction(None, "90"))
    assert "no final score yet" in reason
    assert await rows(engine, "SELECT id FROM corrections") == []


async def test_nobody_corrects_the_score_of_their_own_team(
    engine: AsyncEngine, world: Judged
) -> None:
    await change(
        engine,
        "INSERT INTO user_roles (user_id, role) VALUES (:u, 'ADMINISTRATOR')",
        u=world.other_student.id,
    )
    path = f"/submissions/{world.agreed.submission}/corrections"
    reason = await world.other_student.refused("POST", path, _correction("83.5", "100"))
    assert "your own team" in reason


async def test_two_corrections_at_once_do_not_overwrite_each_other(
    engine: AsyncEngine, world: Judged
) -> None:
    path = f"/submissions/{world.agreed.submission}/corrections"
    answers = await asyncio.gather(
        *(world.organizer.send("POST", path, _correction("83.5", new)) for new in ("85", "80"))
    )
    assert sorted(answer.status_code for answer in answers) == [201, 409]
    assert len(await rows(engine, "SELECT id FROM corrections")) == 1


# ---------------------------------------------------------------- following and completing
async def test_the_organizer_sees_what_each_result_is_waiting_for(world: Judged) -> None:
    async def waiting(someone: Person = world.organizer) -> dict[str, tuple[Any, ...]]:
        page = await someone.call("GET", f"{world.path}/submissions")
        return {
            row["id"]: (row["score"], row["waiting_for"], row["judge"])
            for row in page["submissions"]
        }

    agreed, disputed, empty = (
        str(seed.submission) for seed in (world.agreed, world.disputed, world.empty)
    )
    assert await waiting() == {
        agreed: ("83.5", "SPOT_CHECK_DRAW", None),
        disputed: (None, "JUDGE", None),
        empty: (None, "JUDGE", None),
    }
    await world.decide(world.disputed)
    await world.organizer.call("POST", f"{world.path}/spot-check")
    now = await waiting()
    assert now[agreed] == ("83.5", "SPOT_CHECK", None)
    assert now[disputed] == ("81.5", None, "Jo Judge")


async def test_a_hackathon_is_completed_after_every_release(
    engine: AsyncEngine, world: Judged
) -> None:
    path = f"{world.path}/complete"
    assert "not been released" in await world.organizer.refused("POST", path)
    await _everything_decided(world)
    await world.organizer.call("POST", f"{world.path}/release")
    assert (await world.organizer.call("POST", path))["state"] == "COMPLETED"
    # A mistake can still be put right.
    corrections = f"/submissions/{world.agreed.submission}/corrections"
    await world.organizer.call("POST", corrections, _correction("83.5", "84"), status=201)
    assert "completed" in await world.organizer.refused("POST", path)


async def test_unchecked_results_of_another_hackathon_do_not_matter(
    engine: AsyncEngine, world: Judged
) -> None:
    await evaluate(engine, raw_output(A82), raw_output(B85))
    await _everything_decided(world)
    assert (await world.organizer.call("POST", f"{world.path}/release"))["released"] == 3
