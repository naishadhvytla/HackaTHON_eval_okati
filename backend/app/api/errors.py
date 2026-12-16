"""One form for every error (SRS 6.3):

    {"error": {"code": "CONFLICT", "message": "...", "fields": [], "request_id": "..."}}

The message is written for the user. What went wrong inside is never sent: a database or parser
error can quote student work. The log has the type of the error under the same request number.

Besides the status codes the SRS lists, 413, 429 and 503 say "too large", "too many requests" and
"not available at the moment".
"""

import logging
from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Any, Final

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.exc import DBAPIError
from starlette.exceptions import HTTPException
from starlette.middleware.body_limit import MAX_BODY_SIZE_SCOPE_KEY

from app.domain.refusals import NoAccessError, RefusedError, WrongInputError
from app.domain.states import IllegalTransitionError
from app.intake.storage import StorageError
from app.intake.validate import RejectedFileError, Rejection

logger = logging.getLogger("dual_lens.api")


class ErrorCode(StrEnum):
    BAD_REQUEST = "BAD_REQUEST"
    NOT_SIGNED_IN = "NOT_SIGNED_IN"
    FORBIDDEN = "FORBIDDEN"
    NOT_REGISTERED = "NOT_REGISTERED"  # signed in, but without an account here
    NOT_FOUND = "NOT_FOUND"
    CONFLICT = "CONFLICT"
    TOO_LARGE = "TOO_LARGE"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    TOO_MANY_REQUESTS = "TOO_MANY_REQUESTS"
    INTERNAL = "INTERNAL"
    UNAVAILABLE = "UNAVAILABLE"


_STATUS: Final = {
    ErrorCode.BAD_REQUEST: 400,
    ErrorCode.NOT_SIGNED_IN: 401,
    ErrorCode.NOT_REGISTERED: 403,
    ErrorCode.FORBIDDEN: 403,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.CONFLICT: 409,
    ErrorCode.TOO_LARGE: 413,
    ErrorCode.VALIDATION_FAILED: 422,
    ErrorCode.TOO_MANY_REQUESTS: 429,
    ErrorCode.INTERNAL: 500,
    ErrorCode.UNAVAILABLE: 503,
}
_MAX_DIGITS: Final = 15
# The last one of a status wins: a plain 403 is FORBIDDEN.
_CODES: Final = {status: code for code, status in _STATUS.items()}
_MESSAGES: Final = {
    ErrorCode.BAD_REQUEST: "This request is not possible.",
    ErrorCode.NOT_SIGNED_IN: "Please sign in.",
    ErrorCode.FORBIDDEN: "You do not have access to this.",
    ErrorCode.NOT_REGISTERED: "Please complete your registration first.",
    ErrorCode.NOT_FOUND: "This does not exist, or you do not have access to it.",
    ErrorCode.CONFLICT: "This is not possible any more, or not yet.",
    ErrorCode.TOO_LARGE: "The request is too large.",
    ErrorCode.VALIDATION_FAILED: "Some of the information is missing or not valid.",
    ErrorCode.TOO_MANY_REQUESTS: "Too many requests. Please wait a moment.",
    ErrorCode.INTERNAL: "Something went wrong on our side.",
    ErrorCode.UNAVAILABLE: "This is not available at the moment. Please try again soon.",
}


# Postgres error codes of our own triggers, of the personal rules, of unique keys and of deadlocks.
_SQL_CODES: Final = {
    "23001": ErrorCode.CONFLICT,
    "42501": ErrorCode.CONFLICT,
    "23505": ErrorCode.CONFLICT,
    "40P01": ErrorCode.UNAVAILABLE,
    "55P03": ErrorCode.UNAVAILABLE,  # waited too long for a lock
    "57014": ErrorCode.UNAVAILABLE,  # took too long
}


_LIMITS: Final = {
    "less_than_equal": ("le", "It can be at most"),
    "greater_than_equal": ("ge", "It must be at least"),
    "greater_than": ("gt", "It must be more than"),
    "decimal_max_places": ("decimal_places", "Digits after the point, at most:"),
}
_FIELD_MESSAGES: Final = {
    "missing": "This is needed.",
    "extra_forbidden": "This is not a known field.",
    "string_too_short": "Please enter some text.",
    "literal_error": "Please agree to this first.",  # the only fixed value we ask for is consent
    "timezone_aware": "The time needs a timezone.",
    "bool_parsing": "Choose yes or no.",
    "too_short": "Choose at least one.",
    "decimal_parsing": "Enter a number.",
    "int_parsing": "Enter a whole number.",
}


class FieldProblem(BaseModel):
    field: str
    message: str


class ErrorInfo(BaseModel):
    code: ErrorCode
    message: str
    fields: list[FieldProblem]
    request_id: str


class ErrorResponse(BaseModel):
    error: ErrorInfo


