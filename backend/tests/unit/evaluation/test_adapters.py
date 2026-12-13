"""Evaluator adapters: contract tests against the real OpenAI SDK via a mock transport.

No network and no key: httpx2.MockTransport answers every request (NFR-07, DEC-18, invariant 11).
"""

import json
from collections.abc import Callable
from typing import Any

import httpx2
import openai
import pytest
from openai import AsyncOpenAI

from app.evaluation.adapters import (
    ConfiguredMode,
    EvaluatorCallError,
    FixtureEvaluator,
    OpenAICompatibleEvaluator,
    classify,
)
from app.evaluation.prompts import build_messages, new_boundary
from app.verification.outcomes import FailureKind
from tests.support.builders import sample_package

MESSAGES = build_messages(sample_package(), new_boundary())
Handler = Callable[[httpx2.Request], httpx2.Response]


def completion(
    content: str | None, model: str = "reported-model-1", choices: bool = True
) -> dict[str, Any]:
    return {
        "id": "c1",
        "object": "chat.completion",
        "created": 0,
        "model": model,
        "choices": [
            {
                "index": 0,
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": content},
            }
        ]
        if choices
        else [],
        "usage": {"prompt_tokens": 11, "completion_tokens": 22, "total_tokens": 33},
    }


class Recorder:
    def __init__(self, handler: Handler) -> None:
        self.bodies: list[dict[str, Any]] = []
        self._handler = handler

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.bodies.append(json.loads(request.content))
        return self._handler(request)


def evaluator(
    handler: Handler, mode: ConfiguredMode = "auto"
) -> tuple[OpenAICompatibleEvaluator, Recorder]:
    recorder = Recorder(handler)
    client = AsyncOpenAI(
        api_key="test-key",
        base_url="http://gateway.test/v1",
        max_retries=0,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(recorder)),
    )
    adapter = OpenAICompatibleEvaluator(
        model="model-a",
        client=client,
        mode=mode,
        timeout_seconds=120,
    )
    return adapter, recorder


def ok(content: str | None = '{"score": 1.10}') -> Handler:
    return lambda _request: httpx2.Response(200, json=completion(content))


def status(code: int, body: str = '{"error": {"message": "nope"}}') -> Handler:
    return lambda _request: httpx2.Response(code, content=body.encode())


async def test_sends_one_schema_request_with_temperature_0_and_no_tools() -> None:
    adapter, recorder = evaluator(ok())
    await adapter.call(MESSAGES)
    assert len(recorder.bodies) == 1
    body = recorder.bodies[0]
    assert body["model"] == "model-a"
    assert adapter.model == "model-a"
    assert body["temperature"] == 0
    assert body["response_format"]["type"] == "json_schema"
    assert body["messages"] == MESSAGES
    assert not {"tools", "functions", "tool_choice", "function_call"} & set(body)


async def test_returns_the_raw_text_unchanged_with_reported_model_and_tokens() -> None:
    adapter, _ = evaluator(ok('{"score": 1.10}'))
    result = await adapter.call(MESSAGES)
    assert result.raw_text == '{"score": 1.10}'
    assert result.reported_model == "reported-model-1"
    assert (result.prompt_tokens, result.completion_tokens) == (11, 22)
    assert result.mode == "json_schema"
    assert result.fell_back is False


async def test_auto_mode_falls_back_to_json_object_once_after_a_400_on_schema() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        if body["response_format"]["type"] == "json_schema":
            return httpx2.Response(400, json={"error": {"message": "json_schema unsupported"}})
        return httpx2.Response(200, json=completion("{}"))

    adapter, recorder = evaluator(handler)
    result = await adapter.call(MESSAGES)
    assert [b["response_format"]["type"] for b in recorder.bodies] == ["json_schema", "json_object"]
    assert result.mode == "json_object"
    assert result.fell_back is True


@pytest.mark.parametrize("mode", ["json_schema", "json_object"])
async def test_fixed_mode_never_falls_back(mode: ConfiguredMode) -> None:
    adapter, recorder = evaluator(status(400), mode=mode)
    with pytest.raises(EvaluatorCallError) as raised:
        await adapter.call(MESSAGES)
    assert raised.value.kind is FailureKind.CLIENT_ERROR
    assert len(recorder.bodies) == 1


async def test_a_400_that_is_not_about_the_format_never_falls_back() -> None:
    # A context-length or bad-request error must not be hidden behind a weaker mode.
    adapter, recorder = evaluator(status(400, '{"error": {"message": "context length exceeded"}}'))
    with pytest.raises(EvaluatorCallError) as raised:
        await adapter.call(MESSAGES)
    assert raised.value.kind is FailureKind.CLIENT_ERROR
    assert len(recorder.bodies) == 1


async def test_format_rejected_then_json_object_rejected_is_a_client_error() -> None:
    adapter, recorder = evaluator(
        status(400, '{"error": {"message": "response_format not supported"}}')
    )
    with pytest.raises(EvaluatorCallError) as raised:
        await adapter.call(MESSAGES)
    assert raised.value.kind is FailureKind.CLIENT_ERROR
    assert len(recorder.bodies) == 2


async def test_a_422_about_json_schema_also_falls_back() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        if body["response_format"]["type"] == "json_schema":
            return httpx2.Response(422, json={"detail": "json_schema is not supported"})
        return httpx2.Response(200, json=completion("{}"))

    adapter, _ = evaluator(handler)
    result = await adapter.call(MESSAGES)
    assert result.mode == "json_object"
    assert "json_schema rejected" in result.fallback_detail


