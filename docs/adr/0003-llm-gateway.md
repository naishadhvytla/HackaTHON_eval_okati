# ADR-0003: One OpenAI-compatible gateway behind an evaluator adapter

**Date**: 2026-12-13
**Status**: accepted
**Deciders**: project owner (build prompt sections 4 and 7), Claude Code (Phase 0)

## Context

The SRS requires two evaluators from providers at different companies (BD-05), structured JSON output (FR-08) and model changes by configuration (NFR-07). The base URL, key and model IDs must live only in environment variables (SEC-05), and no tools may be passed to the models (invariant 11). The project owner has one key for one OpenAI-compatible third-party gateway that serves both the Anthropic and the OpenAI models.

## Decision

**One interface.** `EvaluatorAdapter` has two implementations:
- `OpenAICompatibleEvaluator` uses the official `openai` Python SDK as a client only. Each evaluator gets its own client, built from `LLM_BASE_URL` and `LLM_API_KEY`, with `max_retries=0`.
- `FixtureEvaluator` replays recorded JSON. All tests, CI and demo mode use it, so none of them needs a key.

**Structured output:**
- Try `response_format` with a strict JSON schema first, then fall back to JSON mode.
- Every output, either way, is parsed with Pydantic and then checked by the seven gates.
- `STRUCTURED_OUTPUT_MODE` sets the mode. `scripts/probe_gateway.py` reports which modes each model accepts.

**Settings:**
- They load with `pydantic-settings`.
- Startup is refused if the two evaluators share a provider label or a model ID, or if the key or URL is missing in live mode.

**Recorded on every evaluation:** the model ID the gateway reports, the prompt and schema versions, the attempts, the latency and the token counts.

## Alternatives considered

### Vendor SDKs (Anthropic, OpenAI) with one key each
- **Pros**: native structured-output features; provider separation is visible in code.
- **Cons**: two client stacks to test; the owner has no direct vendor keys.
- **Why not**: it does not match the owner's access, and the adapter interface keeps it possible later.

### An agent framework (LangChain or similar)
- **Pros**: provider abstraction.
- **Cons**: tool use and hidden retries by default; more surface for injection.
- **Why not**: invariant 11 ("code decides, models advise") and BR-09.

## Consequences

### Positive
- Models change by configuration. Tests never need network or keys.
- The provider and model separation is enforced at startup, not by convention.

### Negative
- The gateway is a single point of failure for both evaluators. An outage sends every job to review, which is fail-closed and accepted.

### Risks
- **The gateway may not honour json_schema mode for Anthropic models.** Mitigation: JSON-mode fallback, the gates, and the Phase 2 probe.
- **The gateway's data terms are unverified (SEC-13).** Mitigation: synthetic data only until the owner confirms them, as recorded in the runbook.
- **The model ID the gateway reports may differ from the one requested.** Mitigation: both are stored; reports use the reported ID.
