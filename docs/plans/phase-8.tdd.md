# TDD evidence: Phase 8, operation and delivery

**Source plan:** [`phase-8.plan.md`](phase-8.plan.md). **Reviews:** [`phase-8.review.md`](phase-8.review.md).

| Slice | What | Where it is proven |
|---|---|---|
| 8.1 | Daily clean-up: text that is due, unknown files, the audit anchor | `tests/integration/test_daily.py`, `tests/unit/intake/test_storage.py` (listing both storages), `tests/unit/test_worker_entry.py` |
| 8.2 | Speed with 300 projects | [`docs/evidence/speed/report.md`](../evidence/speed/report.md), `tests/unit/test_measure_speed.py` |
| 8.3 | Images, compose, Render and Vercel settings, the login script | `tests/integration/test_create_login.py`; both images built and the whole system run from them: [`docs/evidence/containers/report.md`](../evidence/containers/report.md) |
| 8.4 | GitHub checks | `.github/workflows/checks.yml`; they run once the owner pushes |
| 8.5 | Security pass | [`docs/evidence/security/report.md`](../evidence/security/report.md) |
| 8.6 | Guides, runbook, architecture, API reference, demo, usability form | `tests/api/test_openapi_export.py` keeps `docs/API.md` up to date |

## Result on 19 Dec 2026

- Backend: 2,189 tests passed in 11.5 minutes, with 100% line and branch coverage of the whole backend and of the scoring core. `ruff` and strict `mypy` are clean.
- Website: 208 unit tests (89% of lines), types, lint and the API types clean; browser tests: 11 of 11 passed in a full run. In the run before it, `doubtful.spec.ts` failed once; its error was overwritten before it could be read, and it passed alone and in the next full run. If it fails again, its trace in `frontend/e2e/results/` says why.
- Seventeen rules of this phase were broken on purpose, one at a time. Tests caught 15. The two others (a file with a strange name in a project's folder, and a much shorter waiting time for unknown files) each have a sharper test now, and all 17 are caught.
- The tests for the review findings were run before the fixes, and failed as they should.

## What the process found

- **The breakage round changed the password of the database owner.** With the guard of `create_login` switched off, its test turned the owner itself into the login: roles belong to the whole Postgres server, not to one test database. The password was set back from `.env`, and the test now uses a throwaway role of its own.
- **One of the first breaks was caught only sometimes.** The test's young file was 60 seconds old, so it could not tell one day from 15 minutes, and the clocks of Docker and Windows differ. It is 23 hours old now.
- **The very worst job takes 10.6 minutes,** more than the target, when every limit is reached at once. The report says so.

## Not tried yet

- An evaluation inside the containers, which needs the real gateway.
- Render, Vercel, Supabase, the real gateway and the real GitHub.
- The GitHub checks themselves, until the owner pushes.
- The usability session (TC-30): it needs two or three people.
