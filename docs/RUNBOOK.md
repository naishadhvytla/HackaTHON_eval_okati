# Runbook: running Dual Lens

For whoever keeps Dual Lens running. Commands are for PowerShell, from the repository root. Every
setting is described in [`.env.example`](../.env.example).

## The parts

| Part | Started with | Healthy when |
|---|---|---|
| Database (Postgres 16) | `docker compose up -d db`, or Supabase | `docker compose ps` shows "healthy" |
| API | `cd backend; uv run python -m app.api` | `/health` answers 200; `/ready` answers 200 when it reaches the database |
| Worker | `cd backend; uv run python -m worker` | its log shows `worker started` and, for each job, its result |
| Website | `cd frontend; npm run build; npm start` | the start page loads |
| Daily clean-up | once a day: `cd backend; uv run python -m scripts.daily --anchors D:\safe\anchors.txt` | exit code 0 |

All of them at once, on one computer, in containers: `docker compose --profile app up -d --build`
(needs `APP_DB_PASSWORD` in `.env`, and the gateway settings for the worker). Hosting settings
are in [`render.yaml`](../render.yaml) and [`frontend/vercel.json`](../frontend/vercel.json).

## Before the first hackathon

1. Migrate as the owner, then make the application's limited login:
   `cd backend; uv run alembic upgrade head`, then `cd backend; uv run python -m scripts.create_login`.
   The API and the worker use only that login. In production the worker refuses a stronger one.
2. Make the first administrator: `cd backend; uv run python -m scripts.bootstrap_admin person@example.org`.
3. Check the gateway's data terms before any real student work is sent (SEC-13).
4. Automatic scores stay off (`AUTO_FINALIZATION_ENABLED=false`) until a benchmark run of these
   exact models and this prompt is accepted. See [`gold/README.md`](../gold/README.md).

## Every day

The daily clean-up (DEC-130) checks the audit log, deletes text and files whose 180 days are over,
deletes files that no project names, and adds the newest anchor to the anchors file.

| Exit code | Meaning | What to do |
|---|---|---|
| 0 | All done | Nothing |
| 1 | The audit log was changed, or the anchors file is damaged | Stop. Nothing was deleted. See "The audit check fails" |
| 2 | A setting is missing | Compare `.env` with `.env.example` |
| 3 | Something could not be done; the rest was done | Read the lines it printed. It tries again the next day |

Keep the anchors file away from the database: another disk, or a copy in another place. On
Render the daily job prints the anchor to its log instead.

## When something goes wrong

### The AI gateway is down or slow

Nothing to do at once. Each call has 120 s and at most 3 attempts. After that the project goes to
a judge with the reason "evaluator failed". It is never evaluated a second time (BR-09), so
judges decide those projects. If the gateway is down for long, stop the worker
(`Ctrl+C`, or stop the container) until it is back; waiting jobs keep their place.

### A new key for the gateway

1. Put the new key in `LLM_API_KEY` (in `.env`, or in the host's settings).
2. Restart the worker. The API and the website do not use the key.
3. Remove the old key at the gateway.

The key never goes into git, a log, or the website.

### A new model, or a new prompt

Change `EVALUATOR_A_MODEL` / `EVALUATOR_B_MODEL` (two different providers) and their prices in
`MODEL_PRICES_JSON`, then restart the worker. An accepted benchmark is only valid for the models
and prompt it measured: automatic scores stop until a new run is accepted (DEC-121). Until then
judges decide every project.

### The budget of a hackathon is reached

Before each job the worker checks the organizer's budget. If the job could go over it, nothing is
sent, and the project goes to a judge with the reason `BUDGET_CAP`. Raising the budget only helps
the projects that have not been tried yet: a project is never evaluated twice.

### Uploads or file links fail

The API answers with a "storage" error. Check `SUPABASE_URL`, `SUPABASE_SECRET_KEY` (starts with
`sb_secret_`) and that the bucket `SUPABASE_STORAGE_BUCKET` exists and is private. On one computer,
check that `STORAGE_DIR` exists.

### The audit check fails

`cd backend; uv run python -m scripts.audit_check --anchor <the last anchor you kept>` names the
first changed row. Exit code 1 means the log does not match: someone changed or removed history.

1. Do not delete or "repair" anything. Keep the database as it is.
2. Tell the administrators and the organizers. Results that were released stay valid only if
   their events come before the changed row.
3. Restore from a backup made before the changed row (next section), and check it again with an
   anchor from before that day.

### Restoring a backup

- **Supabase:** restore in the project's dashboard (Database, Backups), to a time before the
  problem.
- **One computer:** `docker compose exec db pg_dump -U dual_lens -Fc dual_lens > backup.dump`
  makes a backup; `pg_restore --clean --if-exists -d dual_lens backup.dump` restores it.

After a restore, run the audit check with the last anchor from **before** the backup. It must
answer "Audit chain OK". Whatever happened after the backup is missing, also evaluations. Tell
those teams. The organizers and an administrator decide whether a judge scores those projects or
they are evaluated anew, and write down why: it is the one case in which a project could be
evaluated a second time (BR-09).

### A password of the database must change

The application's login: `cd backend; uv run python -m scripts.create_login` with the new
`APP_DB_PASSWORD`, then the new value in `DATABASE_URL`, then restart the API, the worker and the
daily job.

## Speed

`cd backend; uv run python -m scripts.measure_speed` measures pages and jobs with a hackathon of
300 projects on its own database ([`docs/evidence/speed/report.md`](evidence/speed/report.md)).
Many projects finish sooner with more jobs at once: raise `MAX_CONCURRENT_EVALUATIONS` as far as
the gateway's rate limits allow, and restart the worker.
