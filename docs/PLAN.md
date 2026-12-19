# Plan

The approved full-build plan, with its slices, risks and the answers to the Phase 0 questions, is in [`plans/phase-0.plan.md`](plans/phase-0.plan.md). Each later phase gets its own plan file, `plans/phase-N.plan.md`, approved before any code. This page is the one-screen view.

**Process.** Every phase:
1. Starts with `/ecc:plan`.
2. Is built test-first with `/ecc:tdd-workflow`.
3. Gets the reviews listed in `CLAUDE.md`.
4. Ends at a checkpoint: tests and the verification loop, a TRACEABILITY update, a commit and a `phase-N-complete` tag, `/ecc:save-session`, a report, then a stop for approval.

**Dates.** Working days are Monday to Friday from 14 Dec 2026, with 25 Dec and 1 Jan off. The target end is 7 Jan 2027 (DEC-27).

| Phase | Scope | SRS build order | Target checkpoint | Status |
|---|---|---|---|---|
| 0 | Orientation, plan, docs, scaffold | none | CP0: Sun 13 Dec (done) | complete |
| 1 | Pure verification engine: models, seven gates, scoring, decision, routing; 100% branch coverage | CU-3 | CP1: Sun 13 Dec (done) | complete |
| 2 | Package format and hash, prompts, settings, adapters, retry loop, orchestrator, injection layers, gateway probe | CU-3 | CP2: Mon 14 Dec (done) | complete |
| 3 | SQLAlchemy models and migrations, state machines, idempotency, worker, audit chain, budget cap, spot checks | Data and reliability | CP3: Tue 15 Dec (done) | complete |
| 4 | Upload checks, extraction, guard, GitHub evidence, package builder, Supabase auth, API for all use cases | CU-1, CU-2, CU-4 | CP4: Thu 17 Dec (done) | complete |
| 5 | Next.js screens for four roles, accessibility, Playwright end-to-end tests | Product | CP5: Thu 17 Dec (done) | complete |
| 6 | Gold-set benchmark, reports and CSV, demo pack (recorded and live) | CU-5 | CP6: Thu 17 Dec (done) | complete |
| 7 | Extensions behind flags: quote verifier, risk gates, advisor brief, offline cross-critique | Beyond SRS core | CP7: Sat 19 Dec (done) | complete |
| 8 | Hardening, security pass, retention job, hosting config, documentation, demo script | Completion | FINAL: Sat 19 Dec (done) | complete |

## What you need to do, and when

| By | Action | Why |
|---|---|---|
| Before Phase 2 (about 16 Dec) | Create `.env` at the repository root with `LLM_BASE_URL` and `LLM_API_KEY`; confirm the four model IDs | Live smoke test and `probe_gateway.py` |
| Before Phase 2 | Check the gateway's data terms (no training, limited retention) | SEC-13 |
| Done 15 Dec | Install Docker Desktop | Integration tests against Postgres 16 (DEC-26) |
| Before Phase 4 (about 22 Dec) | Create a free hosted Supabase dev project; put its URL and keys in `.env` | Auth, Storage, Playwright users |
| By about 2 Jan | Supply 20 to 30 human-graded submissions (kept out of git) | TC-29, gold-set acceptance |

## Related documents

- [`TRACEABILITY.md`](TRACEABILITY.md): every requirement, its module and its proving test.
- [`DECISIONS.md`](DECISIONS.md): source conflicts and design choices.
- [`adr/`](adr/README.md): architecture decision records.
