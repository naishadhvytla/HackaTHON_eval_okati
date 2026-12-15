# TDD evidence: Phase 3, database, worker and audit

**Source plan:** [`phase-3.plan.md`](phase-3.plan.md), approved under the standing approval of 13 Dec 2026. **Reviews:** [`phase-3.review.md`](phase-3.review.md).
**Workflow:** `/ecc:tdd-workflow`. The failing test was written and run before the code. The database tests run against a real Postgres 16.16, in a disposable database that is rebuilt from the migrations for every test.

## Task report

| Slice | RED evidence | GREEN evidence | Commit |
|---|---|---|---|
| 3.1 State machines | `ModuleNotFoundError: app.domain.states` | Green, 100% | `9074651` |
| 3.2 Audit chain | `ModuleNotFoundError: app.audit.chain` | Green, 100% | `f2ad4f4` |
| 3.3 Job key, budget, spot check | `ModuleNotFoundError` for the three modules | Green, 100% | `898e0e0` |
| 3.4 Schema and migration 0001 | `ModuleNotFoundError: app.db.models` | 518 passed (offline checks only) | `9fc094b`, `41f375c` |
| 3.5a Audit store and job claiming | Missing modules | Written before a database existed; the database tests were **not run** then | `53406b9`, `3e6a0bf` |
| 3.5b First run on a real database | 7 errors: `asyncio.run() cannot be called from a running event loop` | 7 passed | `3335e0e` |
| 3.4 First database review | **60 failed**, each a rule the old schema did not enforce | 595 passed | `2851880` |
| 3.5c Job results, cost, storable text | 6 failed (NUL and half surrogate pairs accepted), then missing modules | 548 unit tests passed | `c515ac0` |
| 3.5d Worker | Missing modules | 666 passed | `7a5aac5` |
| Second review round | Missing functions; the behaviour is proven by the broken-guard check below | 697 passed, 100% coverage | `ff735b2` |

### Corrections

- **Broken fixture.** The first seven database tests were committed before a database existed, and their fixture could never have worked. Only running them showed it.
- **Coverage claim.** Phase 3 was once reported at 100% when the last measurement was 99.24%: code that needs a database had not been run. The totals here come from runs that include the database tests.
- **A rule of mine was wrong.** The first version of a range check refused a reported total of 100.01, which gate 7 accepts. It was corrected before any release.

## Broken-guard check

A passing test proves little if it cannot fail. Each guard below was removed on purpose, one at a time, and the database tests were run. At least one test must fail each time.

| Guard removed | First test that failed |
|---|---|
| The worker must still hold the lease to save | `test_a_worker_that_lost_its_lease_stores_nothing` |
| The estimated cost is reserved | `test_the_budget_cap_is_checked_before_anything_is_sent` |
| The hackathon's budget is locked while it is checked | `test_a_second_job_waits_while_the_first_checks_the_budget` |
| Recoveries run out | `test_a_job_whose_worker_keeps_stopping_goes_to_review_unsent` |
| Scores of an INVALID output are not stored | `test_an_invalid_output_is_kept_exactly_with_the_gate_it_failed` |
| Saving is tried more than once | `test_tc25_if_the_audit_write_fails_no_result_is_stored` |
| A job goes to review after the last failed save | `test_tc25_if_the_audit_write_fails_no_result_is_stored` |
| Review can always be recorded | `test_a_result_that_can_never_be_stored_goes_to_review_and_is_not_rerun` |
| The spot-check draw is recorded | `test_the_sample_is_drawn_only_once_even_if_it_was_empty` |
| The draw waits for running jobs | `test_the_sample_waits_until_every_job_has_finished` |
| A start is checked before the job is created | `test_a_refused_start_never_leaves_a_job_behind` |
| Missing audit events are reported | `test_a_finished_job_without_its_audit_event_is_reported` |

All 12 were caught.

The first version of this check, on `7a5aac5`, found a real gap: no test noticed when the lease check was removed. `test_a_worker_that_lost_its_lease_stores_nothing` was added for it.

## Commands

```powershell
docker compose up -d db
cd backend; uv run pytest                                             # unit tests only, no database
cd backend; uv run pytest -m "integration or not integration" --cov   # everything
```

## Known gaps

- The worker has only run with scripted evaluators. A live run needs the gateway key.
- If the worker stops after the evaluators answer and before the result is saved, that result is lost and the evaluators run again (DEC-73).
- Migration 0001 has been tested with Supabase's roles reproduced on a local Postgres, not on a real Supabase project.
