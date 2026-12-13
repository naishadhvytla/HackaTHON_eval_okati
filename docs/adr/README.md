# Architecture Decision Records

Short records of architectural choices, in the Nygard format (`template.md`). Smaller choices and source conflicts are in [`../DECISIONS.md`](../DECISIONS.md).

| ADR | Title | Status | Date |
|-----|-------|--------|------|
| [0001](0001-stack.md) | Next.js, FastAPI and Supabase stack, managed with uv | accepted | 2026-12-13 |
| [0002](0002-database-job-queue.md) | Postgres job queue with `SKIP LOCKED` and a separate worker | accepted | 2026-12-13 |
| [0003](0003-llm-gateway.md) | One OpenAI-compatible gateway behind an evaluator adapter | accepted | 2026-12-13 |
| [0004](0004-decimal-and-rounding.md) | `Decimal` scoring, D from unrounded totals, half-up rounding once | accepted | 2026-12-13 |
