# TDD evidence: Phase 4, intake, package and API

**Source plan:** [`phase-4.plan.md`](phase-4.plan.md), approved under the standing approval of 13 Dec 2026. **Reviews:** [`phase-4.review.md`](phase-4.review.md).
**Workflow:** `/ecc:tdd-workflow`. The failing tests were written and run before the code. Tests of the API use the limited database login that production uses, against a real Postgres 16, in a fresh copy of the migrated database for every test.

## Task report

| Slice | What | Broken on purpose, all caught in the end | Commit |
|---|---|---|---|
| 4.1 to 4.5 | Reading files safely, cleaning, redaction, GitHub, building the package | yes | see `git log phase-3-complete..` |
| 4.6 | Submission fields, states and locks in the database, deletion of old text | yes | `3c1a5ab`, `b692010` |
| 4.7 | The worker reads the evidence and freezes the package | 19 | `8e2a667` |
| 4.8 | Base of the API, storage, email | 26 | `4b4a1ab` |
| 4.9 | Sign-in, roles, personal rules in the database | 33 | `8d5e63a` |
| 4.10 | Hackathons, rubrics, teams, submissions, starting evaluations | 47 | `25114cf` |
| 4.11 | Judging, spot check, release, corrections, results, administration | 44 | `94255ef` |

### What the process found

- **The second layer needs its own test.** In slices 4.9 to 4.11 many rules exist in the program and in the database. Removing one of them went unnoticed, because the other one held. Each layer now has a test.
- **Tests that could not fail.** The test for "many callers ask for the keys once" passed without the lock, because the made-up server answered without waiting. Two races were only sometimes caught until the test held a lock to force the order.
- **Rare faults came from full runs.** Registering twice at the same moment failed only now and then. One full run showed it.
- **Guesses about speed were wrong.** Releasing results took 6.5 s. The first fix, for the cause I assumed, changed nothing. Measuring showed that the emails were the cause: now 1.3 s.

## Last full run

1,803 tests passed in 7 min 49 s on 17 Dec 2026, with 100% line and branch coverage of the whole backend. `ruff` and strict `mypy` are clean (197 files).

## Never tried yet

- A real Supabase project: signing in, the file storage, and the migration with its login that is no superuser.
- The real AI gateway, the real GitHub, and a real mail server.
- Many people at the same time on a real server.
