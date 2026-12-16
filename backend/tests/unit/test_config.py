"""Settings refuse unsafe configuration at startup (SEC-05, BD-05, BD-06, DEC-07, DEC-49)."""

from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from app.config import ConfigurationError, Settings, get_settings, load_settings

BASE: dict[str, Any] = {
    "evaluator_a_model": "claude-haiku-5-5",
    "evaluator_a_provider": "anthropic",
    "evaluator_b_model": "gpt-6-luna",
    "evaluator_b_provider": "openai",
}
LIVE: dict[str, Any] = {
    "evaluator_mode": "live",
    "llm_base_url": "https://gateway.example.test/v1",
    "llm_api_key": "test-key-not-real",
}


def make(**overrides: Any) -> Settings:
    return Settings(_env_file=None, **{**BASE, **overrides})


def test_safe_defaults() -> None:
    settings = make()
    assert settings.evaluator_mode == "fixture"
    assert settings.auto_finalization_enabled is False
    assert settings.llm_timeout_seconds == 120
    assert settings.llm_max_attempts == 3
    assert settings.structured_output_mode == "auto"
    assert settings.criterion_gap_limit == Decimal("0.40")
    assert settings.advisor_enabled is False


@pytest.mark.parametrize(("a", "b"), [("openai", "openai"), ("OpenAI", " openai ")])
def test_evaluators_must_use_different_providers(a: str, b: str) -> None:
    with pytest.raises(ValidationError, match="different providers"):
        make(evaluator_a_provider=a, evaluator_b_provider=b)


def test_evaluators_must_use_different_models() -> None:
    with pytest.raises(ValidationError, match="different model"):
        make(evaluator_b_model="claude-haiku-5-5")


@pytest.mark.parametrize("missing", ["llm_base_url", "llm_api_key"])
def test_live_mode_needs_url_and_key(missing: str) -> None:
    with pytest.raises(ValidationError, match="live mode"):
        make(**{**LIVE, missing: None})


def test_live_mode_needs_https_except_on_localhost() -> None:
    with pytest.raises(ValidationError, match="https"):
        make(**{**LIVE, "llm_base_url": "http://gateway.example.test/v1"})
    assert make(**{**LIVE, "llm_base_url": "http://localhost:8080/v1"}).evaluator_mode == "live"
    assert make(**LIVE).llm_base_url == "https://gateway.example.test/v1"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("llm_timeout_seconds", 121),
        ("llm_timeout_seconds", 0),
        ("llm_max_attempts", 4),
        ("llm_max_attempts", 0),
    ],
)
def test_timeout_and_attempts_cannot_exceed_the_srs_limits(field: str, value: int) -> None:
    with pytest.raises(ValidationError):
        make(**{field: value})


@pytest.mark.parametrize("bad", ["1", "0", "1.5"])
def test_gap_limit_must_be_between_0_and_1(bad: str) -> None:
    with pytest.raises(ValidationError, match="gap limit"):
        make(criterion_gap_limit=Decimal(bad))


def test_advisor_needs_a_model_when_enabled() -> None:
    with pytest.raises(ValidationError, match="advisor"):
        make(advisor_enabled=True, advisor_model=None)


def test_api_key_never_appears_in_repr_or_str() -> None:
    settings = make(**LIVE)
    assert "test-key-not-real" not in repr(settings)
    assert "test-key-not-real" not in str(settings)
    assert settings.llm_api_key is not None
    assert settings.llm_api_key.get_secret_value() == "test-key-not-real"


def test_settings_are_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in BASE.items():
        monkeypatch.setenv(key.upper(), value)
    monkeypatch.setenv("AUTO_FINALIZATION_ENABLED", "false")
    monkeypatch.setenv("MODEL_PRICES_JSON", '{"gpt-6-luna": {"input": "0.15", "output": "0.60"}}')
    monkeypatch.setenv("ADVISOR_MODEL", "")  # empty values in .env count as unset
    settings = Settings(_env_file=None)
    assert settings.auto_finalization_enabled is False
    assert settings.model_prices_json["gpt-6-luna"].input == Decimal("0.15")
    assert settings.model_prices_json["gpt-6-luna"].output == Decimal("0.60")
    assert settings.advisor_model is None


def test_malformed_prices_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in BASE.items():
        monkeypatch.setenv(key.upper(), value)
    monkeypatch.setenv("MODEL_PRICES_JSON", '{"m": {"input": "-1", "output": "1"}}')
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_settings_are_frozen() -> None:
    settings = make()
    with pytest.raises(ValidationError):
        settings.auto_finalization_enabled = True  # type: ignore[misc]


def test_get_settings_reads_once_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in BASE.items():
        monkeypatch.setenv(key.upper(), value)
    get_settings.cache_clear()
    try:
        first = get_settings()
        assert first is get_settings()
        assert first.evaluator_b_model == "gpt-6-luna"
    finally:
        get_settings.cache_clear()


def test_validation_error_text_never_contains_the_api_key() -> None:
    with pytest.raises(ValidationError) as raised:
        make(**LIVE, evaluator_b_model="claude-haiku-5-5")
    assert "test-key-not-real" not in str(raised.value)


def test_load_settings_reports_problems_without_any_input_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # SEC-05: pydantic keeps raw input (the key) in errors(); load_settings must not pass it on.
    for key, value in {**BASE, **LIVE, "evaluator_b_model": "claude-haiku-5-5"}.items():
        monkeypatch.setenv(key.upper(), value)
    monkeypatch.setattr(Settings, "model_config", {**Settings.model_config, "env_file": None})
    with pytest.raises(ConfigurationError) as raised:
        load_settings()
    error = raised.value
    assert "different model" in str(error)
    assert "test-key-not-real" not in str(error)
    assert "test-key-not-real" not in repr(error.args)
    assert error.__cause__ is None
    assert error.__suppress_context__ is True


def test_production_requires_live_mode() -> None:
    with pytest.raises(ValidationError, match="production"):
        make(app_env="production")
    origins = ("https://duallens.example",)
    production = make(app_env="production", cors_allowed_origins=origins, **LIVE)
    assert production.app_env == "production"


@pytest.mark.parametrize(
    "field",
    ["evaluator_a_model", "evaluator_a_provider", "evaluator_b_model", "evaluator_b_provider"],
)
def test_blank_model_or_provider_is_refused(field: str) -> None:
    with pytest.raises(ValidationError, match="blank"):
        make(**{field: "   "})


def test_model_ids_are_compared_ignoring_case() -> None:
    with pytest.raises(ValidationError, match="different model"):
        make(evaluator_b_model="CLAUDE-HAIKU-5-5")


@pytest.mark.parametrize(
    "url", ["https://", "https:///v1", "https://user:pass@gateway.example.test/v1"]
)
def test_gateway_url_needs_a_host_and_no_embedded_credentials(url: str) -> None:
    with pytest.raises(ValidationError, match="LLM_BASE_URL"):
        make(**{**LIVE, "llm_base_url": url})
