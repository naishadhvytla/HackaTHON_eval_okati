# Dual Lens: Hackathon Evaluation Engine

Dual Lens scores each hackathon submission with **two independent LLM evaluators from different providers**. Both read the same frozen, hashed evidence package. Fixed deterministic rules check their outputs.

- A result is auto-finalized only when both outputs are valid, nothing is flagged, no single criterion differs too much, and the two totals are within **5.00 marks** of each other.
- Every other case goes to a human judge.

**Status:** Phase 2 complete (evaluators, prompts and gateway). See [`docs/PLAN.md`](docs/PLAN.md).

## Prerequisites (Windows)

| Tool | Version | Notes |
|---|---|---|
| [uv](https://docs.astral.sh/uv/) | 0.12 or later | Installs and manages Python 3.12 for the backend |
| Node.js | 24.15 or later | For the Next.js frontend (Vitest 5 and jsdom 31 need it) |
| Git | any recent | |
| Docker Desktop | any recent | From Phase 3, for the local Postgres used by integration tests |

## Setup (PowerShell)

1. **Copy the environment template.** Then fill in your own values. Never commit `.env`.

   ```powershell
   Copy-Item .env.example .env
   ```

2. **Backend:**

   ```powershell
   cd backend; uv sync; uv run pytest
   ```

3. **Frontend:**

   ```powershell
   cd frontend; npm ci; npm test
   ```

Tests and demo mode use recorded evaluator outputs, so they need no API key.

## Repository layout

```
backend/    FastAPI app, verification engine, evaluators, worker, tests, scripts
frontend/   Next.js app (student, organizer, judge, admin)
demo/       synthetic demo pack (Phase 6)
gold/       gold-set templates only; real graded data is never committed
docs/       plan, traceability, decisions, ADRs, source documents
```

## Documentation

- [`docs/PLAN.md`](docs/PLAN.md): phases and dates
- [`docs/TRACEABILITY.md`](docs/TRACEABILITY.md): requirement, module and test for each item
- [`docs/DECISIONS.md`](docs/DECISIONS.md): source conflicts and design choices
- [`docs/adr/`](docs/adr/README.md): architecture decision records
- [`CLAUDE.md`](CLAUDE.md): rules for the AI-assisted build
