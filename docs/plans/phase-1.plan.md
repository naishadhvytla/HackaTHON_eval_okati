# Plan: Phase 1, verification engine (pure core, CU-3)

**Status:** APPROVED with the recommended defaults (Sun 13 Dec 2026): no precision limit on scores, every evidence reference must resolve, unknown fields are INVALID.
**Sources:**
- [`phase-0.plan.md`](phase-0.plan.md), §Phase 1
- SRS: FR-08 to FR-12, §5.1 formulas, §5.2 decision matrix, BR-04 to BR-06, BD-01 to BD-04, TC-05 and TC-09 to TC-20

**Complexity:** Medium. The code is small, but every branch must be proven.
**Target:** CHECKPOINT 1, Wed 16 Dec.

## Summary

This phase builds the deterministic core that decides AUTO_FINALIZED or MANUAL_REVIEW:
1. Parse the raw evaluator JSON into a validated output.
2. Check it against the seven gates.
3. Compute SA, SB, D and every criterion gap exactly.
4. Route the result.

The code is pure Python: no database, no network, no LLM, no clock and no randomness, checked with `mypy --strict`.

**Done means:**
- 100% line and branch coverage on `app/verification/` and `app/evaluation/routing.py`.
- Every SRS decision-matrix row and every one of TC-09 to TC-20 is a named test.
- Property tests prove that nothing doubtful can ever reach AUTO.

**Out of scope:**
- Package builder and hash, prompts, adapters, retries, orchestrator: Phase 2.
- State machines and persistence: Phase 3.
- The injection pre-scan: Phase 4. Phase 1 takes pre-scan flags as an input.

## Research done (`/ecc:search-first`)

The only new runtime dependency is **Pydantic** (latest is 2.14.4, which needs Python 3.10 or later). A probe script, `scratchpad/probe_pydantic_decimal.py`, was run against it. The results decide how evaluator output is parsed:

| Finding | Consequence for the design |
|---|---|
| `model_validate_json` turns `0.30000000000000001` into `Decimal('0.3')`: the value passes through a float | **Not used.** Raw text is parsed with `json.loads(parse_float=Decimal, parse_int=Decimal)`, which keeps every digit. |
| Strict JSON mode accepts the string `"85"` as a `Decimal` | **Not used.** After `json.loads`, Pydantic validates in Python strict mode, which rejects a string score. |
| Python strict mode rejects `float`, `bool`, `str`, `NaN` and `Infinity` for `Decimal` | Booleans and floats can never become scores. |
| `json.loads` accepts `NaN` and `Infinity` tokens, and lets the last of two duplicate keys win silently | `parse_constant` maps NaN and Infinity to `Decimal`, so gate 4 can report `SCORE_NOT_FINITE`. `object_pairs_hook` rejects duplicate keys as `SCHEMA_INVALID`; letting the last key win would be a silent correction (FR-09). |
| In floats, `85.01 − 80.0` is `5.010000000000005`; in `Decimal` it is exactly `5.01` | A test pins this float trap. |

## Requirements restatement (Phase 1 only)

1. **Rubric (FR-03, BD-03):** criteria have unique IDs and unique names. Every maximum is a positive `Decimal`, and the maximums total exactly 100. An invalid rubric cannot be constructed.
2. **Evaluator output contract (FR-08):**
   - the rubric version
   - for each criterion: a score, 1 to 3 evidence references (or an `insufficient_evidence` flag with a reason), and a justification
   - overall feedback, strengths and improvements
   - a reported total
   - a `suspected_injection` flag with a reason
3. **Seven gates (FR-09):** every gate runs and reports. If gate 1 fails, gates 2 to 7 are reported as `NOT_EVALUATED`. Failing any gate makes the output INVALID. The raw text is never changed.
4. **Scores (FR-10, §5.1):** SA and SB are server-recomputed sums of the criterion scores. `D = |SA − SB|` and `gc = |ac − bc|` use unrounded `Decimal` values. They exist only when both outputs are VALID; otherwise they are "not used", as in the SRS.
5. **Decision (FR-11, BR-04 to BR-06):** AUTO_FINALIZED only when all of these hold:
   - both outputs are VALID
   - no pre-scan flag and no flag from either model
   - every `gc ≤ limit × mc`
   - `D ≤ 5.00`

   Anything else is MANUAL_REVIEW, with every applicable reason collected in a fixed order.
