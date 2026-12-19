# Architecture

Dual Lens has three running parts and one database. The rules that decide a score are plain code
without any input or output of their own, so they can be tested completely (ADR-0001, DEC-37).

```mermaid
flowchart LR
  subgraph People
    S[Student]
    O[Organizer]
    J[Judge]
    A[Administrator]
  end
  W[Website<br/>Next.js]
  API[API<br/>FastAPI]
  WK[Worker]
  D[(Postgres<br/>tables, job queue,<br/>audit log)]
  ST[(Private file storage)]
  AU[Supabase sign-in]
  GW[AI gateway<br/>evaluator A and B]
  GH[GitHub<br/>public README and file tree]
  DY[Daily clean-up]

  S & O & J & A --> W
  W -- "token from sign-in" --> API
  W --> AU
  API --> D
  API --> ST
  WK --> D
  WK --> ST
  WK --> GH
  WK -- "same frozen package, twice" --> GW
  DY --> D
  DY --> ST
```

The website never calls the AI gateway, and never sees a secret (SEC-05).

## One submission, from start to score

1. **Intake** (`app/intake`): files are checked by type and content, stored privately, and read
   into text. A public GitHub repository adds its README and file tree. Code is never run (SEC-12).
2. **Package** (`app/package`): the evidence becomes numbered pieces with names and emails removed
   (SEC-13), frozen and hashed. Both evaluators get exactly these bytes (BR-02).
3. **Guard** (`app/guard`): a scan for text that tries to influence the AI. A hit sends the
   project to a judge whatever the evaluators say (SEC-11).
4. **Evaluation** (`app/evaluation`): the worker asks both evaluators at the same time. Neither
   sees the other. Only network, time-out and unreadable answers are tried again, three times at
   most (BR-09).
5. **Verification** (`app/verification`): seven gates check each answer without correcting it.
   The totals are recomputed as exact decimals.
6. **Routing** (`app/evaluation/routing.py`): auto-finalized only if both answers pass all gates,
   nothing is flagged, no criterion differs by more than 40% of its marks, and the totals are at
   most 5.00 apart; the score is `round_half_up((SA + SB) / 2, 1)`. Everything else goes to a
   judge. Extensions can only add reasons (DEC-125).
7. **Storing** (`app/db`, `app/audit`): the result and its audit event are written in one
   transaction. The audit log is a hash chain that nobody can change unnoticed (FR-18).

## Where things are

| Folder | What |
|---|---|
| `backend/app/verification`, `app/domain`, `app/evaluation/routing.py` | The rules; pure, 100% tested |
| `backend/app/evaluation` | Evaluators, prompts, the gateway, retries, budget |
| `backend/app/intake`, `app/package`, `app/guard` | Files, evidence, the injection scan |
| `backend/app/api`, `app/auth`, `app/review` | The API, sign-in, judges, release, corrections |
| `backend/app/db`, `backend/alembic` | Tables, row-level security, the job queue |
| `backend/app/audit` | The hash-chained log |
| `backend/app/reports`, `app/extensions` | Reports, the benchmark, extensions |
| `backend/worker` | Takes jobs from the queue, one at a time per slot |
| `backend/scripts` | Commands for operators: daily clean-up, audit check, benchmark, speed |
| `frontend/src` | Pages for the four roles |

## Decisions

The reasons behind each choice are in [`docs/adr/`](adr/README.md) and
[`DECISIONS.md`](DECISIONS.md). How each part runs: [`RUNBOOK.md`](RUNBOOK.md).
