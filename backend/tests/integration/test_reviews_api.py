"""Judges: assignment, queue, comparison and decision (FR-14, UC-09 to UC-11, TC-21)."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from app.domain.refusals import NoAccessError
from app.domain.roles import Role
from app.evaluation.prompts import PROMPT_VERSION
from app.review.comparison import load_for_judge
from app.review.decisions import decide
from app.verification.outcomes import FailureKind
from tests.support.api import application, client
from tests.support.builders import A80, A84_GAP, B85_GAP, raw_output
from tests.support.judging import REASON, Judged, adopt, judged
from tests.support.people import person
from tests.support.worker import NOW, change, events, ready, rows

pytestmark = pytest.mark.integration


@pytest.fixture
async def api(app_engine: AsyncEngine) -> AsyncIterator[httpx.AsyncClient]:
    async with client(application(engine=app_engine)) as session:
        yield session


@pytest.fixture
async def world(engine: AsyncEngine, api: httpx.AsyncClient) -> Judged:
    return await judged(engine, api)


def _decision(**values: Any) -> dict[str, Any]:
    return {"final_score": "81.5", "justification": REASON} | values


# ---------------------------------------------------------------- assigning
async def test_an_organizer_assigns_a_judge_who_is_told(engine: AsyncEngine, world: Judged) -> None:
    listed = await world.organizer.call("GET", f"{world.path}/judges")
    assert listed["judges"] == [
        {"id": str(world.judge.id), "name": "Jo Judge", "takes_part": False}
    ]
    assert await world.judge.call("GET", "/reviews") == {"reviews": []}
    await world.assign(world.disputed)
    await world.assign(world.disputed)  # a second click changes nothing
    (event,) = await events(engine, "review.assigned")
    assert (event["actor_id"], event["details"]["judge_id"]) == (
        str(world.organizer.id),
        str(world.judge.id),
    )
    (email,) = await rows(engine, "SELECT recipient_id, template FROM notification_outbox")
    assert email == {"recipient_id": world.judge.id, "template": "review_assigned"}
    ((queued,),) = [(await world.judge.call("GET", "/reviews"))["reviews"]]
    assert (queued["job_id"], queued["kind"], queued["is_done"]) == (
        str(world.jobs[world.disputed.submission]),
        "DECISION",
        False,
    )
    assert "team" not in queued  # judges do not need to know whose work it is


async def test_a_judge_can_be_replaced_until_the_decision(
    engine: AsyncEngine, api: httpx.AsyncClient, world: Judged
) -> None:
    second = await person(engine, api, "Kim Judge", "JUDGE")
    await world.assign(world.disputed)
    await world.assign(world.disputed, second)
    await world.judge.refused("GET", world.review(world.disputed), status=403)
    await second.call("POST", f"{world.review(world.disputed)}/decision", _decision())
    path = f"/submissions/{world.disputed.submission}/judge"
    assert "already" in await world.organizer.refused("PUT", path, {"judge_id": str(second.id)})
    replaced = (await events(engine, "review.assigned"))[1]["details"]
    assert replaced["previous_judge_id"] == str(world.judge.id)


async def test_tc21_nobody_judges_where_they_take_part(engine: AsyncEngine, world: Judged) -> None:
    """FR-14(c), for every team of the hackathon: the others are competitors."""
    for student in (world.student, world.other_student):
        await adopt(engine, student.api, student.id, student.name, "JUDGE")
        path = f"/submissions/{world.disputed.submission}/judge"
        reason = await world.organizer.refused("PUT", path, {"judge_id": str(student.id)})
        assert "takes part" in reason
    assert await rows(engine, "SELECT id FROM review_assignments") == []


async def test_only_what_needs_a_judge_gets_one(
    engine: AsyncEngine, api: httpx.AsyncClient, world: Judged
) -> None:
    body = {"judge_id": str(world.judge.id)}
    agreed = f"/submissions/{world.agreed.submission}/judge"
    assert "does not need a judge" in await world.organizer.refused("PUT", agreed, body)
    waiting = await ready(engine, like=world.disputed)
    pending = f"/submissions/{waiting.submission}/judge"
    assert "not been evaluated" in await world.organizer.refused("PUT", pending, body)
    disputed = f"/submissions/{world.disputed.submission}/judge"
    nobody = {"judge_id": str(world.student.id)}
    assert "not a judge" in await world.organizer.refused("PUT", disputed, nobody)
    other = await person(engine, api, "Omar Organizer", "ORGANIZER")
    for someone in (other, world.judge, world.student):
        await someone.refused("PUT", disputed, body, status=403)
        await someone.refused("GET", f"{world.path}/judges", status=403)


# ---------------------------------------------------------------- the comparison
async def test_the_judge_sees_both_evaluations_side_by_side(world: Judged) -> None:
    await world.assign(world.disputed)
    review = await world.judge.call("GET", world.review(world.disputed))
    assert (review["sa"], review["sb"], review["d"], review["threshold"]) == (
        "80",
        "85.01",
        "5.01",
        "5.00",
    )
    assert review["reasons"] == ["D_ABOVE_THRESHOLD"]
    first = review["criteria"][0]
    assert (first["criterion_id"], first["max_marks"]) == ("C1", "15")
    assert (first["a"]["score"], first["b"]["score"], first["gap"]) == ("12", "13", "1")
    assert first["is_gap_above_limit"] is False
    assert first["a"]["evidence"] == ["F1:p1:s1"]
    assert first["a"]["justification"] == "The evidence shows this clearly."
    units = {unit["unit_id"]: unit["text"] for unit in review["evidence"]}
    assert "Lunch queues" in units["F1:p1:s1"]
    for evaluation in (review["evaluation_a"], review["evaluation_b"]):
        assert (evaluation["outcome"], evaluation["validation_status"]) == ("COMPLETED", "VALID")
        assert evaluation["strengths"] == ["Clear problem statement"]
        assert evaluation["prompt_version"] == PROMPT_VERSION
    assert review["decision"] is None


async def test_the_judge_sees_gaps_failures_and_what_could_not_be_used(
    engine: AsyncEngine, api: httpx.AsyncClient
) -> None:
    gap = await judged(engine, api, a=raw_output(A84_GAP), b=raw_output(B85_GAP))
    await gap.assign(gap.disputed)
    review = await gap.judge.call("GET", gap.review(gap.disputed))
    above = [c["criterion_id"] for c in review["criteria"] if c["is_gap_above_limit"]]
    assert (above, review["reasons"]) == (["C2"], ["CRITERION_GAP:C2"])


async def test_an_invalid_answer_is_shown_as_it_is(
    engine: AsyncEngine, api: httpx.AsyncClient
) -> None:
    """FR-14(e) and FR-09: nothing is hidden or repaired, and its scores are not used."""
    wrong = raw_output(A80, rubric_version="other")
    world = await judged(engine, api, a=wrong, b=FailureKind.TIMEOUT)
    await world.assign(world.disputed)
    review = await world.judge.call("GET", world.review(world.disputed))
    a, b = review["evaluation_a"], review["evaluation_b"]
    assert (a["validation_status"], a["raw_output"]) == ("INVALID", wrong)
    assert [gate["name"] for gate in a["failed_gates"]] != []
    assert (b["outcome"], b["failure_kind"], b["attempts"]) == ("FAILED", "TIMEOUT", 3)
    assert review["criteria"][0]["a"] is None
    assert (review["sa"], review["d"]) == (None, None)


async def test_tc21_a_review_opens_only_for_its_judge_and_the_organizer(
    engine: AsyncEngine, api: httpx.AsyncClient, world: Judged
) -> None:
    path = world.review(world.disputed)
    await world.judge.refused("GET", path, status=403)  # not assigned yet
    await world.assign(world.disputed)
    other_judge = await person(engine, api, "Kim Judge", "JUDGE")
    for someone in (other_judge, world.student, world.other_student):
        await someone.refused("GET", path, status=403)
        await someone.refused("POST", f"{path}/decision", _decision(), status=403)
    assert (await world.organizer.call("GET", path))["d"] == "5.01"
    await world.organizer.refused("POST", f"{path}/decision", _decision(), status=403)
    await world.judge.refused("GET", f"/reviews/{uuid.uuid4()}", status=403)


# ---------------------------------------------------------------- the decision
async def test_the_judge_decides_and_the_ai_outputs_stay(
    engine: AsyncEngine, world: Judged
) -> None:
    await world.assign(world.disputed)
    before = await rows(engine, "SELECT * FROM evaluations ORDER BY id")
    path = world.review(world.disputed)
    scores = {"C1": "12.0", "C2": "16", "C3": "20.5", "C4": "16", "C5": "8E+0", "C6": "9"}
    body = _decision(
        criterion_scores=scores,
        student_comment="Good work on the forecast.",
        judge_notes="Check the pilot's numbers next year.",
    )
    decided = await world.judge.call("POST", f"{path}/decision", body)
    assert decided["decision"]["final_score"] == "81.5"
    assert decided["decision"]["criterion_scores"] == scores | {"C1": "12", "C5": "8"}
    assert await rows(engine, "SELECT * FROM evaluations ORDER BY id") == before
    (row,) = await rows(
        engine,
        "SELECT s.state, j.state AS job FROM submissions s "
        "JOIN evaluation_jobs j ON j.submission_id = s.id WHERE s.id = :s",
        s=world.disputed.submission,
    )
    assert row == {"state": "FINALIZED", "job": "FINALIZED"}
    (event,) = await events(engine, "review.finalized")
    assert event["actor_id"] == str(world.judge.id)
    assert event["details"]["final_score"] == "81.5"
    assert event["details"]["from"] == "PENDING_HUMAN_REVIEW"
    (done,) = (await world.judge.call("GET", "/reviews"))["reviews"]
    assert done["is_done"] is True


async def test_tc21_a_decision_is_made_once(engine: AsyncEngine, world: Judged) -> None:
    await world.assign(world.disputed)
    path = f"{world.review(world.disputed)}/decision"
    answers = await asyncio.gather(
        *(world.judge.send("POST", path, _decision(final_score=s)) for s in ("81.5", "90"))
    )
    assert sorted(answer.status_code for answer in answers) == [200, 409]
    assert "already decided" in await world.judge.refused("POST", path, _decision())
    check = path.replace("/decision", "/spot-check")
    assert "your decision" in await world.judge.refused("POST", check, {"agrees": True})
    assert len(await rows(engine, "SELECT id FROM manual_reviews")) == 1


@pytest.mark.parametrize(
    ("values", "field"),
    [
        ({"justification": "Too short."}, "justification"),
        ({"justification": "\u200b" * 40}, "justification"),
        ({"final_score": "100.1"}, "final_score"),
        ({"final_score": "-1"}, "final_score"),
        ({"final_score": "81.55"}, "final_score"),
        ({"final_score": "NaN"}, "final_score"),
        ({"final_score": None}, "final_score"),  # there is evidence to score
        ({"criterion_scores": {"C1": "12"}}, "criterion_scores"),
        ({"criterion_scores": {"C1": "99"}}, "criterion_scores"),
    ],
)
async def test_tc21_a_decision_needs_a_score_and_a_reason(
    engine: AsyncEngine, world: Judged, values: dict[str, Any], field: str
) -> None:
    await world.assign(world.disputed)
    path = f"{world.review(world.disputed)}/decision"
    answer = await world.judge.call("POST", path, _decision(**values), status=422)
    assert [problem["field"] for problem in answer["error"]["fields"]] == [field]
    assert await rows(engine, "SELECT id FROM manual_reviews") == []


@pytest.mark.parametrize(
    ("scores", "reason"),
    [
        ({"C1": "16", "C2": "16", "C3": "20", "C4": "16", "C5": "8", "C6": "5.5"}, "at most 15"),
        ({"C1": "12", "C2": "16", "C3": "20", "C4": "16", "C5": "8", "C6": "9"}, "add up to 81"),
        ({"C1": "12", "C2": "16", "C3": "20", "C4": "16", "C5": "8", "C9": "9"}, "every criterion"),
    ],
)
async def test_criterion_scores_fit_the_rubric_and_the_final_score(
    world: Judged, scores: dict[str, str], reason: str
) -> None:
    await world.assign(world.disputed)
    path = f"{world.review(world.disputed)}/decision"
    answer = await world.judge.call("POST", path, _decision(criterion_scores=scores), status=422)
    assert reason in answer["error"]["fields"][0]["message"]


async def test_a_project_without_evidence_can_stay_without_a_score(
    engine: AsyncEngine, world: Judged
) -> None:
    """DEC-24: no AI score exists, and the judge may leave it at that."""
    await world.assign(world.empty)
    review = await world.judge.call("GET", world.review(world.empty))
    assert (review["evidence"], review["reasons"]) == ([], ["UNSUPPORTED"])
    path = f"{world.review(world.empty)}/decision"
    decided = await world.judge.call("POST", path, _decision(final_score=None))
    assert decided["decision"]["final_score"] is None
    (after,) = await rows(
        engine, "SELECT state FROM submissions WHERE id = :s", s=world.empty.submission
    )
    assert after["state"] == "FINALIZED"


async def test_the_program_itself_knows_who_may_judge(engine: AsyncEngine, world: Judged) -> None:
    """Here without the personal rules of the database, which would hide the job as well."""
    job, stranger = world.jobs[world.disputed.submission], uuid.uuid4()
    await world.assign(world.disputed)
    async with engine.begin() as connection:
        with pytest.raises(NoAccessError):
            await load_for_judge(connection, job, stranger, [Role.JUDGE, Role.ORGANIZER])
        with pytest.raises(NoAccessError):
            await load_for_judge(connection, job, world.judge.id, [Role.STUDENT])
        with pytest.raises(NoAccessError):
            await decide(
                connection,
                job,
                stranger,
                final_score=Decimal(80),
                criterion_scores=None,
                justification=REASON,
                student_comment=None,
                judge_notes=None,
                now=NOW,
            )


async def test_an_administrator_does_not_see_the_own_teams_evaluation(
    engine: AsyncEngine, api: httpx.AsyncClient, world: Judged
) -> None:
    path = world.review(world.disputed)
    admin = await person(engine, api, "Ada Admin", "ADMINISTRATOR")
    assert (await admin.call("GET", path))["d"] == "5.01"
    await adopt(engine, api, world.student.id, "Asha Rao", "ADMINISTRATOR")
    await world.student.refused("GET", path, status=403)
    assert (await world.student.call("GET", world.review(world.agreed)))["d"] == "3"


async def test_a_review_opens_only_after_the_evaluation(engine: AsyncEngine, world: Judged) -> None:
    waiting = await ready(engine, like=world.disputed)
    (job,) = await rows(
        engine, "SELECT id FROM evaluation_jobs WHERE submission_id = :s", s=waiting.submission
    )
    reason = await world.organizer.refused("GET", f"/reviews/{job['id']}")
    assert "still being evaluated" in reason


async def test_a_fault_of_ours_is_no_reason_to_give_no_score(
    engine: AsyncEngine, world: Judged
) -> None:
    """The evidence could not be read, but the judge can open the files."""
    await change(engine, "ALTER TABLE verification_results DISABLE TRIGGER USER")
    await change(engine, """UPDATE verification_results SET reasons = '["VERIFICATION_MISSING"]'""")
    await world.assign(world.empty)
    path = f"{world.review(world.empty)}/decision"
    await world.judge.refused("POST", path, _decision(final_score=None), status=422)
    await world.judge.call("POST", path, _decision())


async def test_the_judge_is_told_when_the_evidence_was_deleted(
    engine: AsyncEngine, world: Judged
) -> None:
    await world.assign(world.disputed)
    path = world.review(world.disputed)
    assert (await world.judge.call("GET", path))["is_text_deleted"] is False
    await change(engine, "ALTER TABLE evaluation_packages DISABLE TRIGGER USER")
    await change(engine, "UPDATE evaluation_packages SET package_json = NULL")
    review = await world.judge.call("GET", path)
    assert (review["is_text_deleted"], review["evidence"]) == (True, [])


async def test_tc25_without_its_log_entry_there_is_no_decision(
    engine: AsyncEngine, world: Judged
) -> None:
    await world.assign(world.disputed)
    await change(engine, "REVOKE INSERT ON audit_logs FROM dual_lens_app")
    path = f"{world.review(world.disputed)}/decision"
    await world.judge.refused("POST", path, _decision())
    assert await rows(engine, "SELECT id FROM manual_reviews") == []
    (row,) = await rows(
        engine, "SELECT state FROM submissions WHERE id = :s", s=world.disputed.submission
    )
    assert row["state"] == "PENDING_HUMAN_REVIEW"


async def test_a_judge_without_the_role_sees_nothing_any_more(
    engine: AsyncEngine, world: Judged
) -> None:
    await world.assign(world.disputed)
    await change(
        engine, "DELETE FROM user_roles WHERE user_id = :u AND role = 'JUDGE'", u=world.judge.id
    )
    path = world.review(world.disputed)
    await world.judge.refused("GET", path, status=403)
    await world.judge.refused("POST", f"{path}/decision", _decision(), status=403)
