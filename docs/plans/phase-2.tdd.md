# TDD evidence: Phase 2, evaluators, prompts and gateway

**Source plan:** [`phase-2.plan.md`](phase-2.plan.md), approved under the standing approval of 13 Dec 2026.
**Workflow:** `/ecc:tdd-workflow`. For each slice, the failing test was written and run before the code. There is one green conventional commit per slice, and the RED runs are recorded here.

## Task report

| Slice | RED evidence | GREEN evidence | Commit |
|---|---|---|---|
| 2.1 Package format and hash | `ModuleNotFoundError: app.package` | 270 passed; golden fixture hash pinned | `014b9c1` |
| 2.2 Prompts, schema, pre-scan | `ModuleNotFoundError` for `app.guard` and `app.evaluation.prompts` | 305 passed | `4774c2c` |
| 2.3 Settings | `ModuleNotFoundError: app.config` | 325 passed | `5c41ed7` |
| 2.4 Adapters and cost | `ModuleNotFoundError: app.evaluation.adapters` | 348 passed; contract tests run against the real SDK through `httpx2.MockTransport` | `75fa3ea` |
| 2.5 Retry loop | `ModuleNotFoundError: app.evaluation.retry` | 368 passed | `24157ce`, then style fix `973dd2a` |
| 2.6 Orchestrator | `ModuleNotFoundError: app.evaluation.orchestrator` | 376 passed; golden hash deliberately regenerated for `PROMPT_VERSION` | `7176570` |
| 2.7 Gateway wiring and scripts | `ImportError: scripts.probe_gateway` | 388 passed | `4fa3c75` |

### Corrections

- **Canonical JSON test.** It checked that `", "` was absent, but that string legitimately appears inside evidence text. The test now compares the output with its own canonical re-serialisation.
- **Slice 2.5 lint error.** It was committed with a lint error because `| tail` hid ruff's exit status. A follow-up commit fixed the error. Every check now runs with `pipefail`.

## Review fixes

Three reviewers ran on Phase 2:

| Reviewer | Verdict |
|---|---|
| `security-reviewer` | Conditional pass |
| `silent-failure-hunter` | "Do not merge" until H1 was fixed |
| `code-reviewer` (including the Python review) | Approve with comments |

All three found the same main defect independently. An unexpected exception escaped the retry loop. The sibling evaluator task was then orphaned, and its attempts were lost.

| Commit | Fix | RED | GREEN |
|---|---|---|---|
| `765ce04` | The key never appears in validation errors (`load_settings`, `ConfigurationError`). Production must run live. Blank IDs and URLs with no host or with embedded credentials are refused. Ambient org and project headers are dropped. Redirects are off. | 12 failed | 401 passed |
| `5bbb136` | Fail closed on unexpected errors. Evaluator runs use a `TaskGroup`. The json_schema fallback is narrowed and remembered. Errors are never chained. Attempt records keep the raw text and error details, and each attempt is logged once. | Collection error, then the new tests failed | 411 passed |
| `030e492` | The pre-scan folds obfuscation: zero-width characters, look-alike letters, combining marks and spaced-out letters. Look-alike markers are neutralised. The unit location must be a single line. | 8 failed | 425 passed |
| `163086d` | A format character away from a bracket, such as a Devanagari zero-width joiner, is kept | Branch not covered | 426 passed, 100% |

New decisions: DEC-56 to DEC-62.

### Deferred, with reasons

- **Client lifecycle and the `MAX_CONCURRENT_EVALUATIONS` semaphore.** These belong to the Phase 3 worker, which owns the long-lived clients.
- **Request bodies.** Each one can be rebuilt from the messages plus the per-attempt mode.
- **Digit-substitution obfuscation such as "1gnore".** This residual risk is documented in DEC-59.

## Coverage

- `uv run pytest --cov`: 426 passed, with 100% line and branch coverage across `app/`.
- The strict report on `app/verification/*` and `app/evaluation/routing.py` passes `--fail-under=100`.

## Known gaps (planned)

- **No live gateway call yet.** `probe_gateway` and `smoke_live` refuse to run until `.env` holds a key.
- **TC-19 file intake.** This comes in Phase 4.
- **Frontend bundle secret scan.** This comes in Phase 5.
