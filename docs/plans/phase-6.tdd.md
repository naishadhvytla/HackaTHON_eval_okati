# TDD evidence: Phase 6, benchmark, reports and demo pack

**Source plan:** [`phase-6.plan.md`](phase-6.plan.md). **Reviews:** [`phase-6.review.md`](phase-6.review.md).

| Slice | What | Where it is proven |
|---|---|---|
| 6.1 | The numbers of the benchmark, calculated with fractions | `tests/unit/reports/test_benchmark.py`: each border of each target, examples calculated by hand |
| 6.2 | The gold set: template, reader, instructions | `tests/unit/reports/test_gold.py`: every mistake is named with its row |
| 6.3 | `scripts/gold_benchmark.py` | `tests/unit/reports/test_run.py`, `tests/unit/test_gold_benchmark.py`, `tests/integration/test_benchmarks_api.py::test_tc29_*` |
| 6.4 | Accepting a run, or an exception | `tests/integration/test_benchmarks_api.py`; the database holds the same rules |
| 6.5 | The report of a hackathon and its table | `tests/unit/reports/test_hackathon.py` (a prepared data set, counted by hand), `tests/integration/test_report_api.py`, a real download in `frontend/e2e/whole-way.spec.ts` |
| 6.6 | Demo pack | `tests/unit/test_run_demo.py`, `tests/integration/test_demo_fill.py`, [`docs/evidence/demo_run/recorded/report.md`](../evidence/demo_run/recorded/report.md) |

## Result on 17 Dec 2026

- Backend: 1,977 tests passed, with 100% line and branch coverage of everything in Phases 1 to 6. `ruff` and strict `mypy` are clean.
- Website: 206 unit tests and 11 browser tests passed.
- Thirty-one rules were broken on purpose, one at a time. Tests caught 27. The other four had a second protection, or only one hackathon in the test. Each has its own test now, and all 31 are caught.
- The tests for the findings of the reviews were run before the fixes: 28 failed, as they should.

## What the process found

- **Trying the benchmark by hand** showed the most important mistake: the example attack was "caught" only because no evaluator had seen it.
- **The test that fills the demo website** failed although the script worked: the recorded answers named rubric version `1`, and the database calls it `v1`. All answers were refused, as they should be.

## Not tried yet

- The real models, and therefore a real benchmark (TC-29). It needs the gateway and the graded submissions.
