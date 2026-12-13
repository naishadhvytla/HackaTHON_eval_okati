# TDD evidence: Phase 1, verification engine

**Source plan:** [`phase-1.plan.md`](phase-1.plan.md), approved 13 Dec 2026 with the defaults: no precision limit, every evidence reference must resolve, unknown fields are INVALID.
**Workflow:** `/ecc:tdd-workflow`. For each slice, the failing test was written and run before any code. Each slice is one green conventional commit, as the build prompt requires, so the RED runs are recorded here rather than committed separately.

## User journeys (from the plan)

- **System:** every raw evaluator output is parsed strictly and checked against the seven gates, so that no malformed, invented or inconsistent output can be scored (FR-08, FR-09).
- **System:** SA, SB, D and every criterion gap are computed exactly, so that rounding never moves the 5.00 boundary or the 40% boundary (FR-10, BD-02, BD-04).
- **Organizer:** a job is auto-finalized only when every condition holds. Every other job goes to a judge with all its reasons (FR-11, BR-04 to BR-06).
- **Judge:** each review case lists its reasons in a fixed order and shows the criteria flagged `insufficient_evidence` (FR-09, FR-14).
- **Administrator:** auto-finalization stays off until the benchmark is accepted. Unsupported and over-budget jobs are never AI-scored (DEC-07, DEC-24, BD-14).

## Task report

| Slice | RED evidence (run before the code) | GREEN evidence | Commit |
|---|---|---|---|
| 1.1 Models and gate 1 | `ModuleNotFoundError: No module named 'app.verification'` (2 collection errors) | 45 passed. Coverage reached 100% once `test_numeric.py` and `test_reasons.py` covered `numeric.py` and `reasons.py`. | `4e44c4d` |
| 1.2 Gates 2 to 7 | `ModuleNotFoundError: app.verification.gates`; `test_assessment_criterion_id_must_be_a_short_token`: 3 failed (runtime RED) | 89 passed; `gates.py` 100% (118 statements, 30 branches) | `4319fe2` |
| 1.3 Scoring | `ModuleNotFoundError: app.verification.scoring` | 119 passed; `scoring.py` 100% | `ec0e5be` |
| 1.4 Decision | `ModuleNotFoundError: app.verification.decide` | 156 passed; `decide.py` 100% (76 statements, 22 branches) | `b489d88` |
| 1.5 Routing | `ModuleNotFoundError: app.evaluation` | 170 passed; `routing.py` 100% (43 statements, 16 branches) | `9130c0c` |
| 1.6 Properties | One property was falsified by Hypothesis (see "Test corrections" below) | 7 properties pass under the `default` profile and the derandomized `ci` profile (300 examples each); 177 passed | `e8c0817` |
| 1.7 Demo | `ModuleNotFoundError: scripts` | 3 passed; `uv run python -m scripts.demo_threshold` prints SRS §5.2 rows 1 to 9 exactly; 180 passed | `1023399` |

### Test corrections (the test was wrong, not the code)

1. **`test_reported_total_that_cannot_be_compared_exactly_fails_closed`.**
   - The first version used `82.000…0001` (501 decimal places) and expected TOTAL_MISMATCH.
   - The exact difference from 82 is `1E-501`, a single digit. It is computed exactly and lies within the 0.01 tolerance, so passing is correct.
   - The test now uses `82.00111…1`, whose difference has 450 significant digits; that case fails closed. A new test pins the case that passes exactly.
2. **`test_gap_limit_is_applied_exactly`.** With a limit of 0.0667, criterion C6 (10 marks, so a limit of 0.667) has a gap of 1 (9 against 8). It *is* above the limit, so the expected result was corrected to `["C6"]`.
3. **Routing monotonicity property.**
   - Hypothesis found that `AUTO_FINALIZATION_DISABLED` disappears when an escalation is added. That is by design: the approved plan records the code only when the switch is the sole blocker.
   - The route stays MANUAL_REVIEW, and the "never REVIEW to AUTO" property still holds and is still asserted.
   - The narrower "every other reason survives" assertion now excludes that one code, and the routing docstring states the rule.

