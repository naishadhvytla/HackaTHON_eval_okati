# ADR-0002: Postgres job queue with `SKIP LOCKED` and a separate worker

**Date**: 2026-12-13
**Status**: accepted
**Deciders**: project owner (build prompt section 6), Claude Code (Phase 0)

## Context

Evaluation runs as background jobs with visible status (NFR-01). Concurrency must be configurable to match provider rate limits (NFR-02). Retries and repeated triggers must never create duplicate evaluations (NFR-04, TC-08). A stuck job must recover or go to review (TC-16, TC-17).

The job state and the scoring results must change in the same transaction as the audit row (FR-18, TC-25). That rules out a queue that lives outside the database.

## Decision

- **Queue:** jobs are rows in `evaluation_jobs`. A separate worker process claims them with `SELECT … FOR UPDATE SKIP LOCKED` and a lease (`locked_until`, an attempt counter).
- **Concurrency:** limited by `MAX_CONCURRENT_EVALUATIONS`.
- **Idempotency:** a unique key, `(submission_id, package_hash, rubric_version, prompt_version)` (DEC-38).
- **Recovery:** an expired lease returns the job for recovery. When recovery runs out, the job goes to review with `WORKER_RECOVERY_EXHAUSTED`.

There is no Redis and no Celery.

## Alternatives considered

### Celery or RQ with Redis
- **Pros**: well-known; retries built in.
- **Cons**: another service to run on Windows and on Render. Enqueue and audit cannot share one transaction. The library's own retries would blur the "every attempt logged" rule (BR-09).
- **Why not**: it breaks the single-transaction audit rule and adds infrastructure.

### FastAPI `BackgroundTasks`
- **Pros**: no extra process.
- **Cons**: jobs are lost on restart; no lease; no concurrency limit across instances.
- **Why not**: it fails NFR-04 and TC-16.

## Consequences

### Positive
- One source of truth. Job state, outputs and audit commit together.
- Idempotency is enforced by unique constraints, not by application code alone.

### Negative
- Polling adds a little latency; the poll interval is a setting.
- The worker needs its own process on Render (a Background Worker service).

### Risks
- **Lease timing bugs could double-run a call.** Mitigation: `UNIQUE(job_id, evaluator)`, and integration tests that run two workers against one job.
