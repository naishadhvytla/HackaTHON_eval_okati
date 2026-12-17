"""Wiring from settings to the gateway (ADR-0003, DEC-18, SEC-05).

Each evaluator gets its own client, so they share no connection or state. SDK retries are off,
because the retry loop is the only retry. The key leaves ``Settings`` only here, to build a
client.
"""

from collections.abc import Callable

from openai import AsyncOpenAI, DefaultAsyncHttpxClient

from app.config import Settings
from app.evaluation.adapters import OpenAICompatibleEvaluator
from app.evaluation.orchestrator import EvaluationPolicy
from app.evaluation.retry import RetryPolicy
from app.extensions.brief import BRIEF_SCHEMA

type ClientFactory = Callable[[Settings], AsyncOpenAI]


def build_client(settings: Settings) -> AsyncOpenAI:
    if settings.evaluator_mode != "live" or not settings.llm_base_url or not settings.llm_api_key:
        msg = "a gateway client needs live mode with LLM_BASE_URL and LLM_API_KEY"
        raise ValueError(msg)
    client = AsyncOpenAI(
        api_key=settings.llm_api_key.get_secret_value(),
        base_url=settings.llm_base_url,
        max_retries=0,
        timeout=float(settings.llm_timeout_seconds),
        # A trusted gateway never redirects a POST; refusing redirects keeps evidence on one host.
        http_client=DefaultAsyncHttpxClient(follow_redirects=False),
    )
    # The SDK falls back to OPENAI_ORG_ID / OPENAI_PROJECT_ID from the environment; never send
    # those headers to a third-party gateway.
    client.organization = None
    client.project = None
    return client


def build_live_evaluators(
    settings: Settings, client_factory: ClientFactory = build_client
) -> tuple[OpenAICompatibleEvaluator, OpenAICompatibleEvaluator]:
    """Evaluator A and B, each with its own client."""
    return (
        OpenAICompatibleEvaluator(
            model=settings.evaluator_a_model,
            client=client_factory(settings),
            mode=settings.structured_output_mode,
            timeout_seconds=settings.llm_timeout_seconds,
        ),
        OpenAICompatibleEvaluator(
            model=settings.evaluator_b_model,
            client=client_factory(settings),
            mode=settings.structured_output_mode,
            timeout_seconds=settings.llm_timeout_seconds,
        ),
    )


def build_live_advisor(
    settings: Settings, client_factory: ClientFactory = build_client
) -> OpenAICompatibleEvaluator | None:
    """Who writes the briefs for judges. None if no model is configured."""
    if not settings.advisor_model:
        return None
    return OpenAICompatibleEvaluator(
        model=settings.advisor_model,
        client=client_factory(settings),
        mode=settings.structured_output_mode,
        timeout_seconds=settings.llm_timeout_seconds,
        schema=BRIEF_SCHEMA,
    )


def policy_from(settings: Settings) -> EvaluationPolicy:
    return EvaluationPolicy(
        retry=RetryPolicy(
            max_attempts=settings.llm_max_attempts,
            timeout_seconds=float(settings.llm_timeout_seconds),
        ),
        gap_limit=settings.criterion_gap_limit,
    )
