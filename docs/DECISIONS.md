# Decisions

This file records each place where the sources disagree, and each choice a requirement leaves open. **The SRS (`docs/source/SRS.pdf`) is the baseline.**

- Each row has a stable ID, which tests and ADRs cite.
- A changed decision gets a new row that supersedes the old one. Rows are never edited in place.

Sources: SRS, BRD, implementation guide ("Guide"), architecture options ("Options"), build prompt ("Prompt").

## A. Differences found before the build (build prompt section 5)

| ID | Topic | SRS (followed) | Other source | Decision |
|---|---|---|---|---|
| DEC-01 | Final-score rounding | Half-up to **1 decimal** | Guide: 2 decimals | 1 decimal, rounded once at the end (ADR-0004). |
| DEC-02 | Gate 7 total tolerance | Reported total equals the recomputed sum **within 0.01** | Guide: 0.5 | 0.01. |
| DEC-03 | Criterion-gap trigger | `gc > 0.40 × mc` escalates (BD-04) | Not in the BRD or the Guide's decision table | Built. The limit is a setting, and every change to it is audited. Exactly 40% does not escalate. |
| DEC-04 | Gate 5 evidence | References must resolve to evidence-unit IDs in the package, or the criterion is marked `insufficient_evidence` with a reason | Guide: any non-empty evidence string | Evidence-unit IDs. |
| DEC-05 | Quote verifier, advisor, calibration offsets, extra gates | Future enhancements, not core | Confirmed design treats 05, 10 and 11 as core | Build the SRS core first. The extensions come in Phase 7. Each is behind a flag, can only escalate, and is labelled "beyond SRS core". |
| DEC-06 | Gold-set size | **20 to 30** human-graded submissions plus adversarial cases; five acceptance targets | Options: 30 to 60; Prompt: 30 to 50 with MAE and ICC | At least 20, aiming for 30 or more. The five SRS targets decide acceptance. ICC and per-model bias are reported as extras. |
| DEC-07 | Auto-finalization in a live event | Only after the benchmark is accepted | Not stated elsewhere | `AUTO_FINALIZATION_ENABLED=false` until an accepted benchmark run is recorded. Enabling it without one needs an admin exception with a written justification, which is audited. |
| DEC-08 | Stack | Next.js, FastAPI, Supabase (Auth, Postgres, Storage), SMTP; Vercel and Render | Guide: Streamlit and SQLite | SRS stack (ADR-0001). |
| DEC-09 | Model access | Two providers from different companies, structured output | Guide: three vendor SDKs, one key each | One OpenAI-compatible gateway, configured by environment variables. Config refuses two evaluators with the same provider or model (ADR-0003). |
| DEC-10 | Accepted formats | PDF, DOCX, PPTX, Markdown; 10 MB a file; at most 5 files; plus the README and file tree of a public GitHub repo | Guide: ZIP, notebooks, source files | SRS list only. |
| DEC-11 | Cross-critique | Not in the SRS | Prompt: measured experiment | Offline experiment script only. It never touches live routing. |
| DEC-12 | Sandbox | Out of scope (SEC-12) | Options 08 | Not built. A documented extension point only. |

## B. Further differences found in Phase 0 (13 Dec 2026)