6. **Final score (FR-12, BD-01, BD-02):** `round_half_up((SA + SB) / 2, 1)` with method `MEAN_OF_TWO`, for AUTO_FINALIZED only. It is rounded once, in one function.
7. **Routing (`evaluation/routing.py`):** combines the verification result with the system gates:
   - UNSUPPORTED: never an AI score
   - BUDGET_CAP: no call was made
   - `AUTO_FINALIZATION_ENABLED`: default false
   - future escalations

   It is monotone: it can only turn AUTO into REVIEW, never the reverse.

## Design

### Module map (all pure; public API only)

| Module | Public API |
|---|---|
| `app/verification/models.py` | `Band`, `Criterion`, `Rubric` (validators: total exactly 100, positive maximums, unique IDs and names); `CriterionAssessment`, `EvaluatorOutput` (strict, frozen, no extra fields) |
| `app/verification/reasons.py` | `ReasonCode` (StrEnum); `Reason(code, subject)`, rendered as `CODE` or `CODE:subject`; `GateStatus` (PASSED, FAILED, NOT_EVALUATED) |
| `app/verification/parsing.py` | `parse_evaluator_output(raw: str) -> ParseResult` (gate 1) |
| `app/verification/gates.py` | `validate_output(raw, rubric, evidence_ids) -> OutputValidation`; one function for each of gates 2 to 7 |
| `app/verification/scoring.py` | `server_total(output)`; `compare(a, b, rubric, gap_limit) -> Comparison` (SA, SB, D, gaps); `final_score(sa, sb) -> Decimal` |
| `app/verification/outcomes.py` | `EvaluatorOutcome` = `Completed(validation)`, `Failed(kind: FailureKind, detail)` or `Missing`. `FailureKind`: TIMEOUT, RATE_LIMITED, TRANSPORT, PROVIDER_ERROR, CLIENT_ERROR, RECOVERY_EXHAUSTED. |
| `app/verification/decide.py` | `D_THRESHOLD = Decimal("5.00")` (a constant, DEC-35); `decide(a, b, rubric, prescan_flags, gap_limit) -> VerificationResult` |
| `app/evaluation/routing.py` | `route(verification \| None, *, submission_supported, budget_blocked, auto_finalization_enabled, escalations=()) -> RoutingDecision` |

`gap_limit` must satisfy `0 < gap_limit ≤ 1`. It is a setting, audited in Phases 2 and 3; Phase 1 takes it as an argument with the default `Decimal("0.40")`.

### Evaluator output (the JSON contract; also the basis of the Phase 2 strict schema)

```json
{
  "rubric_version": "CAA-HACK-GEN@1.0",
  "criteria": [
    {"criterion_id": "C1", "score": 12.5, "evidence_refs": ["F1:p2:s1"],
     "insufficient_evidence": false, "insufficient_evidence_reason": null,
     "justification": "…", "feedback": "…"}
  ],
  "overall_feedback": "…", "strengths": ["…"], "improvements": ["…"],
  "reported_total": 82.0,
  "suspected_injection": false, "injection_reason": null
}
```

### Gates (FR-09)

| Gate | Check | Reason codes |
|---|---|---|
| 1 Schema | Valid JSON; no duplicate keys; matches the strict model (required fields, exact types, no extra fields); booleans are never accepted as numbers | `SCHEMA_INVALID` (detail: Pydantic error locations only) |
| 2 Rubric version | `output.rubric_version == rubric.version` | `RUBRIC_VERSION_MISMATCH` |
| 3 Criteria set | Each rubric criterion appears exactly once | `MISSING_CRITERIA:C6`, `DUPLICATE_CRITERION:C2`, `UNKNOWN_CRITERIA:C9` |
| 4 Score range | Every known criterion's score is finite and `0 ≤ score ≤ mc` | `SCORE_NOT_FINITE:Cx`, `SCORE_OUT_OF_RANGE:Cx` |
| 5 Evidence | Without the flag: 1 to 3 references. With `insufficient_evidence`: 0 to 3 references and a reason that is not blank. **Every** reference must resolve to an evidence-unit ID in the package (DEC-43). | `EVIDENCE_COUNT:Cx`, `EVIDENCE_UNRESOLVED:Cx`, `INSUFFICIENT_EVIDENCE_NO_REASON:Cx` |
| 6 Justification | Not blank after stripping whitespace and Unicode format characters (category Cf, such as zero-width spaces) | `NO_JUSTIFICATION:Cx` |
| 7 Total | `reported_total` and the recomputed sum are both finite, and `\|reported − Σ scores\| ≤ 0.01` | `TOTAL_MISMATCH` |

### Decision order (`decide`)

