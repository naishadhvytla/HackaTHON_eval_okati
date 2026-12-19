# TDD evidence: Phase 7, extensions beyond the SRS

**Source plan:** [`phase-7.plan.md`](phase-7.plan.md). **Reviews:** [`phase-7.review.md`](phase-7.review.md).

| Slice | What | Where it is proven |
|---|---|---|
| 7.1 | Switches with a reason, one place in the routing that can only add reasons, a line in the report | `tests/unit/evaluation/test_routing.py::test_any_escalation_forces_review`, `tests/unit/verification/test_properties.py::test_routing_is_monotone_an_added_escalation_never_turns_review_into_auto`, `tests/integration/test_admin_api.py` |
| 7.2 | Invented quotations | `tests/unit/extensions/test_checks.py` |
| 7.3 | Weak evidence, a mean near a limit, a broken check | `tests/unit/extensions/test_checks.py` |
| 7.4 | The brief for the judge | `tests/unit/extensions/test_brief.py`, `tests/integration/test_briefs.py`, `tests/integration/test_demo_fill.py`, `frontend/src/app/(app)/reviews/[id]/review.test.tsx`, `frontend/e2e/whole-way.spec.ts` |
| 7.5 | Cross-critique, offline only | `tests/unit/extensions/test_cross_critique.py` |

## Result on 19 Dec 2026

- Backend: 2,136 tests passed in 19 minutes, with 100% line and branch coverage of the whole backend. `ruff` and strict `mypy` are clean.
- Website: 208 unit tests and 11 browser tests passed. On this day the computer had little free memory: run side by side, a few unit tests that type text ran past their 5 seconds, and all passed with two workers. The browser tests now give the worker up to 90 seconds for an evaluation, because building the evidence alone took 21 seconds; the checks themselves are unchanged.
- Twenty-nine rules of this phase were broken on purpose, one at a time. Tests caught 26. The other three (allowing 100 as a number, "%" as a share, storing an endless answer uncut) each have their own test now, and all 29 are caught.
- The tests for the findings of both review rounds were run before the fixes: 23 of the second round failed, as they should.

## What the process found

- **The first form of the brief** had one free text per criterion, "where the two differ". No check by words could keep a verdict out of it. Splitting it into A's view and B's view removed the place for a comparison.
- **The browser tests** failed on a slow day although nothing in the code was wrong: the worker needed 21 seconds to build the evidence, and the page waited 15.
- **The test that fills the demo website** showed that the scripted brief asked a question that named both evaluators, which the new rules refuse.
- **One commit of this phase** (`9ce1abb`) went in with two failing tests. It was fixed in the next one (`2a3ebbc`).

## Not tried yet

- A real model for the brief. The checks were made with scripted answers and the reviewers' examples.
- A real cross-critique run. It needs the gold set and the gateway.
