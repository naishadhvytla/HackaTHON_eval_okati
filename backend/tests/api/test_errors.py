"""Every error has the same form and gives nothing away (SRS 6.3, SEC-05, SEC-06)."""

import logging
import uuid
from collections.abc import AsyncIterator
from typing import Annotated

import pytest
from fastapi import APIRouter, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.exc import DBAPIError
from starlette.types import Message

from app.api.errors import ApiError, ErrorCode
from app.api.shield import InterruptedAnswerError
from app.auth.accounts import Account
from app.auth.signed_in import signed_in
from app.domain.roles import Role
from app.domain.states import IllegalTransitionError
from app.intake.storage import StorageError
from app.intake.validate import RejectedFileError, Rejection
from tests.support.api import application, client
from tests.support.auth import bearer

SOMEONE = Account(uuid.uuid4(), "asha@x.test", "Asha", None, (Role.STUDENT, Role.ORGANIZER))
SECRET = "student text and a password"  # noqa: S105 - looked for in answers and logs


class Inner(BaseModel):
    score: int = Field(ge=0, le=100)


class Body(BaseModel):
    title: str = Field(min_length=3)
    inner: Inner


class TakenError(Exception):
    sqlstate = "23505"


class BusyError(Exception):
    sqlstate = "55P03"  # it waited too long for a lock


class BrokenError(Exception):
    sqlstate = "42703"


class AwayError(Exception):
    sqlstate = None


RAISED: dict[str, Exception] = {
    "own": ApiError(ErrorCode.FORBIDDEN, "You are not in this team."),
    "missing": LookupError(SECRET),
    "transition": IllegalTransitionError(SECRET),
    "file": RejectedFileError(Rejection.MACROS),
    "large-file": RejectedFileError(Rejection.TOO_LARGE),
    "http": HTTPException(404, SECRET),
    "teapot": HTTPException(418, SECRET),
    "storage": StorageError(SECRET),
    "database-away": DBAPIError(SECRET, {}, AwayError(SECRET)),
    "database-broken": DBAPIError(SECRET, {}, BrokenError(SECRET)),
    "database-busy": DBAPIError(SECRET, {}, BusyError(SECRET)),
    "database-taken": DBAPIError(SECRET, {}, TakenError(SECRET)),
    "defect": ZeroDivisionError(SECRET),
}


@pytest.fixture
def app() -> FastAPI:
    app = application()

    @app.get("/raise/{name}")
    async def fail(name: str) -> None:
        raise RAISED[name]

    @app.post("/body")
    async def read(body: Body) -> Body:
        return body

    @app.post("/upload", max_body_size=2_000_000)
    async def upload(file: Annotated[UploadFile, File()]) -> int:
        return file.size or 0

    @app.post("/act")
    async def act() -> None:
        DONE.append("acted")

    return app


DONE: list[str] = []


async def test_nothing_is_done_for_a_request_that_is_too_large(app: FastAPI) -> None:
    """Also if the endpoint does not read the body, such as "start the evaluation"."""
    DONE.clear()
    async with client(app) as session:
        refused = await session.post("/act", content=b"x" * 1_500_000)
        accepted = await session.post("/act", content=b"x" * 100)
    assert (refused.status_code, refused.json()["error"]["code"]) == (413, "TOO_LARGE")
    assert accepted.status_code == 200
    assert DONE == ["acted"]


@pytest.mark.parametrize("length", ["-1", "many", ""])
async def test_a_strange_length_is_no_defect(app: FastAPI, length: str) -> None:
    async with client(app) as session:
        response = await session.post("/act", headers={"Content-Length": length})
    assert response.status_code in (200, 400, 413)


async def test_a_large_request_to_an_unknown_address_has_the_same_form(app: FastAPI) -> None:
    async with client(app) as session:
        response = await session.post("/nothing", content=b"x" * 1_500_000)
    assert (response.status_code, response.json()["error"]["code"]) == (413, "TOO_LARGE")
    assert response.headers["content-type"] == "application/json"
    assert response.headers["x-request-id"] == response.json()["error"]["request_id"]


