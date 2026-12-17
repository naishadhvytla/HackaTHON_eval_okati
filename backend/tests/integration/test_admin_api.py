"""Settings, the audit log and deleting accounts (FR-18, UC-13, UC-14, DEC-35, DEC-87, TC-26)."""

import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth.accounts import NotAdministratorError
from app.auth.deletion import delete_account
from app.evaluation.adapters import FixtureEvaluator
from app.verification.outcomes import FailureKind
from tests.support.api import application, client
from tests.support.benchmarks import add_accepted, add_run
from tests.support.builders import A82, B85, raw_output
from tests.support.judging import REASON, adopt, judged
from tests.support.people import Person, person, published, submitted, team
from tests.support.worker import (
    NOW,
    at,
    calls,
    change,
    config,
    events,
    outcome,
    ready,
    rows,
)
from worker.runner import process_next

pytestmark = pytest.mark.integration
ON = "auto_finalization_enabled"


@pytest.fixture
async def api(app_engine: AsyncEngine) -> AsyncIterator[httpx.AsyncClient]:
    async with client(application(engine=app_engine)) as session:
        yield session


@pytest.fixture
async def admin(engine: AsyncEngine, api: httpx.AsyncClient) -> Person:
    return await person(engine, api, "Ada Admin", "ADMINISTRATOR")


def _change(value: str, reason: str = REASON) -> dict[str, str]:
    return {"value": value, "justification": reason}


async def _settings(admin: Person) -> dict[str, Any]:
    answer = await admin.call("GET", "/admin/settings")
    return {setting["key"]: setting for setting in answer["settings"]}


# ---------------------------------------------------------------- settings
async def test_a_changed_setting_is_recorded_with_its_reason(
    engine: AsyncEngine, admin: Person
) -> None:
    before = await _settings(admin)
    assert {key: s["value"] for key, s in before.items()} == {
        ON: "false",
        "criterion_gap_limit": "0.40",
        "spot_check_share": "0.10",
        "llm_max_attempts": "3",
        "quote_check_enabled": "false",
        "weak_evidence_check_enabled": "false",
        "cut_off_marks": "off",
        "advisor_enabled": "false",
    }
    path = "/admin/settings/criterion_gap_limit"
    await admin.call("PUT", path, _change("0.30"), status=204)
    await admin.call("PUT", path, _change("0.25"), status=204)
    now = (await _settings(admin))["criterion_gap_limit"]
    assert (now["value"], now["default"], now["justification"]) == ("0.25", "0.40", REASON)
    stored = await rows(
        engine, "SELECT old_value, new_value FROM config_changes ORDER BY changed_at"
    )
    assert [(r["old_value"], r["new_value"]) for r in stored] == [
        ("0.40", "0.30"),
        ("0.30", "0.25"),
    ]
    logged = await events(engine, "setting.changed")
    assert [event["details"]["new"] for event in logged] == ["0.30", "0.25"]
    for same in ("0.25", "0.250"):
        assert "same" in await admin.refused("PUT", path, _change(same))


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("criterion_gap_limit", "0"),
        ("criterion_gap_limit", "1"),  # it would switch the rule off (DEC-49)
        ("criterion_gap_limit", "NaN"),
        ("criterion_gap_limit", "a lot"),
        ("spot_check_share", "1.1"),
        ("spot_check_share", "0.0"),  # nobody switches the check off
        ("llm_max_attempts", "4"),  # BR-09
        ("llm_max_attempts", "0"),
        ("llm_max_attempts", "2.5"),
        (ON, "yes"),
        ("quote_check_enabled", "1"),
        ("cut_off_marks", "0"),
        ("cut_off_marks", "100"),
        ("cut_off_marks", "59.55"),
        ("cut_off_marks", "none"),
    ],
)
async def test_impossible_settings_are_refused(
    engine: AsyncEngine, admin: Person, key: str, value: str
) -> None:
    answer = await admin.call("PUT", f"/admin/settings/{key}", _change(value), status=422)
    assert answer["error"]["fields"][0]["field"] == "value"
    assert await rows(engine, "SELECT id FROM config_changes") == []


