# API reference

Generated from the API by `cd backend; uv run python -m scripts.export_openapi`; do not
edit it by hand. The full description, with every field, is
[`frontend/openapi.json`](../frontend/openapi.json). While the API runs in development,
`/docs` shows the same interactively.

A signed-in call carries `Authorization: Bearer <token from Supabase sign-in>`. Errors
always have the same shape: `{"error": {"code", "message", "fields", "request_id"}}`.

## Account

| Method | Path | Signed in | What it does |
|---|---|---|---|
| `GET` | `/account` | yes | **Show** |
| `POST` | `/account` | yes | **Register**. Make a Student account for the person who signed in. 200 if there is one already. |
| `PUT` | `/account` | yes | **Change** |
| `POST` | `/account/sign-in` | yes | **Sign In**. The web page calls this once after each sign-in. |

## Admin

| Method | Path | Signed in | What it does |
|---|---|---|---|
| `GET` | `/admin/audit` | yes | **Audit**. Newest first. |
| `POST` | `/admin/audit/check` | yes | **Check**. Reads the whole log. A changed, removed or reordered row breaks the chain (TC-26). |
| `GET` | `/admin/benchmarks` | yes | **Benchmarks** |
| `POST` | `/admin/benchmarks/{run_id}/approval` | yes | **Approve**. After this, automatic finalization can be switched on in the settings. |
| `GET` | `/admin/settings` | yes | **Settings** |
| `PUT` | `/admin/settings/{key}` | yes | **Change**. It counts from the next evaluation on. |
| `POST` | `/admin/users/search` | yes | **Search** |
| `DELETE` | `/admin/users/{user_id}` | yes | **Delete User**. It cannot be undone. The login at Supabase has to be deleted there. |
| `PUT` | `/admin/users/{user_id}/roles/{role}` | yes | **Grant Role** |
| `DELETE` | `/admin/users/{user_id}/roles/{role}` | yes | **Revoke Role** |

## Evaluations

| Method | Path | Signed in | What it does |
|---|---|---|---|
| `POST` | `/hackathons/{hackathon_id}/evaluations` | yes | **Start**. The worker does the rest. Starting a project again changes nothing (TC-08). A large hackathon needs several requests: repeat this one until nothing remains. |
| `GET` | `/hackathons/{hackathon_id}/submissions` | yes | **Follow** |

## Hackathons

| Method | Path | Signed in | What it does |
|---|---|---|---|
| `GET` | `/hackathons` | yes | **Browse**. The open ones and those one takes part in, or with ``owned`` the ones one organizes. With ``every``, an administrator also finds those that are closed (FR-17). |
| `POST` | `/hackathons` | yes | **Create**. It starts as a draft, which nobody else sees. |
| `GET` | `/hackathons/{hackathon_id}` | yes | **Show** |
| `PUT` | `/hackathons/{hackathon_id}` | yes | **Edit** |
| `POST` | `/hackathons/{hackathon_id}/close` | yes | **Close**. Close the submissions for good, even before the deadline. The web page asks first. |
| `POST` | `/hackathons/{hackathon_id}/publish` | yes | **Publish** |

## Health

| Method | Path | Signed in | What it does |
|---|---|---|---|
| `GET` | `/health` | no | **Health**. The process answers. The host restarts it if not, so this does not ask the database. |
| `GET` | `/ready` | no | **Ready**. The database answers too. Otherwise the answer is 503. |

## Reports

| Method | Path | Signed in | What it does |
|---|---|---|---|
| `GET` | `/hackathons/{hackathon_id}/report` | yes | **Report** |
| `GET` | `/hackathons/{hackathon_id}/report.csv` | yes | **Export**. One line for each submission. It leaves the system with names and scores, so the audit log says who has taken it. |

## Results

| Method | Path | Signed in | What it does |
|---|---|---|---|
| `POST` | `/hackathons/{hackathon_id}/complete` | yes | **Complete**. Once every result is released. Scores can still be corrected. |
| `POST` | `/hackathons/{hackathon_id}/release` | yes | **Release**. The teams see their results from now on and get an email. It cannot be taken back. |
| `POST` | `/hackathons/{hackathon_id}/spot-check` | yes | **Draw**. Choose the results for the spot check. It happens once, and then nothing more can start. |
| `POST` | `/submissions/{submission_id}/corrections` | yes | **Correct**. For the organizer and administrators. Earlier scores and the AI outputs stay as they are. |
| `GET` | `/submissions/{submission_id}/result` | yes | **Result**. For the team only, and only after the release (TC-24). |

## Reviews

| Method | Path | Signed in | What it does |
|---|---|---|---|
| `GET` | `/hackathons/{hackathon_id}/judges` | yes | **Judges** |
| `GET` | `/reviews` | yes | **Queue** |
| `GET` | `/reviews/{job_id}` | yes | **Compare**. Both evaluations side by side, for the assigned judge, the organizer and administrators. |
| `POST` | `/reviews/{job_id}/decision` | yes | **Decide**. It can be made once. Later only a correction changes the score (FR-15). |
| `POST` | `/reviews/{job_id}/spot-check` | yes | **Answer Spot Check** |
| `PUT` | `/submissions/{submission_id}/judge` | yes | **Assign**. Assign a judge, or replace one who has not answered yet. The judge gets an email. |

## Rubrics

| Method | Path | Signed in | What it does |
|---|---|---|---|
| `GET` | `/hackathons/{hackathon_id}/rubrics` | yes | **Versions**. Newest first. Only the organizer sees a draft. |
| `PUT` | `/hackathons/{hackathon_id}/rubrics/draft` | yes | **Save Draft**. Replace the draft, or begin the next version if there is none. |
| `POST` | `/hackathons/{hackathon_id}/rubrics/{rubric_id}/approve` | yes | **Approve**. It can never change again. The version approved before is superseded. |

## Submissions

| Method | Path | Signed in | What it does |
|---|---|---|---|
| `GET` | `/submissions/{submission_id}` | yes | **Show**. For the team, the organizer, and judges who have to review it. |
| `PUT` | `/submissions/{submission_id}` | yes | **Save** |
| `POST` | `/submissions/{submission_id}/files` | yes | **Upload**. The database is not kept waiting while the file travels. So the draft is checked before, and again when the file is recorded. |
| `DELETE` | `/submissions/{submission_id}/files/{file_id}` | yes | **Remove**. If the storage does not work, the file stays and the student can try again. That is why the database waits for the storage here. |
| `GET` | `/submissions/{submission_id}/files/{file_id}/link` | yes | **Link**. It works for a few minutes, and for anyone who has it. |
| `POST` | `/submissions/{submission_id}/submit` | yes | **Submit**. Nothing can be changed afterwards. |

## Teams

| Method | Path | Signed in | What it does |
|---|---|---|---|
| `GET` | `/hackathons/{hackathon_id}/team` | yes | **Show**. The own team in this hackathon, or null. |
| `POST` | `/hackathons/{hackathon_id}/team` | yes | **Form** |
| `DELETE` | `/hackathons/{hackathon_id}/team/me` | yes | **Leave**. The last one to leave also deletes the team. |
| `POST` | `/teams/join` | yes | **Join**. Spaces, dashes and small letters in the code do not matter. |