| ID | Topic | SRS (followed) | Other source | Decision |
|---|---|---|---|---|
| DEC-13 | Agreed-but-wrong | D ≤ 5 and the AI mean is **more than 10** points from the human score | Guide §17.2: more than 5 | SRS: more than 10. |
| DEC-14 | MAE definition | `\|mean(SA, SB) − human\|` | Guide: MAE per judge | The SRS definition decides acceptance. MAE per evaluator is reported as an extra. |
| DEC-15 | Call timeout | 120 s (BD-06) | Guide: 180 s | 120 s. |
| DEC-16 | Rubric total | Exactly 100, no normalization (BD-03) | Guide: any maximum, normalized to 0–100 | Any rubric that does not total 100 is rejected. There is no normalization code. |
| DEC-17 | Redaction scope | Names, team names, college names, emails and phones (FR-06, SEC-13) | Guide: emails and phones only | SRS scope: the known identifiers we hold for the team, plus email, phone and URL patterns. A name we were never given can slip through; that remaining risk is documented. |
| DEC-18 | SDK internal retries | Not stated | Guide: 2 SDK retries inside each attempt | Off (`max_retries=0`). Our retry loop is the only one, so every attempt is logged (BR-09). |
| DEC-19 | Retrying outputs that parse but fail gates 2 to 7 | BR-09: retries only for network, rate-limit, timeout and schema failures | Guide §14 retries gates V3 to V7 | **No retry.** Transport errors, timeouts, rate limits and gate-1 failures (parse or schema) are retried. An output that fails any of gates 2 to 7 is marked INVALID at once, and the job goes to review. Default accepted at the Phase 0 plan approval. |
| DEC-20 | Gate 5 reason code | Evidence must resolve | Guide: `NO_EVIDENCE` | `EVIDENCE_UNRESOLVED:<criterion>`, plus `EVIDENCE_COUNT:<criterion>` and `INSUFFICIENT_EVIDENCE_NO_REASON:<criterion>`. |
| DEC-21 | Roles | Student, Organizer, Judge, Administrator | Guide: ADMIN, EVALUATOR, VIEWER tokens | SRS roles with Supabase Auth. Roles are stored in our database, not in JWT claims. |
| DEC-22 | Escalation-rate and bias targets | Reported only | Guide: escalation 10–25%, bias within ±2 | Reported. They are not acceptance gates. |
| DEC-23 | Review console | Next.js (Streamlit acceptable for a prototype) | Guide: Streamlit | Next.js. |

## C. Choices made in Phase 0 (defaults accepted at plan approval, 13 Dec 2026)