All applicable reasons are collected, with no short-circuit, in this fixed order:

1. A's outcome: `EVALUATOR_A_MISSING`, `EVALUATOR_A_FAILED:<kind>` or `EVALUATOR_A_INVALID`.
2. B's outcome: the same three codes for B.
3. `DATA_INCONSISTENT`: a validation was made against a different rubric version than the one passed in.
4. `INJECTION_PRESCAN`, `INJECTION_FLAG_A`, `INJECTION_FLAG_B`. A model's own flag counts even when its output is INVALID, as long as the output parsed.
5. `CRITERION_GAP:Cx`, in rubric order. Needs two VALID outputs.
6. `D_ABOVE_THRESHOLD`. Needs two VALID outputs.

The decision is AUTO_FINALIZED if and only if the list is empty, and only then is `final_score` set.

### Routing order (`route`)

1. **Unsupported:** if the submission is not supported, MANUAL_REVIEW with `UNSUPPORTED` and no score. If a verification result is present anyway, add `DATA_INCONSISTENT`.
2. **Budget:** else, if the budget blocked the job, `BUDGET_CAP`.
3. **No verification:** else, if there is no verification result, `VERIFICATION_MISSING` (fail closed).
4. **Verification reasons:** else, take the verification reasons as they are.
5. **Escalations:** then append the `escalations` (Phase 7 hooks).
6. **Auto-finalization disabled:** then, if the result would be AUTO but `AUTO_FINALIZATION_ENABLED` is false, add `AUTO_FINALIZATION_DISABLED` (DEC-07).

The route is AUTO_FINALIZE only if `decide` returned AUTO_FINALIZED and no reason was added.

## Patterns to mirror

There is no product code yet. These are the conventions set in Phase 0:

| Category | Source | Pattern |
|---|---|---|
| Naming | `CLAUDE.md:133` | `test_tcNN_<what>` for SRS-proving tests; `test_<behaviour>` otherwise |
| Scores | `CLAUDE.md:132` | `Decimal` everywhere, `parse_float=Decimal`, rounding only in `verification/scoring.py` |
| Errors | `backend/pyproject.toml:39` (BLE rule) | No blind `except`. Problems in model output are **returned** as reason codes, never raised. Only programmer errors raise: an invalid `Rubric` at construction, or `gap_limit` out of range. |
| Logging | none | Phase 1 does no logging, because the core is pure. Audit and logging come in Phase 3. |
| Data access | none | No I/O. Inputs and outputs are frozen dataclasses or Pydantic models. |
| Tests | `backend/tests/test_scaffold.py:11`, `backend/pyproject.toml:76-77` | pytest, `-> None`, plain `assert`, `xfail_strict`, warnings as errors, `--import-mode=importlib`. Shared builders go in `tests/support/`. |

## Files to change

| File | Action | Why |
|---|---|---|
| `backend/pyproject.toml` | UPDATE | Add `pydantic>=2.14.4`; enable the `pydantic.mypy` plugin; add `scripts` to mypy and ruff; allow `print` (T201) in `scripts/` only |
| `backend/app/verification/__init__.py`, `models.py`, `reasons.py`, `parsing.py`, `gates.py`, `scoring.py`, `outcomes.py`, `decide.py` | CREATE | The pure core |
| `backend/app/evaluation/__init__.py`, `routing.py` | CREATE | Monotone routing |
| `backend/scripts/demo_threshold.py` | CREATE | Prints the SRS §5.2 decision matrix as the engine computes it |
| `backend/tests/support/builders.py` | CREATE | The sample rubric CAA-HACK-GEN 1.0 (C1 15, C2 20, C3 25, C4 20, C5 10, C6 10); `raw_output(scores, **overrides)`, which writes exact decimal JSON text; evidence IDs such as `F1:p1:s1` |
| `backend/tests/conftest.py` | CREATE | Hypothesis profile: 300 examples, no deadline, derandomized in CI |
| `backend/tests/unit/verification/test_models.py`, `test_parsing.py`, `test_gates.py`, `test_scoring.py`, `test_decide.py`, `test_properties.py` | CREATE | Unit and property tests |
| `backend/tests/unit/evaluation/test_routing.py` | CREATE | Routing table and the monotonicity property |
| `backend/tests/unit/test_demo_threshold.py` | CREATE | The script prints rows 1 to 9 with the expected decisions |
| `docs/TRACEABILITY.md`, `docs/DECISIONS.md`, `CLAUDE.md` | UPDATE | Status set to proven, with test names; DEC-43 to DEC-47; the 100% coverage command |

