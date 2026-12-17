"""Gateway wiring from settings: one client per evaluator, SDK retries off (DEC-18, SEC-05)."""

from decimal import Decimal
from typing import Any

import pytest

from app.config import Settings
from app.evaluation.gateway import (
    build_client,
    build_live_advisor,
    build_live_evaluators,
    policy_from,
)
from app.extensions.brief import BRIEF_SCHEMA

LIVE: dict[str, Any] = {
    "evaluator_a_model": "claude-haiku-5-5",
    "evaluator_a_provider": "anthropic",
    "evaluator_b_model": "gpt-6-luna",
    "evaluator_b_provider": "openai",
    "evaluator_mode": "live",
    "llm_base_url": "https://gateway.example.test/v1",
    "llm_api_key": "test-key-not-real",
    "llm_timeout_seconds": 90,
    "llm_max_attempts": 2,
    "criterion_gap_limit": Decimal("0.35"),
}


def settings(**overrides: Any) -> Settings:
    return Settings(_env_file=None, **{**LIVE, **overrides})


def test_client_uses_the_gateway_url_and_turns_sdk_retries_off() -> None:
    client = build_client(settings())
    assert str(client.base_url).startswith("https://gateway.example.test/v1")
    assert client.max_retries == 0
    assert client.api_key == "test-key-not-real"


def test_client_is_refused_outside_live_mode() -> None:
    with pytest.raises(ValueError, match="live mode"):
        build_client(settings(evaluator_mode="fixture"))


def test_each_evaluator_gets_its_own_client_and_model() -> None:
    evaluator_a, evaluator_b = build_live_evaluators(settings())
    assert (evaluator_a.model, evaluator_b.model) == ("claude-haiku-5-5", "gpt-6-luna")
    assert evaluator_a._client is not evaluator_b._client


def test_the_writer_of_the_briefs_has_its_own_model_client_and_schema() -> None:
    advisor = build_live_advisor(settings(advisor_model="adviser"))
    assert advisor is not None
    assert advisor.model == "adviser"
    assert advisor._schema is BRIEF_SCHEMA
    assert build_live_evaluators(settings())[0]._schema is not BRIEF_SCHEMA
    assert build_live_advisor(settings()) is None


def test_policy_comes_from_settings() -> None:
    policy = policy_from(settings())
    assert policy.retry.max_attempts == 2
    assert policy.retry.timeout_seconds == 90
    assert policy.gap_limit == Decimal("0.35")


def test_client_ignores_ambient_openai_org_and_project(monkeypatch: pytest.MonkeyPatch) -> None:
    # These would otherwise be sent as headers to a third-party gateway.
    monkeypatch.setenv("OPENAI_ORG_ID", "org-ambient")
    monkeypatch.setenv("OPENAI_PROJECT_ID", "proj-ambient")
    client = build_client(settings())
    assert client.organization is None
    assert client.project is None
    headers = client.default_headers
    assert "OpenAI-Organization" not in headers or not isinstance(
        headers["OpenAI-Organization"], str
    )


def test_client_does_not_follow_redirects() -> None:
    client = build_client(settings())
    assert client._client.follow_redirects is False