| ID | Topic | Decision | Why |
|---|---|---|---|
| DEC-24 | UNSUPPORTED submissions | They go to the organizer's review queue. A judge may set a manual score with a justification (method `MANUAL_REVIEW`, never AI), or leave the submission unscored. | FR-05 sends them to human review. Invariant 2 forbids an AI score. |
| DEC-25 | Student feedback after release | Students see the released score and both evaluators' feedback per criterion (strengths and improvements). The feedback is labelled "AI review 1 / AI review 2", without model names or evidence IDs, and shown as escaped plain text. After a manual review, the judge's comment to students is added. Judge-only notes stay hidden. | BD-11: "sanitized criterion feedback, not judge-only notes". |
| DEC-26 | Local infrastructure | Docker Desktop runs a throwaway Postgres 16 for integration tests. A free hosted Supabase dev project provides Auth and Storage, and is also used by Playwright. | Docker was not installed on 13 Dec. Phases 1 and 2 need no database, so Docker is first needed around 18 Dec. |
| DEC-27 | Deadline | The plan targets 7 Jan 2027. Phase 7 is the buffer and is the first to cut. | The work is about 19.5 days, which does not fit a 23 Dec deadline. |
| DEC-28 | Job states | Both calls finish first. Then the results are written, A then B: `PENDING → A_DONE \| A_FAILED → B_DONE \| B_FAILED`. Only when both results are DONE and VALID does the job enter `VERIFIED → AUTO_FINALIZED \| SENT_FOR_REVIEW`; otherwise it goes straight to `SENT_FOR_REVIEW`. `SENT_FOR_REVIEW → FINALIZED` happens when a judge finalizes. `AUTO_FINALIZED` is terminal for the job. | SRS 7.3, made explicit. |
| DEC-29 | Submission states | Draft → Submitted → Under Evaluation → one of Auto-Finalized, Pending Human Review or Unsupported. Then: Auto-Finalized → Released; Pending Human Review → Finalized → Released; Unsupported → Pending Human Review (DEC-24). | SRS 7.3. |
| DEC-30 | Several roles per user | A user can hold several roles, for example Student and Judge. Only an admin grants Judge, Organizer or Administrator. | FR-14(c), "a judge cannot review their own team", only makes sense if a judge can also be on a team. BR-11. |
| DEC-31 | Joining a team | The person who creates a team gets a join code. Team size limits are checked on join and on final submission. | FR-04 does not say how members join. |
| DEC-32 | Hidden DOCX text | Hidden runs (`w:vanish`) become their own evidence units, labelled `hidden`. Comments, headers and footers also become separate units, labelled by source. All of them are pre-scanned and sent to the evaluators as data. | The pre-scan flag already forces review, and the evaluators can flag them too (SEC-11). |
| DEC-33 | Number parsing | Numbers in evaluator JSON are parsed from the raw text straight to `Decimal` (`parse_float=Decimal`). Booleans, NaN and Infinity are rejected as numbers. | The float trap: 85.0 − 80.0 must give exactly 5.00 (ADR-0004). |
| DEC-34 | File-type detection | File types are checked by signature in pure Python: `%PDF-` for PDF, a ZIP with the Office (OOXML) content type for DOCX and PPTX, and UTF-8 without NUL bytes for Markdown. | `python-magic` needs a libmagic DLL on Windows. |
| DEC-35 | Fixed values and settings | The 5.00 threshold is a constant in code (BR-04). The 40% criterion-gap limit, spot-check share, concurrency, timeouts and attempt count are settings, and every change to a setting is audited. | BR-04 is a business rule. BD-04 says the gap limit is configurable. |
| DEC-36 | Extra tables beyond SRS section 9 | `evaluation_packages`, `review_assignments`, `spot_checks`, `notification_outbox`, `benchmark_runs`, `config_changes`. | They hold data the SRS requires but gives no table for: the FR-06 package record, FR-13 spot checks, FR-14 assignments, email, gold-set acceptance and UC-13 config changes. |
| DEC-37 | Repository layout | The build prompt's section 8 layout, with two additions: `backend/app/domain/` for the pure state machines (100% branch coverage, like `verification/`), and `backend/alembic/` at the standard Alembic location. Frontend types are generated from the FastAPI OpenAPI schema (`openapi-typescript`). | The API, worker and review code all need the state machines. Generated types stop the frontend and backend drifting apart. |
| DEC-38 | Job idempotency key | `(submission_id, package_hash, rubric_version, prompt_version)`, plus `UNIQUE(job_id, evaluator)` on evaluations. | NFR-04, TC-08. |
| DEC-39 | Python runtime | Python 3.12, installed and managed by `uv`. | Python is not on PATH on the dev machine. uv 0.12.1 already manages 3.12. |
| DEC-40 | mypy scope | `mypy --strict` covers the whole `backend/app` package, not only `verification/` and `evaluation/`. The only exception is `ignore_missing_imports` for each untyped third-party library. | Stricter than the build prompt asks. Cheaper to keep from day one than to add later. |
| DEC-41 | Frontend test setup | Follows the installed Next.js 16.5 Vitest guide, but uses Vite 8's built-in `resolve.tsconfigPaths` instead of the `vite-tsconfig-paths` plugin. The generated `frontend/README.md` is removed, and no `AGENTS.md` is generated (`--no-agents-md`); `CLAUDE.md` carries the "read `node_modules/next/dist/docs/` first" rule. | One less dependency; the plugin pulls in the deprecated `tsconfck`. Documentation lives under `docs/` only. |
| DEC-42 | Line endings | `.gitattributes` stores text as LF (CRLF only for `.ps1`) and marks PDF, DOCX and PPTX as binary. | Package hashes and recorded fixtures must be byte-identical on Windows and Linux CI. |

## D. Phase 1 decisions (approved with the Phase 1 plan, 13 Dec 2026)

