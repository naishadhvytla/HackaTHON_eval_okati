"""probe_gateway and smoke_live: tested against a mock gateway; they refuse to run unless live."""

import json
from decimal import Decimal
from typing import Any

import httpx2
import pytest
from openai import AsyncOpenAI

from app.config import Settings
from app.verification.decide import Decision
from scripts import probe_gateway, smoke_live
from tests.support.builders import A82, B85, raw_output

LIVE: dict[str, Any] = {
    "evaluator_a_model": "model-a",
    "evaluator_a_provider": "anthropic",
    "evaluator_b_model": "model-b",
    "evaluator_b_provider": "openai",
    "evaluator_mode": "live",
    "llm_base_url": "https://gateway.example.test/v1",
    "llm_api_key": "test-key-not-real",
}


def completion(model: str, content: str) -> dict[str, Any]:
    return {
        "id": "x",
        "object": "chat.completion",
        "created": 0,
        "model": f"{model}-2026-12-01",
        "choices": [
            {
                "index": 0,
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": content},
            }
        ],
        "usage": {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7},
    }


def mock_client(answer: Any) -> AsyncOpenAI:
    return AsyncOpenAI(
        api_key="test-key",
        base_url="http://gateway.test/v1",
        max_retries=0,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(answer)),
    )


async def test_probe_reports_each_mode_and_the_reported_model() -> None:
    def answer(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        if body.get("response_format", {}).get("type") == "json_schema":
            return httpx2.Response(400, json={"error": {"message": "no"}})
        return httpx2.Response(200, json=completion(body["model"], '{"ok": true}'))

    result = await probe_gateway.probe_model(mock_client(answer), "model-a")
    assert result.json_schema == "rejected (HTTP 400)"
    assert result.json_object == "accepted"
    assert result.temperature_0 == "accepted"
    assert result.reported_model == "model-a-2026-12-01"
    table = probe_gateway.render([result])
    assert "model-a" in table
    assert "rejected (HTTP 400)" in table


async def test_probe_reports_transport_errors_by_kind() -> None:
    def answer(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused")

    result = await probe_gateway.probe_model(mock_client(answer), "model-a")
    assert result.json_schema == "error (TRANSPORT)"
    assert result.reported_model is None


async def test_probe_all_covers_both_evaluators() -> None:
    def answer(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        return httpx2.Response(200, json=completion(body["model"], '{"ok": true}'))

    settings = Settings(_env_file=None, **LIVE)
    results = await probe_gateway.probe_all(settings, lambda _s: mock_client(answer))
    assert [r.model for r in results] == ["model-a", "model-b"]


async def test_smoke_run_evaluates_the_fixture_package_end_to_end() -> None:
    outputs = {"model-a": raw_output(A82), "model-b": raw_output(B85)}

    def answer(request: httpx2.Request) -> httpx2.Response:
        model = json.loads(request.content)["model"]
        return httpx2.Response(200, json=completion(model, outputs[model]))

    settings = Settings(_env_file=None, **LIVE)
    job = await smoke_live.run_smoke(settings, lambda _s: mock_client(answer))
    assert job.verification.decision is Decision.AUTO_FINALIZED
    assert job.verification.final_score == Decimal("83.5")
    summary = smoke_live.summarize(job)
    assert "AUTO_FINALIZED" in summary
    assert "model-a-2026-12-01" in summary
    assert "test-key" not in summary


@pytest.mark.parametrize("script", [probe_gateway, smoke_live])
def test_scripts_refuse_to_run_without_a_live_configuration(
    script: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        script,
        "load_settings",
        lambda: Settings(_env_file=None, **{**LIVE, "evaluator_mode": "fixture"}),
    )
    assert script.main() == 2
    assert "EVALUATOR_MODE=live" in capsys.readouterr().out


@pytest.mark.parametrize("script", [probe_gateway, smoke_live])
def test_scripts_report_configuration_errors_without_a_traceback(
    script: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken() -> Settings:
        return Settings(_env_file=None)  # required evaluator settings are missing

    monkeypatch.setattr(script, "load_settings", broken)
    for name in (
        "EVALUATOR_A_MODEL",
        "EVALUATOR_A_PROVIDER",
        "EVALUATOR_B_MODEL",
        "EVALUATOR_B_PROVIDER",
    ):
        monkeypatch.delenv(name, raising=False)
    assert script.main() == 2
    assert "configuration" in capsys.readouterr().out.lower()