async def test_only_administrators_change_settings_and_never_secrets(
    engine: AsyncEngine, api: httpx.AsyncClient, admin: Person
) -> None:
    organizer = await person(engine, api, "Olga Organizer", "ORGANIZER")
    path = "/admin/settings/spot_check_share"
    await organizer.refused("GET", "/admin/settings", status=403)
    await organizer.refused("PUT", path, _change("0.5"), status=403)
    await admin.refused("PUT", path, _change("0.5", "Because."), status=422)
    for key in ("llm_api_key", "llm_base_url", "evaluator_a_model", "d_threshold"):
        await admin.refused("PUT", f"/admin/settings/{key}", _change("x"), status=422)


async def test_auto_finalization_needs_an_accepted_benchmark_of_these_models(
    engine: AsyncEngine, admin: Person
) -> None:
    path = f"/admin/settings/{ON}"
    await add_run(engine)
    await add_accepted(engine, ("a", "another"))
    assert "benchmark" in await admin.refused("PUT", path, _change("true"))
    await add_accepted(engine)
    await admin.call("PUT", path, _change("true"), status=204)
    assert (await _settings(admin))[ON]["in_effect"] == "true"


async def test_the_page_says_when_the_benchmark_does_not_count_any_more(
    engine: AsyncEngine, admin: Person
) -> None:
    """It was switched on for two other models than those of now."""
    await change(
        engine,
        "INSERT INTO config_changes (key, old_value, new_value, justification, changed_by) "
        "VALUES (:key, 'false', 'true', :why, :who)",
        key=ON,
        why=REASON,
        who=admin.id,
    )
    now = (await _settings(admin))[ON]
    assert (now["value"], now["in_effect"]) == ("true", "false")
    # Off is always possible.
    await admin.call("PUT", f"/admin/settings/{ON}", _change("false"), status=204)


async def test_after_a_change_of_the_models_a_judge_decides_again(
    engine: AsyncEngine, app_engine: AsyncEngine, admin: Person
) -> None:
    """The benchmark was about two other models than those the worker uses now."""
    await add_accepted(engine)
    await admin.call("PUT", f"/admin/settings/{ON}", _change("true"), status=204)
    await ready(engine)
    newer = (
        FixtureEvaluator("model-a", [raw_output(A82)]),
        FixtureEvaluator("model-b-2", [raw_output(B85)]),
    )
    worker = config(
        raw_output(A82), raw_output(B85), auto_finalization_enabled=True, evaluators=newer
    )
    await process_next(app_engine, worker, clock=at(NOW))
    assert (await outcome(engine))[2] == ["AUTO_FINALIZATION_DISABLED"]


async def test_the_worker_uses_the_settings_of_the_moment(
    engine: AsyncEngine, app_engine: AsyncEngine, admin: Person
) -> None:
    await add_accepted(engine)
    await admin.call("PUT", f"/admin/settings/{ON}", _change("true"), status=204)
    await admin.call("PUT", "/admin/settings/criterion_gap_limit", _change("0.05"), status=204)
    await ready(engine)
    worker = config(raw_output(A82), raw_output(B85), auto_finalization_enabled=False)
    await process_next(app_engine, worker, clock=at(NOW))
    state, _, reasons = await outcome(engine)
    assert state == "SENT_FOR_REVIEW"
    assert {reason.split(":")[0] for reason in reasons} == {"CRITERION_GAP"}
    (stored,) = await rows(engine, "SELECT gap_limit FROM verification_results")
    assert str(stored["gap_limit"]) == "0.05"