@pytest.mark.parametrize(
    ("name", "status", "code"),
    [
        ("own", 403, "FORBIDDEN"),
        ("missing", 500, "INTERNAL"),  # a defect: an endpoint must say what was not found
        ("transition", 409, "CONFLICT"),
        ("file", 422, "VALIDATION_FAILED"),
        ("large-file", 413, "TOO_LARGE"),
        ("http", 404, "NOT_FOUND"),
        ("teapot", 418, "BAD_REQUEST"),
        ("storage", 503, "UNAVAILABLE"),
        ("database-away", 503, "UNAVAILABLE"),
        ("database-broken", 500, "INTERNAL"),
        ("database-taken", 409, "CONFLICT"),
        ("database-busy", 503, "UNAVAILABLE"),
        ("defect", 500, "INTERNAL"),
    ],
)
async def test_every_error_has_the_same_form_and_hides_its_cause(
    app: FastAPI, caplog: pytest.LogCaptureFixture, name: str, status: int, code: str
) -> None:
    with caplog.at_level(logging.INFO):
        async with client(app) as session:
            response = await session.get(f"/raise/{name}")
    assert response.status_code == status
    error = response.json()["error"]
    assert set(error) == {"code", "message", "fields", "request_id"}
    assert error["code"] == code
    assert error["message"]
    assert error["request_id"] == response.headers["x-request-id"]
    assert SECRET not in response.text
    assert SECRET not in caplog.text


async def test_a_defect_is_logged_with_the_number_the_user_sees(
    app: FastAPI, caplog: pytest.LogCaptureFixture
) -> None:
    async with client(app) as session:
        response = await session.get("/raise/defect")
    number = response.json()["error"]["request_id"]
    assert f"{number}: GET /raise/{{name}} failed: ZeroDivisionError" in caplog.text


async def test_a_message_meant_for_the_user_is_shown(app: FastAPI) -> None:
    async with client(app) as session:
        own = await session.get("/raise/own")
        file = await session.get("/raise/file")
    assert own.json()["error"]["message"] == "You are not in this team."
    assert file.json()["error"]["message"] == "Files with macros are not accepted."


async def test_each_wrong_field_is_named_without_repeating_its_value(app: FastAPI) -> None:
    async with client(app) as session:
        response = await session.post("/body", json={"title": "x", "inner": {"score": SECRET}})
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_FAILED"
    assert [field["field"] for field in error["fields"]] == ["title", "inner.score"]
    assert all(field["message"] for field in error["fields"])
    assert SECRET not in response.text


async def test_a_body_that_is_not_json_is_refused_in_the_same_form(app: FastAPI) -> None:
    async with client(app) as session:
        response = await session.post("/body", content=b"{" + SECRET.encode())
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_FAILED"
    assert SECRET not in response.text


async def test_an_unknown_address_and_a_wrong_method_have_the_same_form(app: FastAPI) -> None:
    async with client(app) as session:
        unknown = await session.get("/nothing")
        wrong = await session.delete("/body")
    assert (unknown.status_code, unknown.json()["error"]["code"]) == (404, "NOT_FOUND")
    assert (wrong.status_code, wrong.json()["error"]["code"]) == (405, "BAD_REQUEST")
    assert wrong.headers["allow"] == "POST"


async def test_an_answer_that_breaks_off_leaves_no_text_in_the_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The server logs whatever reaches it, so nothing with a text may reach it."""
    app = application()

    @app.get("/stream")
    async def stream() -> StreamingResponse:
        async def pieces() -> AsyncIterator[bytes]:
            yield b"a"
            raise ZeroDivisionError(SECRET)

        return StreamingResponse(pieces())

    async with client(app) as session:
        with pytest.raises(InterruptedAnswerError) as caught:
            await session.get("/stream")
    assert caught.value.__suppress_context__
    assert "GET /stream failed: ZeroDivisionError" in caplog.text
    assert SECRET not in caplog.text


@pytest.mark.parametrize("declared", [True, False])
async def test_a_request_that_is_too_large_is_refused(app: FastAPI, declared: bool) -> None:
    """Also if it does not say how large it is."""

    async def pieces() -> object:
        for _ in range(3):
            yield b"x" * 500_000

    body = b"x" * 1_500_000 if declared else pieces()
    async with client(app) as session:
        response = await session.post("/body", content=body)  # type: ignore[arg-type]
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "TOO_LARGE"
    assert response.headers["x-content-type-options"] == "nosniff"


async def test_a_route_can_allow_larger_uploads(app: FastAPI) -> None:
    async with client(app) as session:
        accepted = await session.post("/upload", files={"file": b"x" * 1_500_000})
        refused = await session.post("/upload", files={"file": b"x" * 2_500_000})
    assert (accepted.status_code, accepted.json()) == (200, 1_500_000)
    assert (refused.status_code, refused.json()["error"]["code"]) == (413, "TOO_LARGE")


async def test_a_caller_who_leaves_is_not_a_defect(
    app: FastAPI, caplog: pytest.LogCaptureFixture
) -> None:
    @app.post("/left")
    async def left(request: Request) -> None:
        await request.body()

    sent: list[Message] = []

    async def receive() -> Message:
        return {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        sent.append(message)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/left",
        "raw_path": b"/left",
        "query_string": b"",
        "headers": [(b"content-length", b"10")],
        "client": ("203.0.113.7", 1),
        "server": ("api.example", 443),
        "scheme": "https",
        "http_version": "1.1",
        "root_path": "",
    }
    with caplog.at_level(logging.INFO, logger="dual_lens"):
        await app(scope, receive, send)
    assert sent == []  # nobody is there to read an answer
    assert "POST /left: the caller left" in caplog.text
    assert not [record for record in caplog.records if record.levelno >= logging.WARNING]


def test_every_operation_has_its_own_name(app: FastAPI) -> None:
    """The frontend's types are named after them."""
    for tag in ("teams", "rubrics"):
        router = APIRouter(tags=[tag])

        @router.get(f"/{tag}")
        async def list_items() -> None:
            return None

        app.include_router(router)
    names = [
        operation["operationId"]
        for path in app.openapi()["paths"].values()
        for operation in path.values()
    ]
    assert len(names) == len(set(names))
    assert {"teams_list_items", "rubrics_list_items", "health_ready"} <= set(names)