## Tasks (test first; one green conventional commit each)

### 1.1 Models, reason codes and gate 1 (strict parsing)
- **Red first:**
  - Rubric: totals of 99 and 101 are rejected (the model part of TC-06), as are a zero or negative maximum, duplicate IDs and duplicate names.
  - Parser: malformed JSON, duplicate keys, a boolean or string score, an extra field and a missing field are rejected; `0.30000000000000001` is kept exactly.
- **Then:** `models.py`, `reasons.py`, `parsing.py`.
- **Validate:** `cd backend; uv run pytest tests/unit/verification/test_models.py tests/unit/verification/test_parsing.py`
- **Commit:** `feat(verification): add rubric and output models with strict decimal parsing`

### 1.2 Gates 2 to 7 and `validate_output`
- **Red first:** a named test for each code:
  - `test_tc09_*`: missing criterion, duplicate criterion, score above maximum, total not equal to the sum, malformed JSON
  - `test_tc10_rubric_version_mismatch`
  - `test_tc11_evidence_unresolved`
  - `test_tc12_insufficient_evidence_with_reason_ok`

  Also:
  - no short-circuit: several gates fail at once and all are reported
  - `NOT_EVALUATED` after a schema failure
  - `test_output_not_mutated`: the raw text is kept byte for byte
- **Validate:** `cd backend; uv run pytest tests/unit/verification/test_gates.py`
- **Commit:** `feat(verification): add the seven validation gates`

### 1.3 Scoring
- **Red first:**
  - `test_tc15_final_score`: 82 and 85 give 83.5; 80 and 85 give 82.5.
  - `test_half_up_not_bankers`: a mean of 82.25 gives 82.3; 82.35 gives 82.4.
  - `test_float_trap_85_minus_80`, and 85.01 − 80 gives exactly 5.01.
  - Exact gap values.
- **Validate:** `cd backend; uv run pytest tests/unit/verification/test_scoring.py`
- **Commit:** `feat(verification): add exact scoring, D, criterion gaps and final score`

### 1.4 Decision
- **Red first:**
  - Decision-matrix rows 1 to 8, as `test_matrix_row_N_*`.
  - `test_tc13_auto_finalized`: 82/85, 80/85, 80/84.99, 85/80.
  - `test_tc14_manual_review`: 80/85.01, 78/85.
  - `test_tc16_missing_b`, `test_tc17_both_failed`, `test_tc18_invalid_a_zero_d`.
  - `test_tc19_injection_forces_review` (the decision-level part).
  - `test_tc20_criterion_gap`.
  - The 40% boundary on a 20-mark criterion: 10 and 18 pass; 10 and 19 escalate.
  - `gap_limit` outside (0, 1] is rejected.
  - Reasons come out in the fixed order.
  - `DATA_INCONSISTENT`.
- **Validate:** `cd backend; uv run pytest tests/unit/verification/test_decide.py`
- **Commit:** `feat(verification): add FR-11 decision with ordered reason codes`

### 1.5 Routing
- **Red first:**
  - `test_unsupported_never_scored` (TC-05 routing part; matrix row 9).
  - `BUDGET_CAP` and `VERIFICATION_MISSING`.
  - `test_auto_disabled_by_default_routes_to_review`.
  - An escalation always forces review.
  - Unsupported plus a verification result gives `DATA_INCONSISTENT`.
- **Validate:** `cd backend; uv run pytest tests/unit/evaluation/test_routing.py`
- **Commit:** `feat(evaluation): add monotone escalate-only routing`

### 1.6 Property tests (Hypothesis)
- **Generated inputs:** random valid score vectors on random 100-mark rubrics.
- **Properties:**
  - Swapping A and B never changes the decision, D or the final score.
  - INVALID, failed or missing never gives AUTO.
  - Any injection flag never gives AUTO.
  - D > 5.00 never gives AUTO.
  - AUTO implies `D ≤ 5.00` and every gap within the limit.
  - The final score equals the half-up mean.
  - Routing is monotone: an added escalation or a disabled flag never turns REVIEW into AUTO.
  - `route` gives AUTO only when `decide` gave AUTO.
- **Validate:** `cd backend; uv run pytest tests/unit/verification/test_properties.py`
- **Commit:** `test(verification): add property tests for symmetry and fail-closed routing`

### 1.7 Decision-table demo
- **Action:** `scripts/demo_threshold.py` builds the §5.2 cases on the builders' rubric. For each case it prints SA, SB, D, the condition, the decision and the final score. A test checks the printed decisions.
- **Validate:** `cd backend; uv run python scripts/demo_threshold.py`
- **Commit:** `feat(scripts): add decision-matrix demo`