async def test_the_fallback_is_remembered_for_later_calls() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        if body["response_format"]["type"] == "json_schema":
            return httpx2.Response(400, json={"error": {"message": "json_schema unsupported"}})
        return httpx2.Response(200, json=completion("{}"))

    adapter, recorder = evaluator(handler)
    await adapter.call(MESSAGES)
    second = await adapter.call(MESSAGES)
    assert [b["response_format"]["type"] for b in recorder.bodies] == [
        "json_schema",
        "json_object",
        "json_object",
    ]
    assert second.mode == "json_object"
    assert second.fallback_detail == ""


@pytest.mark.parametrize(
    ("code", "kind"),
    [
        (429, FailureKind.RATE_LIMITED),
        (500, FailureKind.PROVIDER_ERROR),
        (503, FailureKind.PROVIDER_ERROR),
        (408, FailureKind.TIMEOUT),
        (409, FailureKind.PROVIDER_ERROR),
        (401, FailureKind.CLIENT_ERROR),
        (403, FailureKind.CLIENT_ERROR),
        (404, FailureKind.CLIENT_ERROR),
    ],
)
async def test_http_errors_map_to_failure_kinds_with_a_single_request(
    code: int, kind: FailureKind
) -> None:
    adapter, recorder = evaluator(status(code), mode="json_object")
    with pytest.raises(EvaluatorCallError) as raised:
        await adapter.call(MESSAGES)
    assert raised.value.kind is kind
    assert len(recorder.bodies) == 1  # SDK retries are off: our loop is the only retry (DEC-18)


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        (httpx2.ConnectError("refused"), FailureKind.TRANSPORT),
        (httpx2.ReadTimeout("slow"), FailureKind.TIMEOUT),
    ],
)
async def test_transport_failures_map_to_failure_kinds(error: Exception, kind: FailureKind) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise error

    adapter, _ = evaluator(handler)
    with pytest.raises(EvaluatorCallError) as raised:
        await adapter.call(MESSAGES)
    assert raised.value.kind is kind


async def test_error_detail_never_echoes_the_response_body() -> None:
    adapter, _ = evaluator(
        status(400, '{"error": {"message": "SECRET-ECHO of your prompt"}}'), mode="json_object"
    )
    with pytest.raises(EvaluatorCallError) as raised:
        await adapter.call(MESSAGES)
    assert "SECRET-ECHO" not in str(raised.value)
    assert "SECRET-ECHO" not in raised.value.detail


async def test_missing_content_becomes_empty_text_for_gate_1() -> None:
    adapter, _ = evaluator(ok(None))
    result = await adapter.call(MESSAGES)
    assert result.raw_text == ""
    assert result.finish_reason == "stop"


async def test_no_choices_at_all_is_a_provider_error() -> None:
    adapter, _ = evaluator(lambda _r: httpx2.Response(200, json=completion("x", choices=False)))
    with pytest.raises(EvaluatorCallError) as raised:
        await adapter.call(MESSAGES)
    assert raised.value.kind is FailureKind.PROVIDER_ERROR


async def test_a_malformed_response_is_a_provider_error_not_a_crash() -> None:
    def handler(_request: httpx2.Request) -> httpx2.Response:
        body = completion("x")
        body["choices"][0]["message"] = None
        return httpx2.Response(200, json=body)

    adapter, _ = evaluator(handler)
    with pytest.raises(EvaluatorCallError) as raised:
        await adapter.call(MESSAGES)
    assert raised.value.kind is FailureKind.PROVIDER_ERROR
    assert "unexpected" in raised.value.detail


async def test_errors_carry_no_chained_sdk_exception() -> None:
    # SEC-05: a chained SDK error keeps the request (with its Authorization header) reachable.
    adapter, _ = evaluator(status(500), mode="json_object")
    with pytest.raises(EvaluatorCallError) as raised:
        await adapter.call(MESSAGES)
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None


def test_classify_maps_unexpected_sdk_errors_to_provider_error() -> None:
    request = httpx2.Request("POST", "http://gateway.test/v1/chat/completions")
    response = httpx2.Response(200, request=request)
    assert (
        classify(openai.APIResponseValidationError(response=response, body=None))
        is FailureKind.PROVIDER_ERROR
    )
    assert classify(openai.OpenAIError("odd")) is FailureKind.PROVIDER_ERROR


async def test_fixture_evaluator_plays_its_script_and_records_messages() -> None:
    fixture = FixtureEvaluator("fixture-a", ["first", FailureKind.TIMEOUT, "third"])
    assert (await fixture.call(MESSAGES)).raw_text == "first"
    with pytest.raises(EvaluatorCallError) as raised:
        await fixture.call(MESSAGES)
    assert raised.value.kind is FailureKind.TIMEOUT
    result = await fixture.call(MESSAGES)
    assert result.raw_text == "third"
    assert result.reported_model == "fixture-a"
    assert fixture.calls == [MESSAGES, MESSAGES, MESSAGES]
    assert fixture.model == "fixture-a"


async def test_fixture_evaluator_refuses_to_run_past_its_script() -> None:
    fixture = FixtureEvaluator("fixture-a", ["only"])
    await fixture.call(MESSAGES)
    with pytest.raises(RuntimeError, match="script"):
        await fixture.call(MESSAGES)
