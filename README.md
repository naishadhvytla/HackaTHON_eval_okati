# Dual Lens: Hackathon Evaluation Engine

Dual Lens scores each hackathon submission with **two independent LLM evaluators from different providers**. Both read the same frozen, hashed evidence package. Fixed deterministic rules check their outputs.

- A result is auto-finalized only when both outputs are valid, nothing is flagged, no single criterion differs too much, and the two totals are within **5.00 marks** of each other.
- Every other case goes to a human judge.

**Status:** all phases built (0 to 8). The system can be tried without any key. What it still needs comes from its owner: the gateway key, a gold set for the benchmark, a Supabase project, a usability session and the hosting. See [`docs/PLAN.md`](docs/PLAN.md) and the [evidence pack](docs/evidence/README.md).

## Prerequisites (Windows)

| Tool | Version | Notes |
|---|---|---|
| [uv](https://docs.astral.sh/uv/) | 0.12 or later | Installs and manages Python 3.12 for the backend |
| Node.js | 24.15 or later | For the Next.js frontend (Vitest 5 and jsdom 31 need it) |
| Git | any recent | |
| Docker Desktop | any recent | For the local Postgres |

## Setup (PowerShell)

1. **Copy the environment template.** Then fill in your own values. Never commit `.env`.

   ```powershell
   Copy-Item .env.example .env
   ```

2. **Backend:**

   ```powershell
   cd backend; uv sync; uv run pytest
   ```

3. **Frontend:**

   ```powershell
   cd frontend; npm ci; npm test
   ```

Tests and demo mode use recorded evaluator outputs, so they need no API key.

## Look around without any account

This starts the whole system on your computer, with scripted evaluators instead of the AI services and a stand-in for Supabase. It needs Docker Desktop and `POSTGRES_PASSWORD` in `.env`. Everything starts empty each time.

```powershell
docker compose up -d db
```

```powershell
cd backend; uv run python -m e2e.stack
```

In a second terminal:

```powershell
cd frontend; npm run demo
```

Then open http://localhost:3000 and sign in with one of the accounts that the first terminal shows. The browser tests do the same by themselves, on other ports and in Microsoft Edge: `cd frontend; npm run e2e`.
 The title of a project chooses what happens to it: `D=5.00`, `D=5.01`, `timeout`, `invalid` or `injection`.

For a presentation, nine prepared projects can be there from the start: see [`demo/README.md`](demo/README.md). How good the evaluators are is measured with [`gold/README.md`](gold/README.md).

## Database and worker

1. **Start Postgres.** Set `POSTGRES_PASSWORD` in `.env` first.

   ```powershell
   docker compose up -d db
   ```

2. **Run every test, including the database tests.** They rebuild a separate database, `dual_lens_test`, and never touch any other.

   ```powershell
   cd backend; uv run pytest -m "integration or not integration"
   ```

3. **Create the tables.** Migrations run as the database owner.

   ```powershell
   $env:DATABASE_URL = "postgresql+asyncpg://dual_lens:YOUR_PASSWORD@127.0.0.1:5432/dual_lens"
   ```

   ```powershell
   cd backend; uv run alembic upgrade head
   ```

4. **Create a login for the application.** The migration creates the role `dual_lens_app`, which cannot change history. In production the worker refuses any stronger login. Put a password of at least 16 letters, digits, `-` or `_` into `APP_DB_PASSWORD` in `.env`, then run this as the owner (with the `DATABASE_URL` from step 3). It can run again to change the password.

   ```powershell
   cd backend; uv run python -m scripts.create_login
   ```

   Then put that login into `DATABASE_URL` in `.env`: `postgresql+asyncpg://dual_lens_login:THE_PASSWORD@127.0.0.1:5432/dual_lens`.

5. **Run the worker.** It calls the real evaluators, so it needs `EVALUATOR_MODE=live` and the gateway settings. It also needs `STORAGE_DIR`, the private folder for uploaded files. For example, create `.storage` in this project and put its full path in `.env`.

   ```powershell
   cd backend; uv run python -m worker
   ```

6. **Run the API.** It needs `DATABASE_URL` and `STORAGE_DIR`, and listens on http://127.0.0.1:8000. `/health` shows that it runs, and `/ready` that it reaches the database.

   ```powershell
   cd backend; uv run python -m app.api
   ```

7. **Let people sign in.** In the Supabase project, switch to asymmetric JWT signing keys and keep "Confirm email" on. Put the project's address in `SUPABASE_URL`.

8. **Make the first administrator.** The person registers on the web page first. The first command shows who it is and their ID. Check it with them, then run the second one.

   ```powershell
   cd backend; uv run python -m scripts.bootstrap_admin person@example.org
   ```

   ```powershell
   cd backend; uv run python -m scripts.bootstrap_admin person@example.org THE_ID
   ```

9. **Check the audit log.** Keep the anchor it prints somewhere else, and pass it to a later check with `--anchor`.

   ```powershell
   cd backend; uv run python -m scripts.audit_check
   ```

## Repository layout

```
backend/    FastAPI app, verification engine, evaluators, worker, tests, scripts
frontend/   Next.js app (student, organizer, judge, admin)
             npm run api:types after a change of the API (see scripts/export_openapi.py)
demo/       synthetic demo pack (Phase 6)
gold/       gold-set templates only; real graded data is never committed
docs/       plan, traceability, decisions, ADRs, source documents
```

## Documentation

- [`docs/PLAN.md`](docs/PLAN.md): phases and dates
- [`docs/TRACEABILITY.md`](docs/TRACEABILITY.md): requirement, module and test for each item
- [`docs/DECISIONS.md`](docs/DECISIONS.md): source conflicts and design choices
- [`docs/adr/`](docs/adr/README.md): architecture decision records
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md): the parts and how a score comes about
- [`docs/RUNBOOK.md`](docs/RUNBOOK.md): running it, and what to do when something goes wrong
- [`docs/API.md`](docs/API.md): every operation of the API
- [`docs/guides/organizers.md`](docs/guides/organizers.md) and [`docs/guides/judges.md`](docs/guides/judges.md): for the people who use it
- [`docs/DEMO.md`](docs/DEMO.md): a 10-minute demo
- [`CLAUDE.md`](CLAUDE.md): rules for the AI-assisted build
