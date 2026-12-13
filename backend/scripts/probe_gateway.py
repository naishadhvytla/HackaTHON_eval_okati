"""Probe the gateway: which response modes each configured model accepts.

Run from backend/ with a live .env:  uv run python -m scripts.probe_gateway

For each evaluator model it reports:
- whether strict json_schema output is accepted;
- whether json_object output is accepted;
- whether temperature=0 is accepted;
- the model ID the gateway reports back.

It sends a tiny synthetic prompt only. It never sends student data and never prints the key.
"""

import asyncio
import sys
from dataclasses import dataclass
from typing import Any

import openai
from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionMessageParam
from pydantic import ValidationError

from app.config import Settings
from app.evaluation.adapters import classify
from app.evaluation.gateway import ClientFactory, build_client

PROBE_MESSAGES: list[ChatCompletionMessageParam] = [
    {"role": "system", "content": "You reply with JSON only."},
    {"role": "user", "content": 'Return the JSON object {"ok": true}.'},
]
PROBE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["ok"],
    "properties": {"ok": {"type": "boolean"}},
}


@dataclass(frozen=True, slots=True)
class ProbeResult:
    model: str
    json_schema: str
    json_object: str
    temperature_0: str
    reported_model: str | None


async def _attempt(client: AsyncOpenAI, model: str, **extra: Any) -> tuple[str, str | None]:
    try:
        completion = await client.chat.completions.create(
            model=model, messages=PROBE_MESSAGES, temperature=0, **extra
        )
    except openai.BadRequestError:
        return "rejected (HTTP 400)", None
    except openai.OpenAIError as exc:
        return f"error ({classify(exc).value})", None
    return "accepted", completion.model


async def probe_model(client: AsyncOpenAI, model: str) -> ProbeResult:
    schema_format = {
        "type": "json_schema",
        "json_schema": {"name": "probe", "strict": True, "schema": PROBE_SCHEMA},
    }
    json_schema, reported_a = await _attempt(client, model, response_format=schema_format)
    json_object, reported_b = await _attempt(client, model, response_format={"type": "json_object"})
    temperature_0, reported_c = await _attempt(client, model)
    return ProbeResult(
        model=model,
        json_schema=json_schema,
        json_object=json_object,
        temperature_0=temperature_0,
        reported_model=reported_a or reported_b or reported_c,
    )


async def probe_all(settings: Settings, client_factory: ClientFactory) -> list[ProbeResult]:
    models = [settings.evaluator_a_model, settings.evaluator_b_model]
    return [await probe_model(client_factory(settings), model) for model in models]


def render(results: list[ProbeResult]) -> str:
    headers = ("Model", "json_schema", "json_object", "temperature=0", "Reported model")
    rows = [headers] + [
        (r.model, r.json_schema, r.json_object, r.temperature_0, r.reported_model or "-")
        for r in results
    ]
    widths = [max(len(row[i]) for row in rows) for i in range(len(headers))]
    lines = ["  ".join(c.ljust(w) for c, w in zip(row, widths, strict=True)) for row in rows]
    lines.insert(1, "  ".join("-" * w for w in widths))
    return "\n".join(line.rstrip() for line in lines)


def load_settings() -> Settings:
    return Settings()


def main() -> int:
    try:
        settings = load_settings()
    except ValidationError as exc:
        print(
            f"Configuration error ({exc.error_count()} problem(s)); "
            "check .env against .env.example."
        )
        return 2
    if settings.evaluator_mode != "live":
        print("Set EVALUATOR_MODE=live, LLM_BASE_URL and LLM_API_KEY in .env to probe the gateway.")
        return 2
    print(render(asyncio.run(probe_all(settings, build_client))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