def test_the_types_say_what_is_always_there(app: FastAPI) -> None:
    schemas = app.openapi()["components"]["schemas"]
    assert schemas["Health"]["required"] == ["status"]
    assert set(schemas["ErrorInfo"]["required"]) == {"code", "message", "fields", "request_id"}


async def test_the_request_number_is_our_own(app: FastAPI) -> None:
    """A number chosen by the caller could forge a line in the log."""
    async with client(app) as session:
        response = await session.get("/nothing", headers={"X-Request-ID": "forged"})
    number = response.headers["x-request-id"]
    assert str(uuid.UUID(number)) == number


async def test_the_start_of_the_server_passes_through() -> None:
    """Only requests get a number and headers. A server also sends its own messages."""
    inbox = [{"type": "lifespan.startup"}, {"type": "lifespan.shutdown"}]
    sent: list[Message] = []

    async def receive() -> Message:
        return inbox.pop(0)

    async def send(message: Message) -> None:
        sent.append(message)

    await application()({"type": "lifespan", "asgi": {"version": "3.0"}}, receive, send)
    assert [message["type"] for message in sent] == [
        "lifespan.startup.complete",
        "lifespan.shutdown.complete",
    ]


def test_the_types_say_what_needs_signing_in_and_what_registering_answers(app: FastAPI) -> None:
    schema = app.openapi()
    assert "HTTPBearer" in schema["components"]["securitySchemes"]
    assert schema["paths"]["/account"]["get"]["security"] == [{"HTTPBearer": []}]
    assert {"200", "201"} <= set(schema["paths"]["/account"]["post"]["responses"])
    assert "security" not in schema["paths"]["/health"]["get"]


_CORRECT = f"/submissions/{uuid.uuid4()}/corrections"


@pytest.mark.parametrize(
    ("path", "body", "message"),
    [
        ("/hackathons", {"title": "\u200b"}, "Please enter some text."),
        ("/teams/join", {"code": ""}, "Please enter some text."),
        ("/teams/join", {}, "This is needed."),
        ("/teams/join", {"code": "A" * 99}, "At most 40 characters are possible."),
        ("/teams/join", {"code": "A", "cod": "B"}, "This is not a known field."),
        (f"/submissions/{uuid.uuid4()}/submit", {"consent": False}, "Please agree to this first."),
        (_CORRECT, {"new_score": "100.1"}, "It can be at most 100."),
        (_CORRECT, {"new_score": "-1"}, "It must be at least 0."),
        (_CORRECT, {"new_score": "80.55"}, "Digits after the point, at most: 1."),
        (_CORRECT, {"new_score": "many"}, "Enter a number."),
    ],
)
async def test_people_understand_what_is_wrong_with_a_field(
    path: str, body: dict[str, object], message: str
) -> None:
    app = application()
    app.dependency_overrides[signed_in] = lambda: SOMEONE
    async with client(app) as session:
        response = await session.post(path, json=body, headers=bearer(SOMEONE.id, SOMEONE.email))
    assert response.status_code == 422
    assert message in [problem["message"] for problem in response.json()["error"]["fields"]]


def test_the_types_for_the_page_have_readable_names() -> None:
    schema = application().openapi()
    names = schema["components"]["schemas"].keys()
    assert [name for name in names if not name.replace("-", "").isalnum()] == []
    joined = schema["paths"]["/teams/join"]["post"]["responses"]["200"]
    assert joined["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/TeamView"
    }
