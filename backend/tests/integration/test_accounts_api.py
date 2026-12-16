"""Registration, profiles and roles through the API, with the limited database login (FR-01)."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Any

import httpx
import pytest
from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth.accounts import Account, register
from app.auth.signed_in import require_role
from app.auth.tokens import Claims
from app.db.person import as_person
from app.domain.roles import Role
from scripts import bootstrap_admin
from tests.support.api import application, client
from tests.support.auth import KeyServer, bearer, claims, token
from tests.support.worker import NOW, change, events, rows

pytestmark = pytest.mark.integration
ADMIN, ASHA = uuid.uuid4(), uuid.uuid4()
ADMIN_HEADERS = bearer(ADMIN, "admin@college.example")
ASHA_HEADERS = bearer(ASHA, "asha@student.example")
PROFILE = {"display_name": "Asha Rao", "college": "Hilltop College"}
GIVE = "INSERT INTO user_roles (user_id, role) VALUES (:u, :r)"


@pytest.fixture
async def api(app_engine: AsyncEngine) -> AsyncIterator[httpx.AsyncClient]:
    async with client(application(engine=app_engine)) as session:
        yield session


async def _register(api: httpx.AsyncClient, headers: dict[str, str], **body: Any) -> dict[str, Any]:
    response = await api.post("/account", headers=headers, json=PROFILE | body)
    assert response.status_code == 201, response.text
    account: dict[str, Any] = response.json()
    return account


async def _admin(engine: AsyncEngine, api: httpx.AsyncClient) -> None:
    await _register(api, ADMIN_HEADERS, display_name="Meera Iyer")
    await change(engine, GIVE, u=ADMIN, r="ADMINISTRATOR")


async def _roles(engine: AsyncEngine, user: uuid.UUID) -> set[str]:
    stored = await rows(engine, "SELECT role FROM user_roles WHERE user_id = :u", u=user)
    return {row["role"] for row in stored}


def _path(user: uuid.UUID, role: str) -> str:
    return f"/admin/users/{user}/roles/{role}"


# ---------------------------------------------------------------- registering
async def test_tc01_public_signup_is_student(engine: AsyncEngine, api: httpx.AsyncClient) -> None:
    """Whatever the request or the token asks for (FR-01(a))."""
    asked = claims(
        ASHA, user_metadata={"role": "ADMINISTRATOR"}, app_metadata={"roles": ["ORGANIZER"]}
    )
    account = await _register(
        api,
        {"Authorization": f"Bearer {token(asked)}"},
        role="ADMINISTRATOR",
        roles=["ADMINISTRATOR"],
        granted_by=str(ASHA),
    )
    assert account["roles"] == ["STUDENT"]
    assert await _roles(engine, ASHA) == {"STUDENT"}
    (event,) = await events(engine, "account.registered")
    assert event["entity_id"] == str(ASHA)
    assert "asha" not in str(event).casefold()  # the log has no names or addresses


async def test_registering_again_changes_nothing(
    engine: AsyncEngine, api: httpx.AsyncClient
) -> None:
    await _register(api, ASHA_HEADERS)
    again = await api.post("/account", headers=ASHA_HEADERS, json={"display_name": "Other Name"})
    assert (again.status_code, again.json()["display_name"]) == (200, "Asha Rao")
    assert len(await events(engine, "account.registered")) == 1


async def test_registering_twice_at_once_makes_one_account(
    engine: AsyncEngine, app_engine: AsyncEngine
) -> None:
    """For many people, because the two requests have to meet at exactly the wrong moment."""

    async def register_twice(number: int) -> list[int]:
        user = uuid.uuid4()
        mine = Claims(user, f"person-{number}@student.example")

        async def once() -> bool:
            async with as_person(app_engine, user) as connection:
                _, is_new = await register(connection, mine, name="Asha Rao", college=None, now=NOW)
                return is_new

        return sorted(await asyncio.gather(once(), once()))

    for number in range(60):
        assert await register_twice(number) == [False, True]
    assert len(await events(engine, "account.registered")) == 60


async def test_one_address_has_one_account(api: httpx.AsyncClient) -> None:
    await _register(api, ASHA_HEADERS)
    other = bearer(uuid.uuid4(), "ASHA@student.example")
    response = await api.post("/account", headers=other, json=PROFILE)
    assert (response.status_code, response.json()["error"]["code"]) == (409, "CONFLICT")


@pytest.mark.parametrize(
    "name", ["", " ", "A", "12345", "asha@student.example", "x" * 101, "\u200b\u200b", "A\x00."]
)
async def test_a_real_name_is_needed_because_it_has_to_be_removed_later(
    api: httpx.AsyncClient, name: str
) -> None:
    response = await api.post("/account", headers=ASHA_HEADERS, json={"display_name": name})
    assert response.status_code == 422
    assert response.json()["error"]["fields"][0]["field"] == "display_name"


async def test_names_in_any_script_are_tidied_and_kept(api: httpx.AsyncClient) -> None:
    account = await _register(api, ASHA_HEADERS, display_name="  आशा \n राव ", college="  ")
    assert (account["display_name"], account["college"]) == ("आशा राव", None)


# ---------------------------------------------------------------- the own account
async def test_nobody_gets_in_without_a_valid_token(api: httpx.AsyncClient) -> None:
    await _register(api, ASHA_HEADERS)
    old = token(claims(ASHA, exp=1))
    cases: tuple[dict[str, str], ...] = (
        {},
        {"Authorization": "Bearer"},
        {"Authorization": "Basic abc"},
        {"Authorization": f"Bearer {old}"},
    )
    for headers in cases:
        response = await api.get("/account", headers=headers)
        assert (response.status_code, response.json()["error"]["code"]) == (401, "NOT_SIGNED_IN")
        assert response.headers["www-authenticate"] == "Bearer"


async def test_someone_signed_in_but_not_registered_is_told_so(api: httpx.AsyncClient) -> None:
    response = await api.get("/account", headers=ASHA_HEADERS)
    assert (response.status_code, response.json()["error"]["code"]) == (403, "NOT_REGISTERED")


async def test_people_see_and_change_their_own_profile(api: httpx.AsyncClient) -> None:
    await _register(api, ASHA_HEADERS)
    changed = await api.put(
        "/account", headers=ASHA_HEADERS, json={"display_name": "Asha R. Rao", "college": None}
    )
    assert changed.status_code == 200
    seen = (await api.get("/account", headers=ASHA_HEADERS)).json()
    assert seen == {
        "id": str(ASHA),
        "email": "asha@student.example",
        "display_name": "Asha R. Rao",
        "college": None,
        "roles": ["STUDENT"],
    }


async def test_signing_in_is_recorded_and_updates_the_address(
    engine: AsyncEngine, api: httpx.AsyncClient
) -> None:
    await _register(api, ASHA_HEADERS)
    response = await api.post("/account/sign-in", headers=bearer(ASHA, "asha@new.example"))
    assert (response.status_code, response.json()["email"]) == (200, "asha@new.example")
    (event,) = await events(engine, "account.signed_in")
    assert event["actor_id"] == str(ASHA)
    assert event["details"] == {"address_changed": True}


async def test_an_address_that_belongs_to_someone_else_is_not_taken_over(
    api: httpx.AsyncClient,
) -> None:
    await _register(api, ASHA_HEADERS)
    await _register(api, ADMIN_HEADERS)
    response = await api.post("/account/sign-in", headers=bearer(ASHA, "admin@college.example"))
    assert response.status_code == 409


async def test_during_an_outage_nobody_is_told_to_sign_in_again(app_engine: AsyncEngine) -> None:
    server = KeyServer()
    server.answer = httpx.Response(500)
    app = application(engine=app_engine, keys=server)
    async with client(app) as session:
        response = await session.get("/account", headers=ASHA_HEADERS)
    assert (response.status_code, response.json()["error"]["code"]) == (503, "UNAVAILABLE")


async def test_saving_the_same_profile_again_leaves_the_log_alone(
    engine: AsyncEngine, api: httpx.AsyncClient
) -> None:
    await _register(api, ASHA_HEADERS)
    for name in ("Asha Rao", "Asha Rao", "Asha R. Rao", "Asha R. Rao"):
        body = PROFILE | {"display_name": name}
        assert (await api.put("/account", headers=ASHA_HEADERS, json=body)).status_code == 200
    assert len(await events(engine, "account.profile_changed")) == 1


async def test_one_person_cannot_fill_the_log(engine: AsyncEngine, api: httpx.AsyncClient) -> None:
    await _register(api, ASHA_HEADERS)
    codes = [
        (await api.post("/account/sign-in", headers=ASHA_HEADERS)).status_code for _ in range(40)
    ]
    assert codes.count(200) < 40
    assert set(codes) == {200, 429}
    await _register(api, ADMIN_HEADERS)  # others are not affected


async def test_without_supabase_signing_in_is_not_available(app_engine: AsyncEngine) -> None:
    async with client(application(engine=app_engine, has_supabase=False)) as session:
        response = await session.get("/account", headers=ASHA_HEADERS)
    assert (response.status_code, response.json()["error"]["code"]) == (503, "UNAVAILABLE")


# ---------------------------------------------------------------- roles
async def test_an_administrator_grants_and_takes_away_roles(
    engine: AsyncEngine, api: httpx.AsyncClient
) -> None:
    await _admin(engine, api)
    await _register(api, ASHA_HEADERS)
    for _ in range(2):  # the second time changes nothing
        granted = await api.put(_path(ASHA, "JUDGE"), headers=ADMIN_HEADERS)
        assert (granted.status_code, granted.json()["roles"]) == (200, ["JUDGE", "STUDENT"])
    removed = await api.delete(_path(ASHA, "JUDGE"), headers=ADMIN_HEADERS)
    assert removed.json()["roles"] == ["STUDENT"]

    (grant,) = await events(engine, "role.granted")
    assert (grant["actor_id"], grant["entity_id"]) == (str(ADMIN), str(ASHA))
    assert grant["details"] == {
        "role": "JUDGE",
        "before": ["STUDENT"],
        "after": ["JUDGE", "STUDENT"],
    }
    assert len(await events(engine, "role.revoked")) == 1


async def test_only_administrators_change_roles(
    engine: AsyncEngine, api: httpx.AsyncClient
) -> None:
    await _admin(engine, api)
    await _register(api, ASHA_HEADERS)
    for role in ("ORGANIZER", "JUDGE"):
        await change(engine, GIVE, u=ASHA, r=role)
    before = await _roles(engine, ASHA)
    for attempt in (
        api.put(_path(ASHA, "ADMINISTRATOR"), headers=ASHA_HEADERS),
        api.delete(_path(ADMIN, "ADMINISTRATOR"), headers=ASHA_HEADERS),
        api.post("/admin/users/search", headers=ASHA_HEADERS, json={}),
    ):
        response = await attempt
        assert (response.status_code, response.json()["error"]["code"]) == (403, "FORBIDDEN")
    assert await _roles(engine, ASHA) == before
    assert await _roles(engine, ADMIN) == {"STUDENT", "ADMINISTRATOR"}


async def test_a_role_that_was_taken_away_stops_working_at_once(
    engine: AsyncEngine, app_engine: AsyncEngine
) -> None:
    app = application(engine=app_engine)

    @app.get("/organizers-only")
    async def only(account: Annotated[Account, Depends(require_role(Role.ORGANIZER))]) -> str:
        return account.display_name

    async with client(app, headers=ASHA_HEADERS) as session:
        await _register(session, ASHA_HEADERS)
        refused = await session.get("/organizers-only")
        await change(engine, GIVE, u=ASHA, r="ORGANIZER")
        allowed = await session.get("/organizers-only")
        await change(engine, "DELETE FROM user_roles WHERE role = 'ORGANIZER'")
        again = await session.get("/organizers-only")
    assert [r.status_code for r in (refused, allowed, again)] == [403, 200, 403]


async def test_unknown_people_and_roles_are_refused(
    engine: AsyncEngine, api: httpx.AsyncClient
) -> None:
    await _admin(engine, api)
    nobody = await api.put(_path(uuid.uuid4(), "JUDGE"), headers=ADMIN_HEADERS)
    no_role = await api.put(_path(ADMIN, "OWNER"), headers=ADMIN_HEADERS)
    assert (nobody.status_code, no_role.status_code) == (404, 422)


async def test_there_is_always_an_administrator(
    engine: AsyncEngine, api: httpx.AsyncClient
) -> None:
    await _admin(engine, api)
    last = await api.delete(_path(ADMIN, "ADMINISTRATOR"), headers=ADMIN_HEADERS)
    assert (last.status_code, last.json()["error"]["code"]) == (409, "CONFLICT")

    await _register(api, ASHA_HEADERS)
    await api.put(_path(ASHA, "ADMINISTRATOR"), headers=ADMIN_HEADERS)
    both = await asyncio.gather(  # each removes the other at the same moment
        api.delete(_path(ASHA, "ADMINISTRATOR"), headers=ADMIN_HEADERS),
        api.delete(_path(ADMIN, "ADMINISTRATOR"), headers=ASHA_HEADERS),
    )
    assert sorted(response.status_code for response in both) == [200, 403]
    left = await rows(engine, "SELECT 1 AS n FROM user_roles WHERE role = 'ADMINISTRATOR'")
    assert len(left) == 1


async def test_an_administrator_finds_people(engine: AsyncEngine, api: httpx.AsyncClient) -> None:
    await _admin(engine, api)
    await _register(api, ASHA_HEADERS)

    async def search(**body: Any) -> list[str]:
        response = await api.post("/admin/users/search", headers=ADMIN_HEADERS, json=body)
        assert response.status_code == 200, response.text
        assert response.json()["has_more"] is False
        return [person["display_name"] for person in response.json()["people"]]

    assert await search() == ["Meera Iyer", "Asha Rao"]
    assert await search(text="ASHA@") == ["Asha Rao"]
    assert await search(text="meera") == ["Meera Iyer"]
    assert await search(text="%") == []  # not a wildcard
    assert await search(role="ADMINISTRATOR") == ["Meera Iyer"]
    assert await search(page=2) == []


# ---------------------------------------------------------------- the first administrator
async def test_the_first_administrator_is_made_on_the_server_and_only_once(
    engine: AsyncEngine, app_engine: AsyncEngine, api: httpx.AsyncClient
) -> None:
    find, make = bootstrap_admin.find_person, bootstrap_admin.make_first_administrator
    assert await find(app_engine, "asha@student.example") is None
    await _register(api, ASHA_HEADERS)
    await _register(api, ADMIN_HEADERS)
    person = await find(app_engine, " ASHA@student.example")
    assert person is not None
    assert (person.id, person.display_name) == (ASHA, "Asha Rao")
    assert await make(app_engine, uuid.uuid4()) == "nobody has this ID"
    assert await make(app_engine, ASHA) is None
    assert await _roles(engine, ASHA) == {"STUDENT", "ADMINISTRATOR"}
    (event,) = await events(engine, "role.granted")
    assert (event["actor_id"], event["actor_role"]) == (None, "system")
    assert await make(app_engine, ADMIN) == "there is already an administrator, who can grant roles"
    assert await _roles(engine, ADMIN) == {"STUDENT"}


async def test_a_short_name_in_another_script_is_a_name(api: httpx.AsyncClient) -> None:
    assert (await _register(api, ASHA_HEADERS, display_name="की"))["display_name"] == "की"


async def test_there_are_pages_of_people(
    engine: AsyncEngine, api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.auth.accounts.PAGE_SIZE", 1)
    await _admin(engine, api)
    await _register(api, ASHA_HEADERS)
    pages = [
        (await api.post("/admin/users/search", headers=ADMIN_HEADERS, json={"page": n})).json()
        for n in (1, 2)
    ]
    assert [(page["people"][0]["display_name"], page["has_more"]) for page in pages] == [
        ("Meera Iyer", True),
        ("Asha Rao", False),
    ]
