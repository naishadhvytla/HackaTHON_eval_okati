# ADR-0001: Next.js, FastAPI and Supabase stack, managed with uv

**Date**: 2026-12-13
**Status**: accepted
**Deciders**: project owner (build prompt section 6), Claude Code (Phase 0)

## Context

The SRS proposes Next.js, FastAPI, Supabase (Auth, Postgres, private Storage) and SMTP, with Vercel and Render as hosts (DEC-08). The implementation guide's prototype uses Streamlit and SQLite.

The product needs four role-specific UIs, row-level security, private file storage with signed URLs, and transactional Postgres features: `SKIP LOCKED`, advisory locks and triggers. The dev machine runs Windows 11, with Python managed by uv and Node 24.

## Decision

- **Backend:** Python 3.12 (uv-managed), FastAPI, Pydantic v2, SQLAlchemy 2 with Alembic. Lint and format with ruff, type-check with `mypy --strict`, test with pytest and Hypothesis.
- **Frontend:** Next.js App Router, TypeScript and Tailwind. Vitest and React Testing Library for components, Playwright for end-to-end tests.
- **Platform:** Supabase for Auth, Postgres and Storage.
- **Local development:** Postgres 16 in Docker for integration tests, and a hosted Supabase dev project (DEC-26).

## Alternatives considered

### Streamlit and SQLite (the guide's prototype)
- **Pros**: fastest to a demo; a single process.
- **Cons**: no real role UIs; SQLite has no `SKIP LOCKED`, advisory locks or RLS.
- **Why not**: it cannot meet SEC-01, SEC-02, SEC-04 or FR-18 as specified.

### Django with its own auth
- **Pros**: batteries included; mature admin.
- **Cons**: duplicates Supabase Auth; the SRS names FastAPI.
- **Why not**: it departs from the SRS baseline and gains nothing.

## Consequences

### Positive
- Matches the SRS, so traceability is direct.
- Pydantic models give the API schema and the evaluator output schema from one source.
- OpenAPI-generated types keep the frontend in step with the API.

### Negative
- Two toolchains (uv and npm) and two test runners.
- Supabase Auth needs network access for end-to-end tests.

### Risks
- **Next.js 16, the Supabase SDKs and FastAPI change quickly.** Mitigation: read the installed docs first (`node_modules/next/dist/docs/`, `/ecc:search-first`).
- **Docker is missing on the dev machine.** Mitigation: Phases 1 and 2 need no database; the user installs Docker before Phase 3.