| ID | Topic | Decision | Why |
|---|---|---|---|
| DEC-43 | Evidence resolution | **Every** evidence reference must resolve to an evidence unit in the package. The literal FR-09 wording asks only for "at least one". | The SRS risk table says "every evidence reference must resolve". Any unresolved reference is invented evidence, so the stricter rule is the safe direction. |
| DEC-44 | D and gaps for INVALID pairs | D and the criterion gaps are computed only when both outputs are VALID. Otherwise they are "not used". | SRS §5.2. An INVALID total cannot be trusted (TC-18). |
| DEC-45 | Duplicate keys and extra fields | Duplicate JSON keys and unknown extra fields make an output INVALID (`SCHEMA_INVALID`). | Letting the last duplicate key win would be a silent correction. The Phase 2 strict schema forbids extra properties anyway. |
| DEC-46 | NaN and Infinity | Parsed into `Decimal`, so that gate 4 reports `SCORE_NOT_FINITE`. A non-finite or uncomputable total fails gate 7 as `TOTAL_MISMATCH`. | Gives a precise code for the SRS phrase "finite and within 0 to the maximum". |
| DEC-47 | Model injection flag on an INVALID output | It counts whenever the output parsed. | Every flag reaches the audit trail and the judge. |
| DEC-48 | Exact decimal context | All score arithmetic (sums, D, gaps, the rubric total) runs in a decimal context with 400 digits of precision that **traps** Inexact, Overflow and InvalidOperation instead of rounding. A trapped signal in gate 7 fails the output (`TOTAL_MISMATCH`). Only `final_score` rounds, once, half-up. Score precision is otherwise unlimited (Phase 1 question 1). | Python's default decimal context silently rounds to 28 significant digits. That could turn a D just above 5.00 into exactly 5.00. Trapping makes any precision loss fail closed. |

## E. Decisions from the Phase 1 reviews (13 Dec 2026)

These came from the `python-reviewer`, `silent-failure-hunter` and `code-reviewer` passes. Each one makes the engine stricter or makes it fail closed.

| ID | Topic | Decision | Why |
|---|---|---|---|
| DEC-49 | Criterion-gap limit range | The limit must satisfy `0 < limit < 1`. The approved plan allowed values up to and including 1. | A limit of 1 would switch the rule off, because no gap can exceed the criterion maximum. A setting must never be able to disable an SRS rule. |
| DEC-50 | What counts as text | A justification or `insufficient_evidence` reason must contain at least one visible letter or digit, in any script. Punctuation alone (such as `"."`), whitespace, format characters, combining marks and the Hangul fillers U+115F, U+1160, U+3164 and U+FFA0 do not count. | FR-09 asks for a "non-empty justification". A text that shows nothing is empty for the judge. |
| DEC-51 | Repeated evidence references | Repeating the same reference within one criterion makes the output INVALID (`EVIDENCE_COUNT`). | One evidence unit cannot count as three. Removing the duplicates would be a silent correction. |
| DEC-52 | Arithmetic that cannot be exact across two outputs | If D, a gap or the mean cannot be computed exactly (for example a score with 398 decimal places), the decision is MANUAL_REVIEW with `ARITHMETIC_NOT_EXACT` and no comparison. `decide` never raises for model output. | Each output's own total can fit in 400 digits while their difference does not. This keeps score precision unlimited (Phase 1 question 1), and the engine still fails closed instead of crashing the worker. |
| DEC-53 | Rubric identity | A validation holds the full rubric it was checked against. `decide` compares the whole rubric, not only the version string. A different rubric with the same version string is `DATA_INCONSISTENT`. | It protects Phase 3, where rubrics are reloaded from the database. Without it, a mismatch would surface as a `KeyError` or as gaps computed against the wrong maximums. |
| DEC-54 | Routing inputs | The routing flags must be real `bool` values; anything else raises `TypeError`. A budget-blocked job that nevertheless has a verification result is `DATA_INCONSISTENT`, as an unsupported one already was. The plan named only the unsupported case. | An unparsed config string such as `"false"` is truthy and would turn auto-finalization on. A blocked job should never have been evaluated. |
| DEC-55 | Model text in error details | JSON keys chosen by the model appear in gate-1 details only if they are short plain tokens (`[A-Za-z0-9_]{1,40}`). Any other key is shown as `<key>`. Values are never echoed. | Keys are untrusted text. Newlines, megabyte-long keys or injected text must not reach the audit record or the judge screen. |