None of these weakened a rule from section 3 of the build prompt. Each fixed an expectation that contradicted exact arithmetic or the approved design.

## Test specification (what is guaranteed)

| # | Guarantee | Test | Type | Result |
|---|---|---|---|---|
| 1 | Digits are parsed exactly (`0.30000000000000001` stays exact); no float is ever involved | `test_parsing.py::test_decimal_digits_are_kept_exactly` | unit | PASS |
| 2 | Duplicate JSON keys, extra fields, missing fields, boolean or string scores and deep nesting all give SCHEMA_INVALID; a duplicate key never silently wins | `test_parsing.py` (8 tests) | unit | PASS |
| 3 | Error text never echoes model input, and criterion IDs must be short tokens | `test_parsing.py::test_errors_never_echo_the_input`, `::test_assessment_criterion_id_must_be_a_short_token` | unit | PASS |
| 4 | A rubric must total exactly 100, with no rounding: 99, 101, 99.99 and 100 + 1E-450 are all rejected | `test_models.py::test_tc06_*`, `::test_rubric_total_is_exact_not_rounded` | unit | PASS |
| 5 | Each gate code fires for its own case (TC-09 to TC-12) | `test_gates.py` (30 tests) | unit | PASS |
| 6 | The gates never stop at the first failure. After a schema failure, gates 2 to 7 show NOT_EVALUATED. The raw text is never changed. | `test_gates.py::test_gates_do_not_short_circuit`, `::test_tc09_malformed_json_*`, `::test_output_is_never_mutated` | unit | PASS |
| 7 | Every evidence reference must resolve (DEC-43) | `test_gates.py::test_every_reference_must_resolve_not_just_one` | unit | PASS |
| 8 | Arithmetic that would lose precision fails closed instead of rounding (DEC-48) | `test_numeric.py`, `test_gates.py::test_total_that_cannot_be_summed_exactly_fails_closed` | unit | PASS |
| 9 | The FR-10 D examples hold, and the float trap does not occur | `test_scoring.py::test_fr10_d_examples`, `::test_float_trap_85_minus_80_is_exactly_5` | unit | PASS |
| 10 | The final score rounds half-up, not to even, and only once: 82.2451 gives 82.2 | `test_scoring.py::test_tc15_*`, `::test_half_up_not_bankers`, `::test_final_score_is_rounded_once_not_twice` | unit | PASS |
| 11 | Rows 1 to 8 of the SRS §5.2 matrix give the specified decisions; row 9 is covered through routing | `test_decide.py::test_matrix_row_*`, `test_routing.py::test_unsupported_submission_never_gets_a_score` | unit | PASS |
| 12 | TC-13, TC-14 and TC-16 to TC-20 | `test_decide.py::test_tc13_*` to `::test_tc20_*` | unit | PASS |
| 13 | The 40% boundary: 10 against 18 passes, 10 against 19 escalates, and a configured limit is honoured | `test_decide.py::test_gap_of_exactly_40_percent_*`, `::test_gap_just_above_*`, `::test_configured_gap_limit_is_used` | unit | PASS |
| 14 | Reasons are always collected in the same fixed order | `test_decide.py::test_reasons_come_in_a_fixed_order_*`, `::test_gap_and_d_reasons_follow_injection_reasons` | unit | PASS |
| 15 | Result objects reject inconsistent states: AUTO with reasons, AUTO without a score, a score without AUTO | `test_decide.py::test_*_is_impossible`, `test_routing.py::test_*_is_impossible`, `test_gates.py::test_output_validation_*` | unit | PASS |
| 16 | UNSUPPORTED, BUDGET_CAP, VERIFICATION_MISSING, AUTO_FINALIZATION_DISABLED and any escalation each force review | `test_routing.py` (14 tests) | unit | PASS |
| 17 | Swapping A and B never changes the decision, D or the final score | `test_properties.py::test_swapping_a_and_b_never_changes_the_outcome` | property | PASS |
| 18 | When both outputs are VALID and unflagged, AUTO happens if and only if D ≤ 5.00 and every gap ≤ limit × max | `test_properties.py::test_auto_if_and_only_if_d_and_every_gap_are_within_limits` | property | PASS |
| 19 | The final score equals a half-up mean computed independently with `Fraction` | `test_properties.py::test_final_score_is_the_half_up_mean_rounded_once` | property | PASS |
| 20 | A failed, missing, INVALID or injection-flagged output never gives AUTO | `test_properties.py::test_failed_missing_or_invalid_never_auto_finalizes`, `::test_any_injection_flag_never_auto_finalizes` | property | PASS |
| 21 | The route is AUTO_FINALIZE only when every routing input allows it, and adding an escalation never turns REVIEW into AUTO | `test_properties.py::test_routing_is_auto_only_*`, `::test_routing_is_monotone_*` | property | PASS |
| 22 | The demo script reproduces the SRS §5.2 matrix | `test_demo_threshold.py` (3 tests) | unit | PASS |

