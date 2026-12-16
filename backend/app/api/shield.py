"""Around every request: its number, the security headers, the log and the last error handler.

The log names the route, such as ``GET /submissions/{id}``, and never the address that was called,
which can hold IDs and signed links. An unexpected error is logged by its type only: its text can
quote student work (SEC-05).
"""

import logging
import time
import uuid
from typing import Final

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import ClientDisconnect
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.errors import ErrorCode, error_response
from app.db.engine import describe_error, is_outage

HEADERS: Final = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}
HTTPS_ONLY: Final = "max-age=63072000; includeSubDomains"
_TOO_LARGE: Final = 413

logger = logging.getLogger("dual_lens.api")


class InterruptedAnswerError(Exception):
    """An error after the answer had begun. It has no text, because the server logs it."""


def _is_plain_too_large(message: Message) -> bool:
    """Starlette's size limit answers with a plain text if the request says how large it is."""
    plain = Headers(raw=message["headers"]).get("content-type", "").startswith("text/plain")
    return message["status"] == _TOO_LARGE and plain


class Shield:
    def __init__(self, app: ASGIApp, *, https_only: bool) -> None:
        self.app = app
        self.headers = HEADERS | ({"Strict-Transport-Security": HTTPS_ONLY} if https_only else {})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        number = str(uuid.uuid4())  # never the caller's: it could forge a line in the log
        scope.setdefault("state", {})["request_id"] = number
        started = time.perf_counter()
        status = 0
        is_replaced = False

        async def send_with_headers(message: Message) -> None:
            nonlocal status, is_replaced
            if is_replaced:
                return
            if message["type"] == "http.response.start":
                if _is_plain_too_large(message):
                    answer = error_response(number, ErrorCode.TOO_LARGE)
                    await answer(scope, receive, send_with_headers)
                    is_replaced = True  # the rest of the plain answer is dropped
                    return
                status = message["status"]
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = number
                for name, value in self.headers.items():
                    headers[name] = value
            await send(message)

        def what() -> str:
            route = getattr(scope.get("route"), "path", "an unknown address")
            return f"{number}: {scope['method']} {route}"

        try:
            await self.app(scope, receive, send_with_headers)
        except ClientDisconnect:
            logger.info("%s: the caller left", what())
            return
        except Exception as exc:  # noqa: BLE001 - the last handler: every request gets an answer
            logger.error("%s failed: %s", what(), describe_error(exc))
            if status:
                raise InterruptedAnswerError from None
            code = ErrorCode.UNAVAILABLE if is_outage(exc) else ErrorCode.INTERNAL
            await error_response(number, code)(scope, receive, send_with_headers)
        milliseconds = round((time.perf_counter() - started) * 1000)
        logger.info("%s answered %s in %s ms", what(), status, milliseconds)