### 1.8 Reviews and checkpoint
- **Reviews:**
  - `/ecc:python-review`
  - the `silent-failure-hunter` agent on `verification/` and `routing.py`
  - `/ecc:code-review`
  - `/ecc:test-coverage`
- **Findings:** each fix goes in a separate `fix:` commit.
- **Then:** update TRACEABILITY and DECISIONS, and run the CHECKPOINT 1 protocol.

## Test inventory

| Test | Requirement |
|---|---|
| Decision-matrix rows 1 to 8 | SRS §5.2 |
| Matrix row 9 (UNSUPPORTED, no marks) | §5.2, through routing |
| TC-09 to TC-15, TC-17, TC-18, TC-20 | Fully proven at decision level |
| TC-05, TC-16, TC-19 | Decision-level part only. The rest follows in Phases 4, 2, and 2 and 4. |
| TC-06 | Model part only (totals of 99 and 101). The API part follows in Phase 4. |
| D at 4.99, 5.00 and 5.01; gaps of 8.00 and 9.00 on a 20-mark criterion | Boundaries |
| 85.0 − 80.0 and 85.01 − 80.0 | Float trap |
| Half-up rounding at .x5 | BD-02 |
| 8 Hypothesis properties | INV-01 to INV-04, INV-07, INV-11 |

## Validation

```powershell
cd backend; uv run ruff check .; uv run ruff format --check .; uv run mypy
cd backend; uv run pytest --cov --cov-report=term-missing
cd backend; uv run coverage report --include="app/verification/*,app/evaluation/routing.py" --fail-under=100
cd backend; uv run python scripts/demo_threshold.py
```

## Decisions this plan adds (written to `docs/DECISIONS.md` on approval)

| ID | Decision | Why |
|---|---|---|
| DEC-43 | **Every** evidence reference must resolve, not just "at least one" as FR-09 says literally. The SRS risk table says "every evidence reference must resolve". | Any unresolved reference is invented evidence. This is the stricter, safe direction. |
| DEC-44 | D and the gaps are computed only when both outputs are VALID; otherwise they are recorded as "not used". | SRS §5.2 shows "not used". An INVALID total cannot be trusted (TC-18). |
| DEC-45 | Duplicate JSON keys and unknown extra fields make an output INVALID (`SCHEMA_INVALID`). | Letting the last key win would be a silent correction. The Phase 2 strict schema forbids extra properties anyway. |
| DEC-46 | NaN and Infinity are parsed so that gate 4 can report `SCORE_NOT_FINITE`. A non-finite total fails gate 7 as `TOTAL_MISMATCH`. | Precise codes for "finite and within 0 to the maximum". |
| DEC-47 | A model's `suspected_injection` flag counts even when its output is INVALID, provided the output parsed. | The audit trail and the judge see every flag; the result goes to review anyway. |

## Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| A float slips in through a library default | Low | Parsing in Python strict mode only. A test runs the probe cases through `parse_evaluator_output`. |
| The 100% branch target tempts unreachable defensive code | Medium | Every branch must be reachable by a test. Checks that cannot fire are not written; the types make those cases impossible instead. |
| Hypothesis is slow or flaky on Windows | Low | Fixed profile, no deadline, derandomized in CI. |
| Real models add harmless extra fields, which DEC-45 makes INVALID | Medium | Phase 2 sends a strict schema with `additionalProperties: false`, and the gateway probe measures the invalid rate. If the evidence says so, DEC-45 is revisited openly, never silently. |

## Open questions (my defaults in brackets)

1. **Score precision:** should a criterion score with more than 2 decimal places be INVALID? The SRS only says "finite and within range". [**No limit.** Any finite decimal in range is accepted. The prompt asks for at most 2 places, and the invalid rate is measured in Phase 2.]
2. **Evidence (DEC-43):** every reference must resolve, which is stricter than the literal FR-09 wording. [**Yes, every reference.**]
3. **Unknown extra fields (DEC-45):** INVALID or ignored? [**INVALID**, to match the strict schema.]

## Acceptance

- [ ] You approve or modify this plan, and answer questions 1 to 3 or accept the defaults.
- [ ] Tasks 1.1 to 1.8 are complete, each as a green commit.
- [ ] All validation commands pass, with 100% line and branch coverage on `verification/` and `routing.py`.
- [ ] TRACEABILITY is updated, the CHECKPOINT 1 report is posted, then stop.
