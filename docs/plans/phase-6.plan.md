# Phase 6: benchmark, reports and demo pack

Covered by the owner's approval of all phases. Based on SRS FR-17, UC-08, section 12 and TC-29, and on DEC-06, DEC-07 and DEC-110.

## Goal

1. Measure the two evaluators against scores of experienced people, with the five targets of the SRS.
2. Show organizers and administrators how a hackathon went, in numbers that match the stored records, with a CSV export.
3. Show the whole system without a key: at least eight made-up projects, one for every important case.

## Slices

| Slice | What | Proves |
|---|---|---|
| 6.1 | The numbers of the benchmark as pure functions, with the acceptance rule | Section 12 |
| 6.2 | The format of the gold set: a template for the table, the rubric and the files, and a reader that refuses anything incomplete | DEC-06 |
| 6.3 | `scripts/gold_benchmark.py`: runs the real way through (reading, removal of names, pre-scan, both evaluators, seven gates), writes a report and stores the run | TC-29, BD-05 |
| 6.4 | Administrators accept a run that meets all five targets, or approve an exception with a written reason; both are in the audit log | DEC-07, section 12 |
| 6.5 | Report of a hackathon: states, with and without a judge, escalation rate, spread of D, failures, tokens and cost for each model, progress of the judges; CSV export, recorded in the audit log | FR-17, UC-08, BR-10 |
| 6.6 | `demo/` with the made-up projects and `scripts/run_demo.py`, recorded or live, which writes `docs/evidence/demo_run/` | Section 14 |
| 6.7 | Reviews, records, checkpoint | |

## Rules for the benchmark

- **Sizes.** Fewer than 20 graded submissions that both evaluators scored, or no adversarial case at all: the run cannot be accepted, whatever its numbers are.
- **No silent gaps.** A submission without two valid results has no AI mean. It does not count in the averages, is listed by name of its row, and the report says how many there were.
- **Agreed but wrong.** The share is taken of the submissions with D at most 5.00, as the SRS words it. If there is none, the target is not met.
- **Exact.** All comparisons with targets use exact numbers; only the report rounds.
- **Recorded or scripted answers never count.** Only a live run can be accepted.
- **One model pair for each run.** An accepted run counts for exactly these two models and this prompt version. Another prompt needs another run.
- **The limit of small samples** is written in every report.
- Real graded work stays in `gold/data/`, which git ignores. The report has row numbers and no names.

## Risks

| Risk | What I do |
|---|---|
| No graded submissions yet (needed from the owner) | Everything is tested with made-up data. The real run is one command. |
| The gateway has never been used | The same script shows any problem with one submission first (`--limit 1`). |
| Cost of a live run | The script prints the largest possible cost first and stops at a given limit. |