@pytest.mark.parametrize(
    ("setting", "reason"),
    [
        (("quote_check_enabled", "true"), "QUOTE_NOT_FOUND:C1"),
        (("weak_evidence_check_enabled", "true"), "WEAK_EVIDENCE:C3"),
        (("cut_off_marks", "82"), "NEAR_CUT_OFF"),
    ],
)
async def test_an_extra_check_sends_a_project_to_a_judge_that_would_have_a_score(
    engine: AsyncEngine,
    app_engine: AsyncEngine,
    admin: Person,
    setting: tuple[str, str],
    reason: str,
) -> None:
    """82 and 85 agree, so the core would give the mean of 83.5."""
    content = json.loads(raw_output(A82))
    content["criteria"][0]["justification"] = 'The team writes "we asked two thousand people".'
    content["criteria"][2] |= {
        "insufficient_evidence": True,
        "insufficient_evidence_reason": "There is no test.",
    }
    answers = json.dumps(content), raw_output(B85)
    await add_accepted(engine)
    await admin.call("PUT", f"/admin/settings/{ON}", _change("true"), status=204)
    await ready(engine)
    await process_next(app_engine, config(*answers), clock=at(NOW))
    assert (await outcome(engine))[0] == "AUTO_FINALIZED"

    await admin.call("PUT", f"/admin/settings/{setting[0]}", _change(setting[1]), status=204)
    await ready(engine)
    await process_next(app_engine, config(*answers), clock=at(NOW))
    stored = await rows(
        engine,
        "SELECT decision, reasons, final_score FROM verification_results ORDER BY created_at",
    )
    assert [row["decision"] for row in stored] == ["AUTO_FINALIZED", "MANUAL_REVIEW"]
    assert stored[1]["reasons"] == [reason]
    assert stored[1]["final_score"] is None
    first, second = await events(engine, "job.evaluated")
    assert first["details"]["extra_checks"] == []
    assert len(second["details"]["extra_checks"]) == 1
    # Both answers are stored as before: an extension changes nothing about them.
    valid = await rows(engine, "SELECT DISTINCT validation_status FROM evaluations")
    assert [row["validation_status"] for row in valid] == ["VALID"]


async def test_the_worker_tries_as_often_as_the_setting_says(
    engine: AsyncEngine, app_engine: AsyncEngine, admin: Person
) -> None:
    await admin.call("PUT", "/admin/settings/llm_max_attempts", _change("2"), status=204)
    await ready(engine)
    worker = config(raw_output(A82), FailureKind.TIMEOUT)
    await process_next(app_engine, worker, clock=at(NOW))
    assert calls(worker) == [1, 2]


async def test_the_organizer_draws_with_the_share_of_the_moment(
    engine: AsyncEngine, api: httpx.AsyncClient, admin: Person
) -> None:
    world = await judged(engine, api)
    share = "/admin/settings/spot_check_share"
    for value in ("0.5", "0.75"):
        await admin.call("PUT", share, _change(value), status=204)
    await world.organizer.call("POST", f"{world.path}/spot-check")
    (stored,) = await rows(engine, "SELECT share FROM spot_checks")
    assert str(stored["share"]) == "0.75"


