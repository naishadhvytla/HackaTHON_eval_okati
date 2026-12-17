"""Evaluator adapters (NFR-07): one interface, an OpenAI-compatible client and a fixture.

The SDK is used only as an HTTP client for chat completions:
- no tools and no functions (invariant 11);
- SDK retries are off, so our retry loop is the only retry (DEC-18);
- the raw message text is returned unchanged for the gates.

Every failure becomes an ``EvaluatorCallError`` with no chained cause. A chained SDK error
would keep the request reachable, including its Authorization header, and a response body
that may echo the prompt (SEC-05). Error details carry only the error type and HTTP status.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Final, Literal, Protocol

import openai
from openai import AsyncOpenAI
from openai.types.chat import ChatCompletion

from app.evaluation.prompts import (
    EVALUATOR_SCHEMA,
    Message,
    OutputMode,
    OutputSchema,
    request_body,
)
from app.verification.outcomes import FailureKind

type ConfiguredMode = Literal["auto", "json_schema", "json_object"]
type Scripted = str | FailureKind

_SERVER_ERROR: Final = 500
_REQUEST_TIMEOUT: Final = 408
_CONFLICT: Final = 409
_TOO_MANY_REQUESTS: Final = 429
# A 400 or 422 counts as "this gateway or model does not support json_schema" only if it says so.
_FORMAT_HINTS: Final = ("response_format", "json_schema", "json schema", "structured output")


@dataclass(frozen=True, slots=True)
class CallResult:
    raw_text: str
    reported_model: str | None
    prompt_tokens: int | None
    completion_tokens: int | None
    mode: OutputMode
    fell_back: bool = False
    fallback_detail: str = ""
    finish_reason: str | None = None


class EvaluatorCallError(Exception):
    """An evaluator call failed. ``kind`` decides whether the retry loop tries again."""

    def __init__(self, kind: FailureKind, detail: str = "") -> None:
        super().__init__(f"{kind.value}: {detail}" if detail else kind.value)
        self.kind = kind
        self.detail = detail


class EvaluatorAdapter(Protocol):
    @property
    def model(self) -> str: ...

    async def call(self, messages: list[Message]) -> CallResult: ...


def classify(exc: openai.OpenAIError) -> FailureKind:
    """Map an SDK error to a failure kind. Only CLIENT_ERROR is permanent."""
    if isinstance(exc, openai.APITimeoutError):
        return FailureKind.TIMEOUT
    if isinstance(exc, openai.APIConnectionError):
        return FailureKind.TRANSPORT
    if isinstance(exc, openai.APIStatusError):
        return _classify_status(exc.status_code)
    return FailureKind.PROVIDER_ERROR


def _classify_status(code: int) -> FailureKind:
    if code == _TOO_MANY_REQUESTS:
        return FailureKind.RATE_LIMITED
    if code == _REQUEST_TIMEOUT:
        return FailureKind.TIMEOUT
    if code >= _SERVER_ERROR or code == _CONFLICT:
        return FailureKind.PROVIDER_ERROR
    return FailureKind.CLIENT_ERROR


def _detail(exc: openai.OpenAIError) -> str:
    status = getattr(exc, "status_code", None)
    return f"{type(exc).__name__} {status}" if status is not None else type(exc).__name__


def _rejects_response_format(exc: openai.APIStatusError) -> bool:
    text = f"{exc.message} {exc.body!r}".casefold()
    return any(hint in text for hint in _FORMAT_HINTS)


class OpenAICompatibleEvaluator:
    """One evaluator behind the OpenAI-compatible gateway, with its own client."""

    def __init__(
        self,
        *,
        model: str,
        client: AsyncOpenAI,
        mode: ConfiguredMode,
        timeout_seconds: float,
        schema: OutputSchema = EVALUATOR_SCHEMA,
    ) -> None:
        self._model = model
        self._schema = schema
        self._client = client
        self._modes: tuple[OutputMode, ...] = (
            ("json_schema", "json_object") if mode == "auto" else (mode,)
        )
        self._timeout = timeout_seconds

    @property
    def model(self) -> str:
        return self._model

    async def call(self, messages: list[Message]) -> CallResult:
        try:
            return await self._call_with_fallback(messages)
        except EvaluatorCallError:
            raise
        except openai.OpenAIError as exc:
            error = EvaluatorCallError(classify(exc), _detail(exc))
        except Exception as exc:  # noqa: BLE001 - fail closed: any other failure is recorded
            error = EvaluatorCallError(
                FailureKind.PROVIDER_ERROR, f"unexpected {type(exc).__name__}"
            )
        raise error  # raised outside the handler, so no SDK exception is chained

    async def _call_with_fallback(self, messages: list[Message]) -> CallResult:
        first = self._modes[0]
        try:
            return await self._create(messages, first, fallback_detail="")
        except (openai.BadRequestError, openai.UnprocessableEntityError) as exc:
            if len(self._modes) == 1 or not _rejects_response_format(exc):
                raise
            detail = f"json_schema rejected: {_detail(exc)}"
        # This gateway or model does not take json_schema: use json_object from now on.
        self._modes = self._modes[1:]
        return await self._create(messages, self._modes[0], fallback_detail=detail)

    async def _create(
        self, messages: list[Message], mode: OutputMode, *, fallback_detail: str
    ) -> CallResult:
        completion = await self._client.chat.completions.create(
            **request_body(self._model, messages, mode, self._schema), timeout=self._timeout
        )
        return _result(completion, mode, fallback_detail)


def _result(completion: ChatCompletion, mode: OutputMode, fallback_detail: str) -> CallResult:
    if not completion.choices:
        raise EvaluatorCallError(FailureKind.PROVIDER_ERROR, "response had no choices")
    choice = completion.choices[0]
    usage = completion.usage
    return CallResult(
        raw_text=choice.message.content or "",
        reported_model=completion.model,
        prompt_tokens=usage.prompt_tokens if usage else None,
        completion_tokens=usage.completion_tokens if usage else None,
        mode=mode,
        fell_back=bool(fallback_detail),
        fallback_detail=fallback_detail,
        finish_reason=choice.finish_reason,
    )


@dataclass
class FixtureEvaluator:
    """Plays back scripted responses, one per attempt: raw text, or a failure to raise.

    It records the messages it receives, so tests can check what each evaluator saw. Use
    one fixture per job: the script position is the call count.
    """

    fixture_model: str
    script: Sequence[Scripted]
    calls: list[list[Message]] = field(default_factory=list)

    @property
    def model(self) -> str:
        return self.fixture_model

    async def call(self, messages: list[Message]) -> CallResult:
        index = len(self.calls)
        if index >= len(self.script):
            msg = f"fixture script exhausted after {len(self.script)} calls"
            raise RuntimeError(msg)
        self.calls.append(messages)
        item = self.script[index]
        if isinstance(item, FailureKind):
            raise EvaluatorCallError(item, "fixture")
        return CallResult(
            raw_text=item,
            reported_model=self.fixture_model,
            prompt_tokens=0,
            completion_tokens=0,
            mode="json_schema",
            finish_reason="stop",
        )