Note on DEC-33: its clause "NaN and Infinity are rejected as numbers" is superseded by DEC-46. NaN and Infinity are parsed into `Decimal` so that gate 4 can name them (`SCORE_NOT_FINITE`), and the output is INVALID either way. Booleans are still rejected as numbers.

## F. Phase 2 decisions (evaluators, prompts, gateway; 13–14 Dec 2026)

| ID | Topic | Decision | Why |
|---|---|---|---|
| DEC-56 | json_schema fallback | In `auto` mode, an evaluator falls back to `json_object` only after a 400 or 422 whose message mentions `response_format`, `json_schema` or structured output, and then keeps using `json_object`. Any other 400, such as a context-length error, is a CLIENT_ERROR. The two evaluators' messages are always byte-identical (TC-07). Their `response_format` can differ only when one provider rejects json_schema, and that is recorded on every attempt. | A request bug must not hide behind a weaker mode. Trying json_schema again on every call would waste time and tokens. |
| DEC-57 | Settings safety | Settings are loaded only through `load_settings()`, which raises `ConfigurationError` naming fields and problems, never input values. Errors hide their input. Production must run in live mode. Blank model or provider names are refused, and model IDs are compared case-insensitively. `LLM_BASE_URL` needs a host name and must not contain credentials. The client turns off redirects and never sends the `OPENAI_ORG_ID` or `OPENAI_PROJECT_ID` headers. | SEC-05. Pydantic keeps the raw input, including the key, in `errors()`. Environment variables meant for one service should not reach a third-party gateway. |
| DEC-58 | Unexpected evaluator errors | Any exception from an adapter, other than cancellation, is recorded as a PROVIDER_ERROR attempt and retried within the attempt limit. Errors are raised with no chained SDK exception. Both evaluators run in an `asyncio.TaskGroup`, so a cancelled run cannot leave the other one orphaned. | Fail closed. Every job reaches a decision, and every attempt is recorded. A chained exception could expose the request's Authorization header. |
| DEC-59 | Injection pre-scan folding | Text is folded before phrase matching, then both variants are scanned:<br>1. NFKD normalisation; combining marks dropped.<br>2. Format characters dropped, and separately replaced by spaces.<br>3. Control characters replaced by spaces; casefold.<br>4. Cyrillic and Greek look-alikes folded to Latin.<br>5. Spaced-out letters joined.<br><br>Residual risk: digit substitutions such as "1gnore" are not folded. | Obfuscated phrases ("ig\u200bnore", a Cyrillic "о", "i g n o r e") must still be flagged. A false positive costs one review, never a wrong score. |
| DEC-60 | Attempt records and logging | Every attempt records its raw output (gate-1 failures included), error detail, finish reason, fallback detail, latency, tokens, reported model and mode. One structured log line is written per attempt, with no prompt or output text. | Invariant 7: raw outputs are kept unchanged. FR-18: every attempt is accounted for. Logs never carry student evidence. |
| DEC-61 | Cost | The cost of a call is the requested model's configured price times its token counts. An unknown price or missing token count gives "no estimate" (None), never zero. The Phase 3 budget cap treats "no estimate" as unable to estimate, and fails closed. | Treating an unknown cost as zero would let jobs bypass the budget cap (BD-14). |
| DEC-62 | Empty responses | A response with no choices is a PROVIDER_ERROR, which is retried. A choice with no content, such as a refusal, becomes empty text and fails gate 1. Its finish reason is recorded. | An empty choices list points to a provider fault. A refusal is a model output and is judged like any other output. |