class ApiError(Exception):
    """Raised by endpoints. The message is shown to the user."""

    def __init__(
        self,
        code: ErrorCode,
        message: str | None = None,
        *,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(code.value)
        self.code = code
        self.message = message
        self.headers = headers


def error_response(  # noqa: PLR0913 - the parts of one answer
    request_id: str,
    code: ErrorCode,
    message: str | None = None,
    *,
    status: int | None = None,
    fields: Sequence[FieldProblem] = (),
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    info = ErrorInfo(
        code=code,
        message=message or _MESSAGES[code],
        fields=list(fields),
        request_id=request_id,
    )
    return JSONResponse(
        ErrorResponse(error=info).model_dump(mode="json"),
        status_code=status or _STATUS[code],
        headers=headers,
    )


def refuse_too_large(request: Request) -> None:
    """Before the endpoint does anything. Otherwise one that reads no body would act first."""
    declared = request.headers.get("content-length", "")
    limit: int = request.scope[MAX_BODY_SIZE_SCOPE_KEY]
    if declared.isdecimal() and (len(declared) > _MAX_DIGITS or int(declared) > limit):
        raise ApiError(ErrorCode.TOO_LARGE)


def _number(request: Request) -> str:
    number: str = request.state.request_id
    return number


async def _own(request: Request, exc: ApiError) -> JSONResponse:
    return error_response(_number(request), exc.code, exc.message, headers=exc.headers)


def _field_message(error: Mapping[str, Any]) -> str:
    """In words for the person who typed it, instead of those for a programmer."""
    kind: str = error["type"]
    if kind == "value_error":
        return str(error["ctx"]["error"])  # written by us
    if kind == "string_too_long":
        return f"At most {error['ctx']['max_length']} characters are possible."
    limit = _LIMITS.get(kind)
    if limit is not None:
        key, words = limit
        return f"{words} {error['ctx'][key]}."
    message: str = _FIELD_MESSAGES.get(kind, error["msg"])
    return message


async def _invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
    """Name each field and its problem. The value that was sent is left out."""
    fields = [
        FieldProblem(
            # The first part says "body" or "query". A text that is no JSON has no field.
            field="" if error["type"] == "json_invalid" else ".".join(map(str, error["loc"][1:])),
            message=_field_message(error),
        )
        for error in exc.errors()
    ]
    return error_response(_number(request), ErrorCode.VALIDATION_FAILED, fields=fields)


async def _http(request: Request, exc: HTTPException) -> JSONResponse:
    """Errors of the framework, such as an unknown address. Their own text is not shown."""
    code = _CODES.get(exc.status_code, ErrorCode.BAD_REQUEST)
    return error_response(_number(request), code, status=exc.status_code, headers=exc.headers)


async def _wrong_state(request: Request, _: IllegalTransitionError) -> JSONResponse:
    return error_response(_number(request), ErrorCode.CONFLICT)


async def _refused(request: Request, exc: RefusedError) -> JSONResponse:
    fields = [FieldProblem(field=name, message="Please fill this in.") for name in exc.fields]
    return error_response(_number(request), ErrorCode.CONFLICT, str(exc), fields=fields)


async def _wrong_input(request: Request, exc: WrongInputError) -> JSONResponse:
    problem = FieldProblem(field=exc.field, message=str(exc))
    return error_response(_number(request), ErrorCode.VALIDATION_FAILED, fields=[problem])


async def _no_access(request: Request, _: NoAccessError) -> JSONResponse:
    message = _MESSAGES[ErrorCode.NOT_FOUND]  # it does not say which of the two it is
    return error_response(_number(request), ErrorCode.FORBIDDEN, message)


async def _database(request: Request, exc: DBAPIError) -> JSONResponse:
    """The database refused what the code had allowed, because something changed in between."""
    state = getattr(exc.orig, "sqlstate", None) or ""
    code = _SQL_CODES.get(state)
    if code is None:
        raise exc
    # Rare. If it happens often, a check is missing in the code.
    logger.warning("%s: the database refused this with %s", _number(request), state)
    return error_response(_number(request), code)


async def _rejected_file(request: Request, exc: RejectedFileError) -> JSONResponse:
    too_large = exc.code is Rejection.TOO_LARGE
    code = ErrorCode.TOO_LARGE if too_large else ErrorCode.VALIDATION_FAILED
    return error_response(_number(request), code, str(exc))


async def _no_storage(request: Request, _: StorageError) -> JSONResponse:
    return error_response(_number(request), ErrorCode.UNAVAILABLE)


def handle_errors(app: FastAPI) -> None:
    """Any other exception is a defect or an outage. ``Shield`` answers it."""
    app.exception_handler(ApiError)(_own)
    app.exception_handler(RequestValidationError)(_invalid)
    app.exception_handler(HTTPException)(_http)
    app.exception_handler(IllegalTransitionError)(_wrong_state)
    app.exception_handler(RefusedError)(_refused)
    app.exception_handler(WrongInputError)(_wrong_input)
    app.exception_handler(NoAccessError)(_no_access)
    app.exception_handler(DBAPIError)(_database)
    app.exception_handler(RejectedFileError)(_rejected_file)
    app.exception_handler(StorageError)(_no_storage)
