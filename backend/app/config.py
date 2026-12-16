"""Application settings from environment variables and ``.env`` (SEC-05, BD-05, BD-06).

Startup is refused (``ValidationError``) if any of these hold:
- the two evaluators share a provider or a model ID
- live mode lacks the gateway URL or key
- the gateway URL is not https, except on localhost
- the timeout, attempt count or gap limit is outside the SRS limits

Every key and password and the database URL are ``SecretStr``, so they never appear in a ``repr``
or a log line.

Prices in ``MODEL_PRICES_JSON`` should be written as strings, for example
``{"m": {"input": "0.15", "output": "0.60"}}``, so that they stay exact decimals.
"""

from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Final, Literal, Self
from urllib.parse import urlparse

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app.verification.scoring import DEFAULT_GAP_LIMIT, check_gap_limit

REPO_ROOT: Final = Path(__file__).resolve().parents[2]
_LOCAL_HOSTS: Final = frozenset({"localhost", "127.0.0.1", "::1"})


class ModelPrice(BaseModel):
    """US dollars per million tokens, for one model."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    input: Decimal = Field(ge=0)
    output: Decimal = Field(ge=0)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        frozen=True,
        # Never echo raw input (which includes the key) in a validation error (SEC-05).
        hide_input_in_errors=True,
    )

    app_env: Literal["development", "test", "production"] = "development"
    evaluator_mode: Literal["fixture", "live"] = "fixture"

    # postgresql+asyncpg://... It holds the database password, so it is a secret too.
    database_url: SecretStr | None = None

    llm_base_url: str | None = None
    llm_api_key: SecretStr | None = None
    evaluator_a_model: str = Field(min_length=1)
    evaluator_a_provider: str = Field(min_length=1)
    evaluator_b_model: str = Field(min_length=1)
    evaluator_b_provider: str = Field(min_length=1)
    advisor_model: str | None = None
    advisor_enabled: bool = False
    llm_timeout_seconds: int = Field(default=120, ge=1, le=120)
    llm_max_attempts: int = Field(default=3, ge=1, le=3)
    max_concurrent_evaluations: int = Field(default=4, ge=1, le=64)
    structured_output_mode: Literal["auto", "json_schema", "json_object"] = "auto"
    model_prices_json: dict[str, ModelPrice] = Field(default_factory=dict)

    auto_finalization_enabled: bool = False
    criterion_gap_limit: Decimal = DEFAULT_GAP_LIMIT
    spot_check_share: Decimal = Field(default=Decimal("0.10"), ge=0, le=1)
    max_package_chars: int = Field(default=120_000, ge=1_000)
    # Uploaded files: a private Supabase bucket, or a folder on a development computer. The folder
    # must not be inside anything a web server shows.
    supabase_url: str | None = None
    supabase_secret_key: SecretStr | None = None
    supabase_storage_bucket: str = "submissions"
    storage_dir: Path | None = None
    signed_url_ttl_seconds: int = Field(default=300, ge=30, le=3600)

    api_host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    # Addresses or networks, separated by commas, whose X-Forwarded-For header is believed.
    trusted_proxies: str = "127.0.0.1"
    # The web pages that may call the API. The first one is linked in emails.
    cors_allowed_origins: Annotated[tuple[str, ...], NoDecode] = ("http://localhost:3000",)

    email_backend: Literal["console", "file", "smtp"] = "console"
    email_dir: Path | None = None
    smtp_host: str | None = None
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_user: str | None = None
    smtp_password: SecretStr | None = None
    smtp_from: str | None = None
    # Optional. It only raises GitHub's limit of 60 requests an hour; it needs no permissions.
    github_token: SecretStr | None = None

    @field_validator("cors_allowed_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        return tuple(part.strip() for part in value.split(",")) if isinstance(value, str) else value

    def _check_web(self) -> None:
        if self.app_env == "production" and "*" in self.trusted_proxies:
            msg = "TRUSTED_PROXIES cannot be * in production: callers could fake their address"
            raise ValueError(msg)
        if not self.cors_allowed_origins:
            msg = "CORS_ALLOWED_ORIGINS needs the address of our web page"
            raise ValueError(msg)
        for origin in self.cors_allowed_origins:
            parts = urlparse(origin)
            schemes = ("https",) if self.app_env == "production" else ("https", "http")
            if parts.scheme not in schemes or origin != f"{parts.scheme}://{parts.netloc}":
                msg = "CORS_ALLOWED_ORIGINS needs exact origins, like https://example.org"
                raise ValueError(msg)
            if not parts.hostname or "@" in parts.netloc:
                msg = "CORS_ALLOWED_ORIGINS needs a host name in every origin"
                raise ValueError(msg)

    @model_validator(mode="after")
    def _refuse_unsafe(self) -> Self:
        names = (
            self.evaluator_a_model,
            self.evaluator_a_provider,
            self.evaluator_b_model,
            self.evaluator_b_provider,
        )
        if any(not name.strip() for name in names):
            msg = "evaluator models and providers cannot be blank"
            raise ValueError(msg)
        provider_a = self.evaluator_a_provider.strip().casefold()
        if provider_a == self.evaluator_b_provider.strip().casefold():
            msg = "the two evaluators must use different providers (BD-05)"
            raise ValueError(msg)
        if self.evaluator_a_model.strip().casefold() == self.evaluator_b_model.strip().casefold():
            msg = "the two evaluators must each use a different model ID"
            raise ValueError(msg)
        if self.app_env == "production" and self.evaluator_mode != "live":
            msg = "production must run in live mode, never on recorded fixtures"
            raise ValueError(msg)
        if self.evaluator_mode == "live":
            self._check_live_gateway()
        self._check_web()
        check_gap_limit(self.criterion_gap_limit)
        if self.advisor_enabled and not self.advisor_model:
            msg = "the advisor is enabled but ADVISOR_MODEL is not set"
            raise ValueError(msg)
        return self

    def _check_live_gateway(self) -> None:
        key = self.llm_api_key.get_secret_value() if self.llm_api_key else ""
        if not self.llm_base_url or not key:
            msg = "live mode needs LLM_BASE_URL and LLM_API_KEY"
            raise ValueError(msg)
        url = urlparse(self.llm_base_url)
        if not url.hostname or url.username is not None or url.password is not None:
            msg = "LLM_BASE_URL needs a host name and must not embed credentials"
            raise ValueError(msg)
        if url.scheme != "https" and url.hostname not in _LOCAL_HOSTS:
            msg = "LLM_BASE_URL must use https (http is allowed only on localhost)"
            raise ValueError(msg)


class ConfigurationError(Exception):
    """Settings are invalid. The message names fields and problems, never input values."""


def load_settings() -> Settings:
    """Read settings, turning a validation error into a ConfigurationError with no inputs.

    Pydantic keeps the raw input (including the key) in ValidationError.errors(). This
    function is the only place settings are loaded for the app and scripts, so no caller can
    log that input by accident (SEC-05).
    """
    try:
        return Settings()
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in err['loc']) or 'settings'}: {err['msg']}"
            for err in exc.errors(include_input=False, include_url=False, include_context=False)
        )
        raise ConfigurationError(problems) from None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings, read once."""
    return load_settings()
