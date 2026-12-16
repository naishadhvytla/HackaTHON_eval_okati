"""One form for every error (SRS 6.3):

    {"error": {"code": "CONFLICT", "message": "...", "fields": [], "request_id": "..."}}

The message is written for the user. What went wrong inside is never sent: a database or parser
error can quote student work. The log has the type of the error under the same request number.

Besides the status codes the SRS lists, 413, 429 and 503 say "too large", "too many requests" and
"not available at the moment".
"""

from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Final

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException
from starlette.middleware.body_limit import MAX_BODY_SIZE_SCOPE_KEY

from app.domain.states import IllegalTransitionError
from app.intake.storage import StorageError
from app.intake.validate import RejectedFileError, Rejection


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


async def _invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
    """Name each field and its problem. The value that was sent is left out."""
    fields = [
        FieldProblem(
            # The first part says "body" or "query". A text that is no JSON has no field.
            field="" if error["type"] == "json_invalid" else ".".join(map(str, error["loc"][1:])),
            message=error["msg"],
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
    app.exception_handler(RejectedFileError)(_rejected_file)
    app.exception_handler(StorageError)(_no_storage)
