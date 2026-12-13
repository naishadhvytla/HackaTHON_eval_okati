# ADR-0004: `Decimal` scoring, D from unrounded totals, half-up rounding once

**Date**: 2026-12-13
**Status**: accepted
**Deciders**: project owner (BRD and build prompt section 3), Claude Code (Phase 0)

## Context

**The rules.** The 5-mark rule (BR-04, BR-05) is exact: `D <= 5.00` is eligible for auto-finalization, including exactly 5.00, and 5.01 is not. The final score is `round_half_up((SA + SB) / 2, 1)`, rounded once (FR-12, BD-01, BD-02, DEC-01).

**Why floats fail.** Binary floats cannot represent most decimal fractions, so the boundary can land on the wrong side. Python's `round()` uses banker's rounding: `round(82.25, 1)` gives `82.2`, where half-up gives 82.3. JSON parsed with defaults turns `85.01` into a float before our code sees it.

## Decision

**Arithmetic:**
- All score arithmetic uses `decimal.Decimal`.
- Evaluator JSON is parsed with `json.loads(raw, parse_float=Decimal, parse_int=Decimal)`. Booleans, NaN and Infinity are rejected as scores (DEC-33).

**Scores and D:**
- SA and SB are recomputed on the server as the sum of the criterion scores. The total the model reports is checked by gate 7, within 0.01 (DEC-02), but never used as the score.
- `D = abs(SA - SB)` is computed without rounding. It is compared with the constant `Decimal("5.00")` using `<=`.

**Final score:** `((SA + SB) / 2).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)`, in one place only (`verification/scoring.py`).

**Storage:** Postgres `NUMERIC` columns keep the full precision. The API sends scores as strings, so the JSON layer never turns them into floats.

## Alternatives considered

### Floats with an epsilon on the threshold
- **Pros**: simpler types.
- **Cons**: the epsilon is a hidden tolerance that moves the business rule; still banker's rounding.
- **Why not**: it breaks invariant 1 at the edges, the exact cases TC-13 and TC-14 test.

### Integer tenths or hundredths
- **Pros**: exact and fast.
- **Cons**: evaluators may return more than 2 decimals (80/84.99 is a test case); a lossy step happens at parse time.
- **Why not**: `Decimal` is exact at any precision with no scaling code.

## Consequences

### Positive
- Boundary behaviour is exact and provable. Hypothesis tests run over random `Decimal` inputs.
- One rounding function, so there is no drift between the API, reports and CSV.

### Negative
- `Decimal` must be carried end to end, through the API serializers and the frontend display, as strings.

### Risks
- **A float can slip in through a library default, such as a Pydantic coercion or a JSON encoder.** Mitigation: Pydantic models declare `Decimal` with strict mode; a test feeds the float-trap cases through the full parse path.