# ---------------------------------------------------------------- the audit log
async def test_administrators_search_the_log(
    engine: AsyncEngine, api: httpx.AsyncClient, admin: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    student = await person(engine, api, "Asha Rao")
    newest = (await admin.call("GET", "/admin/audit"))["events"]
    assert [event["action"] for event in newest] == ["account.registered"] * 2
    assert newest[0]["entity_id"] == str(student.id)
    found = await admin.call("GET", f"/admin/audit?entity_id={admin.id}")
    assert [event["actor_id"] for event in found["events"]] == [str(admin.id)]
    none = await admin.call("GET", "/admin/audit?action=role.granted")
    assert (none["events"], none["next_before"]) == ([], None)

    monkeypatch.setattr("app.audit.store.PAGE_SIZE", 1)
    first = await admin.call("GET", "/admin/audit")
    second = await admin.call("GET", f"/admin/audit?before={first['next_before']}")
    assert [first["events"][0]["sequence"], second["events"][0]["sequence"]] == [2, 1]
    assert second["next_before"] is None
    for path in ("/admin/audit", "/admin/audit/check"):
        method = "POST" if path.endswith("check") else "GET"
        await student.refused(method, path, status=403)


async def test_tc26_the_check_names_a_changed_row(engine: AsyncEngine, admin: Person) -> None:
    good = await admin.call("POST", "/admin/audit/check")
    (row,) = await rows(engine, "SELECT row_hash FROM audit_logs")
    assert good == {
        "is_intact": True,
        "checked": 1,
        "first_bad_sequence": None,
        "jobs_without_event": 0,
        "matches_anchor": None,
        "anchor": f"1:{row['row_hash']}",
    }
    await change(engine, "ALTER TABLE audit_logs DISABLE TRIGGER USER")
    await change(engine, "UPDATE audit_logs SET event_json = replace(event_json, 'owner', 'x')")
    bad = await admin.call("POST", "/admin/audit/check")
    assert (bad["is_intact"], bad["first_bad_sequence"]) == (False, 1)


@pytest.mark.parametrize("damage", ["x", "[1]", "{}", '{"sequence": 1}'])
async def test_tc26_a_destroyed_row_does_not_stop_the_check(
    engine: AsyncEngine, api: httpx.AsyncClient, admin: Person, damage: str
) -> None:
    """The check and the log have to work in exactly this case."""
    await person(engine, api, "Asha Rao")
    await change(engine, "ALTER TABLE audit_logs DISABLE TRIGGER USER")
    await change(engine, "UPDATE audit_logs SET event_json = :d WHERE sequence = 1", d=damage)
    bad = await admin.call("POST", "/admin/audit/check")
    assert (bad["is_intact"], bad["first_bad_sequence"]) == (False, 1)
    shown = (await admin.call("GET", "/admin/audit"))["events"]
    assert [(event["sequence"], event["is_readable"]) for event in shown] == [(2, True), (1, False)]
    found = await admin.call("GET", "/admin/audit?action=account.registered")
    assert [event["sequence"] for event in found["events"]] == [2]


async def test_tc26_an_anchor_shows_that_the_end_was_cut_off(
    engine: AsyncEngine, api: httpx.AsyncClient, admin: Person
) -> None:
    await person(engine, api, "Asha Rao")
    path = "/admin/audit/check"
    earlier = {"anchor": (await admin.call("POST", path))["anchor"]}
    assert (await admin.call("POST", path, earlier))["matches_anchor"] is True
    await change(engine, "ALTER TABLE audit_logs DISABLE TRIGGER USER")
    await change(engine, "DELETE FROM audit_logs WHERE sequence = 2")
    assert (await admin.call("POST", path))["is_intact"] is True  # what is left is in order
    cut = await admin.call("POST", path, earlier)
    assert (cut["is_intact"], cut["matches_anchor"]) == (False, False)
    await admin.refused("POST", path, {"anchor": "2:x"}, status=422)


# ---------------------------------------------------------------- deleting accounts
async def test_an_account_without_a_history_is_deleted(
    engine: AsyncEngine, api: httpx.AsyncClient, admin: Person
) -> None:
    student = await person(engine, api, "Asha Rao")
    path = f"/admin/users/{student.id}"
    assert await admin.call("DELETE", path) == {"is_deleted": True}
    others = "SELECT id FROM users WHERE id NOT IN (SELECT approved_by FROM benchmark_approvals)"
    assert len(await rows(engine, others)) == 1
    await admin.refused("DELETE", path, status=404)
    await student.refused("GET", "/account", status=403)
    (event,) = await events(engine, "account.deleted")
    assert event["details"] == {"is_anonymous": False}
    assert "Asha" not in str(await events(engine))


async def test_an_account_with_a_history_becomes_anonymous(
    engine: AsyncEngine, api: httpx.AsyncClient, admin: Person
) -> None:
    """DEC-87: the decision stays, and nobody can tell from it who made it."""
    world = await judged(engine, api)
    await world.decide(world.disputed)
    before = await rows(engine, "SELECT * FROM manual_reviews")
    path = f"/admin/users/{world.judge.id}"
    assert await admin.call("DELETE", path) == {"is_deleted": False}
    (user,) = await rows(engine, "SELECT email FROM users WHERE id = :u", u=world.judge.id)
    assert user["email"] == f"{world.judge.id}@deleted.invalid"
    for table in ("user_profiles", "user_roles"):
        sql = f"SELECT user_id FROM {table} WHERE user_id = :u"
        assert await rows(engine, sql, u=world.judge.id) == []
    mail = "SELECT id FROM notification_outbox WHERE recipient_id = :u"
    assert await rows(engine, mail, u=world.judge.id) == []
    assert await rows(engine, "SELECT * FROM manual_reviews") == before
    await world.judge.refused("GET", "/reviews", status=403)
    back = {"display_name": "Jo Judge"}
    assert "was deleted" in await world.judge.refused("POST", "/account", back)
    page = await world.organizer.call("GET", f"{world.path}/submissions")
    assert [row["judge"] for row in page["submissions"]] == [None, None, None]


async def test_a_name_is_kept_while_it_is_needed(
    engine: AsyncEngine, api: httpx.AsyncClient, admin: Person
) -> None:
    """Until the evidence is frozen, names have to be removed from it (DEC-90)."""
    organizer = await person(engine, api, "Olga Organizer", "ORGANIZER")
    hackathon_id = await published(organizer)
    asha = await person(engine, api, "Asha Rao")
    await submitted(asha, hackathon_id)
    assert "being evaluated" in await admin.refused("DELETE", f"/admin/users/{asha.id}")
    ben = await person(engine, api, "Ben Li")
    await team(ben, hackathon_id, "Beta")
    assert "leave" in await admin.refused("DELETE", f"/admin/users/{ben.id}")
    assert "not completed" in await admin.refused("DELETE", f"/admin/users/{organizer.id}")
    world = await judged(engine, api)
    await world.assign(world.disputed)
    assert "to judge" in await admin.refused("DELETE", f"/admin/users/{world.judge.id}")
    for someone in (organizer, asha, ben, world.judge):
        sql = "SELECT user_id FROM user_profiles WHERE user_id = :u"
        assert len(await rows(engine, sql, u=someone.id)) == 1


async def test_an_administrator_who_has_just_lost_the_role_deletes_nobody(
    engine: AsyncEngine, api: httpx.AsyncClient, admin: Person
) -> None:
    """The role is checked again under the lock, after the request was let in."""
    student = await person(engine, api, "Asha Rao")
    async with engine.begin() as connection:
        with pytest.raises(NotAdministratorError):
            await delete_account(connection, admin.id, student.id, NOW)


async def test_nobody_writes_to_an_anonymous_account(
    engine: AsyncEngine, api: httpx.AsyncClient, admin: Person
) -> None:
    world = await judged(engine, api)
    await world.decide(world.disputed)
    await admin.call("DELETE", f"/admin/users/{world.student.id}")
    await change(engine, "DELETE FROM notification_outbox")
    only = {"submission_ids": [str(world.disputed.submission)]}
    await world.organizer.call("POST", f"{world.path}/release", only)
    assert await rows(engine, "SELECT id FROM notification_outbox") == []


async def test_the_last_administrator_stays(
    engine: AsyncEngine, api: httpx.AsyncClient, admin: Person
) -> None:
    path = f"/admin/users/{admin.id}"
    assert "last administrator" in await admin.refused("DELETE", path)
    other = await person(engine, api, "Olga Organizer", "ORGANIZER")
    await other.refused("DELETE", path, status=403)
    await other.refused("DELETE", f"/admin/users/{uuid.uuid4()}", status=403)


async def test_a_team_keeps_its_place_for_someone_who_is_gone(
    engine: AsyncEngine, api: httpx.AsyncClient, admin: Person
) -> None:
    world = await judged(engine, api)
    await world.decide(world.disputed)
    only = {"submission_ids": [str(world.disputed.submission)]}
    await world.organizer.call("POST", f"{world.path}/release", only)
    assert await admin.call("DELETE", f"/admin/users/{world.student.id}") == {"is_deleted": False}
    (member,) = await rows(
        engine, "SELECT user_id FROM team_members WHERE team_id = :t", t=world.disputed.team
    )
    assert member["user_id"] == world.student.id
    path = f"/hackathons/{world.disputed.hackathon}/team"
    friend = await adopt(engine, api, world.student.id, "New Name")
    assert [m["name"] for m in (await friend.call("GET", path))["members"]] == ["New Name"]
