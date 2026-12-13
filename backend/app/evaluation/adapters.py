"""Evaluator adapters (NFR-07): one interface, an OpenAI-compatible client and a fixture.

The SDK is used only as an HTTP client for chat completions:
- no tools and no functions (invariant 11);
- SDK retries are off, so the retry loop is the only retry (DEC-18);
- the raw message text is returned unchanged for the gates.

Error details carry only the error type and HTTP status, never a response body, which could
echo the prompt.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol

import openai
from openai import AsyncOpenAI
from openai.types.chat import ChatCompletion

from app.evaluation.prompts import Message, OutputMode, request_body
from app.verification.outcomes import FailureKind

type ConfiguredMode = Literal["auto", "json_schema", "json_object"]
type Scripted = str | FailureKind

_SERVER_ERROR = 500
_REQUEST_TIMEOUT = 408
_CONFLICT = 409
_TOO_MANY_REQUESTS = 429


@dataclass(frozen=True, slots=True)
class CallResult:
    raw_text: str
    reported_model: str | None
    prompt_tokens: int | None
    completion_tokens: int | None
    mode: OutputMode
    fell_back: bool = False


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


class OpenAICompatibleEvaluator:
    """One evaluator behind the OpenAI-compatible gateway, with its own client."""

    def __init__(
        self, *, model: str, client: AsyncOpenAI, mode: ConfiguredMode, timeout_seconds: float
    ) -> None:
        self._model = model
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
            for mode in self._modes[:-1]:
                try:
                    return await self._create(messages, mode, fell_back=False)
                except openai.BadRequestError:
                    continue  # the gateway rejected json_schema: fall back to json_object once
            return await self._create(messages, self._modes[-1], fell_back=len(self._modes) > 1)
        except openai.OpenAIError as exc:
            raise EvaluatorCallError(classify(exc), _detail(exc)) from exc

    async def _create(
        self, messages: list[Message], mode: OutputMode, *, fell_back: bool
    ) -> CallResult:
        completion = await self._client.chat.completions.create(
            **request_body(self._model, messages, mode), timeout=self._timeout
        )
        return _result(completion, mode, fell_back=fell_back)


def _result(completion: ChatCompletion, mode: OutputMode, *, fell_back: bool) -> CallResult:
    content = completion.choices[0].message.content if completion.choices else None
    usage = completion.usage
    return CallResult(
        raw_text=content or "",
        reported_model=completion.model,
        prompt_tokens=usage.prompt_tokens if usage else None,
        completion_tokens=usage.completion_tokens if usage else None,
        mode=mode,
        fell_back=fell_back,
    )


@dataclass
class FixtureEvaluator:
    """Plays back scripted responses, one per attempt: raw text, or a failure to raise.

    It records the messages it receives, so tests can check what each evaluator saw.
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
        )
