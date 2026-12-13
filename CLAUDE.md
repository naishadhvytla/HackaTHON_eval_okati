# CLAUDE.md: Dual Lens

Dual Lens scores each hackathon submission with two independent LLM evaluators from different providers. It checks the two results with fixed deterministic rules and sends every doubtful case to a human judge.

**Sources of truth:**
- `docs/source/SRS.pdf` is the baseline.
- `docs/source/claude_code_build_prompt.md` sets the process.
- `docs/DECISIONS.md` settles the conflicts between sources.
- `docs/plans/phase-0.plan.md` is the approved full-build plan.

## Every phase ends at a checkpoint

**Never start two phases in one go.**

1. **Plan:** start each phase with `/ecc:plan`. Save the approved plan to `docs/plans/phase-N.plan.md`. No code before approval.
2. **Build:** test first with `/ecc:tdd-workflow`: a failing test, minimal code to green, then refactor. One green conventional commit per slice (`feat:`, `fix:`, `test:`, `docs:`, `chore:`).
3. **Checkpoint protocol:**
   1. Run the full suite and `/ecc:verification-loop`, and give the PASS/FAIL summary with coverage.
   2. Update `docs/TRACEABILITY.md`.
   3. Commit, then tag `phase-N-complete`.
   4. Run `/ecc:save-session`.
   5. Report: what was built; tests and coverage; requirements covered; deviations; gaps and risks; questions; the next-phase plan.
   6. **Stop and wait for approval.**
4. **Ask, don't guess,** when a requirement is ambiguous. Put the question in the checkpoint report.

## Non-negotiable invariants (never weaken one to make a test pass)

1. **The 5-mark rule (BR-04, BR-05).**
   - `D = |SA − SB|`, using `decimal.Decimal` on the totals the server recomputes, unrounded.
   - `D <= 5.00` is eligible for auto-finalization, including exactly 5.00. `D > 5.00` (so 5.01) always goes to manual review.
   - Every rubric totals exactly 100 marks.
2. **Fail closed (BR-06).**
   - An evaluator output that failed, timed out, is missing, incomplete or INVALID never auto-finalizes.
   - An UNSUPPORTED submission never gets an AI score.
3. **AUTO_FINALIZED needs all of these (FR-11):**
   - both outputs pass all seven gates
   - no injection flag from the pre-scan or from either evaluator
   - no criterion gap above the limit (`gc > 0.40 × mc` escalates; exactly 40% does not)
   - `D <= 5.00`

   Anything else is MANUAL_REVIEW.
4. **Final score:** `round_half_up((SA + SB) / 2, 1)`, method `MEAN_OF_TWO`, rounded once, at the end. 82 and 85 give 83.5; 80 and 85 give 82.5.
5. **Independence (BR-02, BR-03).**
   - Both evaluators get the byte-identical frozen package: same package hash, rubric version and prompt version.
   - Neither ever sees the other's output.
6. **No score shopping (BR-09).**
   - A valid pair with D > 5.00 is never re-run.
   - Retries cover only network, rate-limit, timeout and gate-1 (parse or schema) failures: 120 s timeout, at most 3 attempts with backoff, every attempt logged.
   - Gates 2 to 7 are never retried (DEC-19).
7. **Outputs are never silently corrected (FR-09).** Raw outputs are stored unchanged. A failing output is INVALID.
8. **Audit (FR-18).**
   - The log is append-only and hash-chained: `hash = SHA-256(previous_hash + canonical_event_json)`.
   - If the audit write fails, the scoring action fails and rolls back, because both are in the same transaction.
   - An admin chain check detects any modified row.
9. **Prompt-injection defence (SEC-11, 7 layers).** Any pre-scan or model injection flag forces manual review, even when the evaluators agree.
10. **Secrets (SEC-05).**
    - The LLM base URL, key and model IDs come only from environment variables.
    - Nothing secret goes in code, logs, the frontend bundle, fixtures or git history.
    - The frontend never calls the LLM gateway.
11. **Code decides, models advise.**
    - No agent frameworks, no tools or functions passed to any model, no browsing, no code execution.
    - No LLM output can finalize a score or loosen a routing decision. Gates and extensions only escalate.
    - No identifiers (names, emails, team or college names) in any prompt (SEC-13).
12. **Student code never runs (SEC-12).**

## Hard rules

- Never skip, xfail or delete a test to get green. Fix builds with `/ecc:build-fix`, not by disabling checks.
- Never use `--no-verify`. Don't push, open PRs or deploy unless the owner asks.
- `.env` is never committed and never written by Claude. `.env.example` lists every variable with no real values.
- No real student PII in git. `gold/` holds only templates; real gold data stays in ignored paths.
- Research before adding a dependency (`/ecc:search-first`). For version-sensitive libraries, read the installed docs first: Next.js from `frontend/node_modules/next/dist/docs/`, plus Supabase, the `openai` SDK and FastAPI.
- `AUTO_FINALIZATION_ENABLED` defaults to `false` until an accepted benchmark run exists.

## Reviews after every slice

| What changed | Review |
|---|---|
| Any change | `/ecc:code-review` |
| Python | `/ecc:python-review` |
| FastAPI | `/ecc:fastapi-review` |
| Frontend | `/ecc:react-review` |
| Migrations | `database-reviewer` agent |
| Auth, uploads, secrets, LLM calls, audit log | `security-reviewer` agent |
| `verification/`, `evaluation/`, `audit/` | `silent-failure-hunter` agent |

## Coverage

- At least 80% overall.
- 100% line and branch coverage on `backend/app/verification/`, `backend/app/evaluation/routing.py` and `backend/app/domain/`.

## Commands (PowerShell, from the repository root)

**Backend** (Python 3.12, managed by uv):

```powershell
cd backend; uv sync
cd backend; uv run ruff check .; uv run ruff format --check .
cd backend; uv run mypy
cd backend; uv run pytest
cd backend; uv run pytest --cov --cov-report=term-missing
```

From Phase 1 on, also check the 100% coverage modules:

```powershell
cd backend; uv run coverage report --include="app/verification/*,app/evaluation/routing.py,app/domain/*" --fail-under=100
```

Print the SRS 5.2 decision matrix as the engine computes it (no key needed):

```powershell
cd backend; uv run python -m scripts.demo_threshold
```

**Frontend** (Node 24.15 or later; Vitest 5 needs it):

```powershell
cd frontend; npm ci
cd frontend; npm run lint; npm run typecheck; npm test; npm run build
```

**Local Postgres** (needs Docker Desktop, from Phase 3):

```powershell
docker compose up -d db
```

## Conventions

- **Windows first.** PowerShell commands; `pathlib` in Python. Scripts are Python or `.ps1`, never bash-only.
- **Docs.** All documentation lives under `docs/`; only `README.md` and `CLAUDE.md` sit at the root.
- **Layout** (DEC-37):
  - `backend/app/{verification,evaluation,domain,package,guard,intake,api,auth,review,audit,reports,extensions,db}`
  - `backend/worker/`, `backend/alembic/`, `backend/tests/{unit,integration,api,security,fixtures}`, `backend/scripts/`
  - `frontend/`, `demo/`, `gold/`
- **Pure core.** `verification/`, `evaluation/routing.py` and `domain/` have no I/O and are typed with `mypy --strict`. mypy is strict on all of `app/` (DEC-40).
- **Scores.** Use `Decimal` and parse JSON with `parse_float=Decimal`. Rounding happens only in `verification/scoring.py` (ADR-0004).
- **Test names.** Tests that prove an SRS test case are named `test_tcNN_<what>`, so `docs/TRACEABILITY.md` can cite them.