## Coverage

- `uv run pytest --cov`: 180 passed, with 100% coverage (468 statements and 80 branches; none missed or partial).
- `uv run coverage report --include="app/verification/*,app/evaluation/routing.py" --fail-under=100`: exit 0.

**Known gaps, all planned:**
- TC-05: the intake part comes in Phase 4.
- TC-06: the API part comes in Phase 4.
- TC-16: the retry-loop part comes in Phase 2.
- TC-19: the end-to-end pre-scan comes in Phases 2 and 4.

`scripts/` is outside the coverage measurement, but `test_demo_threshold.py` tests it.

## Review fixes (after slice 1.7)

Three read-only reviewers ran on the Phase 1 diff: `python-reviewer`, `silent-failure-hunter` and `code-reviewer`. None found a CRITICAL issue or any input that reaches AUTO wrongly.

Both the Python and the code reviewer found one HIGH or MEDIUM fail-closed defect: `decide()` could raise on two outputs that each passed every gate. All the accepted findings were fixed test-first, each in a separate `fix:` commit:

| Commit | Finding | RED evidence | GREEN evidence |
|---|---|---|---|
| `bd33920` | A huge exponent crashed gate 1. Model-chosen JSON keys were echoed into the details. `ParseResult` could be inconsistent. | 7 failed (`InvalidOperation` raised; keys echoed) | 187 passed |
| `0f93453` | Non-finite input passed silently through the exact helpers. `"."` and Hangul fillers counted as text. Duplicate references passed. Gate results could be built inconsistent. Same-version, different-content rubrics were not detected. | 26 failed | 215 passed |
| `6ba5c6c` | Cross-output arithmetic could raise (398-digit cases from both reviewers). The gap limit could be 1. An AUTO result could contradict itself. The gap limit used was not recorded. | 13 failed (`Inexact`, `DID NOT RAISE`) | 224 passed |
| `42690e6` | Truthy routing flags (`"false"` counted as on). A MANUAL_REVIEW route could have no reason. Property tests asserted only outcomes. | 16 failed | 241 passed |
| `36ab347` | The demo rounded values for display (a D of 5.004 showed as 5.00). Row 9's label was hard-coded. | 1 collection error | 245 passed |
| `b07df6d` | Missing docstrings on public types | none (documentation only) | 245 passed |

**Not changed, with the reason:**
- `insufficient_evidence` does not escalate. That follows the SRS: TC-12 says "accepted; shown to the judge". The escalation gate is the planned Phase 7 extension.
- `Rubric.criteria_by_id` is rebuilt on each call. That is negligible at 6 to 8 criteria.
- `method` is a `str`, not an enum.
- The demo imports the test builders. Phase 6's `demo/` pack replaces it.

The new decisions are DEC-49 to DEC-55 in `docs/DECISIONS.md`.

**Final:** 245 passed, with 100% line and branch coverage on `app/verification/*` and `app/evaluation/routing.py`.
