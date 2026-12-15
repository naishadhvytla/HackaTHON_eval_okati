# Plan: Phase 3, data, jobs, reliability and audit

**Status:** APPROVED under the standing approval of 13 Dec 2026 ("Approve allsphases"). Written by `/ecc:plan`.
**Sources:** [`phase-0.plan.md`](phase-0.plan.md) §Phase 3; SRS §7.3, §9 entities, FR-02, FR-12 (audit in the same transaction), FR-13, FR-18, NFR-02, NFR-04, NFR-11, NFR-12, BD-14; TC-08, TC-16, TC-17, TC-25, TC-26, TC-28; ADR-0002.
**Complexity:** Large.

## Infrastructure blocker

**Resolved on 15 Dec 2026.** Docker Desktop was installed and Postgres 16.16 runs locally, so the integration tests run and nothing below is reported as "not run" any more. The text is kept as the record of the plan.

Docker is not installed (DEC-26), and no local Postgres exists. Running the embedded `pgserver` package was refused by the session's permission check. The phase therefore splits into two parts.

1. **Parts that need no database.** These are built and proven now, with 100% branch coverage where they are pure:
   - state machines
   - the audit hash chain and its integrity check
   - the idempotency key
   - the budget cap
   - the spot-check sampler
   - the canonical event JSON
2. **Database parts.** These are written test-first, with the integration tests marked `integration`:
   - SQLAlchemy models and Alembic migration 0001
   - immutability triggers
   - the `SKIP LOCKED` worker
   - the advisory-locked audit append in the same transaction
   - TC-08, TC-25 and TC-26

   The integration tests run once `DATABASE_URL` points at a Postgres 16, whether from Docker Compose, a hosted Supabase database, or `pgserver` if you allow it. Until then they are reported as **not run**, never as passing.

## Design

### Pure parts

**`app/domain/states.py`**
- The job, submission, rubric and hackathon state enums and their allowed-transition tables, taken from SRS §7.3, DEC-28 and DEC-29.
- `require_transition(current, target)` raises `IllegalTransition`.
- Terminal states have no exits.

**`app/audit/chain.py`**
- `canonical_event_json(event)`: sorted keys, compact output, Decimals as strings, UTC ISO-8601 datetimes, and a schema version.
- `next_hash(previous, event_json) = sha256(previous + event_json)`. The genesis value is 64 zeros (FR-18).
- `verify_chain(rows)` returns a `ChainReport`: OK, or the first tampered row and why. Why is one of: hash mismatch, broken link, or a sequence gap.

**`app/evaluation/idempotency.py`**
- `job_key(submission_id, package_hash, rubric_version, prompt_version)` (DEC-38).

**`app/evaluation/budget.py`**
- A pre-call cost estimate: package characters converted to a token estimate, multiplied by the price for both evaluators, times the maximum attempts.
- `budget_allows(spent, estimate, cap)` gives `BUDGET_CAP` when it would be exceeded (BD-14).
- The cap is set per hackathon.

**`app/review/spot_check.py`**
- `select_for_spot_check(job_ids, share, rng)` uses `secrets.SystemRandom` by default.
- It returns the sample, with the share and seed source recorded for the audit log (FR-13, TC-28).

### Database parts

**Models and migration**
- `app/db/models.py`: SQLAlchemy 2 typed models for every SRS §9 entity, plus `evaluation_packages`, `review_assignments`, `spot_checks`, `notification_outbox`, `benchmark_runs` and `config_changes` (DEC-36).
- `NUMERIC` columns for scores. An index on every foreign key.
- Unique keys: the job idempotency key, and `UNIQUE(job_id, evaluator)`.

**Migration 0001**
- Tables, constraints and indexes.
- `BEFORE UPDATE OR DELETE` triggers make the audit log, evaluations, criterion scores, evidence references, verification results, manual reviews, corrections and approved rubric rows immutable.
- An RLS-enable placeholder; the policies arrive with auth in Phase 4.

**Worker (`backend/worker/`)**
- Claims jobs with `SELECT … FOR UPDATE SKIP LOCKED` and a lease.
- The concurrency limit comes from `MAX_CONCURRENT_EVALUATIONS`.
- An expired lease is recovered. When recovery is exhausted, the job gets `Failed(RECOVERY_EXHAUSTED)` and goes to review.
- Results are written only after both evaluators finish, in one transaction with their audit events.

**Audit append**
- The append runs inside the caller's transaction, under `pg_advisory_xact_lock` on a fixed key, so the chain is serialised.
- A failed append rolls back the action (TC-25).
- `scripts/audit_check.py` and an admin function run `verify_chain` (TC-26).

**Async driver**
- `asyncpg` 0.32. It has Windows wheels and needs no selector event loop, unlike psycopg async on Windows.
- The URL is `postgresql+asyncpg://`, held in `DATABASE_URL`.

## Tasks (test first, one green commit each)

| Slice | Work | Proves |
|---|---|---|
| 3.1 | `domain/states.py` | Every legal and illegal transition; terminal states; 100% branch coverage |
| 3.2 | `audit/chain.py` | Deterministic event JSON; chain links; tampering found at the exact row (TC-26 logic) |
| 3.3 | `idempotency.py`, `budget.py`, `spot_check.py` | Same inputs give the same key; budget boundary (at the cap is allowed, one cent over is blocked); the sample is the share, random and logged (TC-28 logic) |
| 3.4 | `db/models.py`, Alembic 0001 (`database-reviewer`) | Model metadata tests without a database; migration SQL review |
| 3.5 | Worker and repository functions | Integration: SKIP LOCKED claim, lease recovery, idempotency (TC-08), audit rollback (TC-25), tamper detection (TC-26) |

## Reviews

- `/ecc:python-review` and `/ecc:code-review`
- `database-reviewer` on the migration
- `silent-failure-hunter` on the worker and the audit code
- `security-reviewer` on the audit log

## Risks

| Risk | Mitigation |
|---|---|
| No Postgres, so the integration tests cannot run | The pure parts are proven now. The integration tests are written and marked, and the checkpoint reports them as not run. |
| SQLAlchemy 2.1 API changes | Read the installed docs first (`/ecc:search-first`) |
| Advisory-lock contention under load | One fixed lock key. The audit append is short. Measured in Phase 6. |
