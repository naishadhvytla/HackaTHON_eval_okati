# Phase 8 reviews

On 19 Dec 2026 `silent-failure-hunter` read the daily clean-up, and `security-reviewer` read the
whole system once more before delivery. Nothing was critical or high. Every finding that a test
can show was seen to fail before it was fixed. The security pass has its own report:
[`docs/evidence/security/report.md`](../evidence/security/report.md).

## Fixed

| Found by | Severity | Finding | Fix |
|---|---|---|---|
| silent-failure | medium | If the database were read wrongly (for example with a login that row security hides rows from), every stored file would look unknown and be deleted. | If more than ten files, and more than half of all, look unknown, nothing is deleted and the job says so (DEC-130). |
| silent-failure | medium | One defect with one submission stopped the deletion of all others, the search for unknown files and the anchor, and the report did not say where. | Each submission and each step reports its own problem; the rest still runs, and the anchor is always written. |
| silent-failure | low | When nothing was due or no file was unknown, the job printed nothing, which looked like success also with a wrong bucket. | It always says how many files it checked and how many a submission names, and "No text is due". |
| security | medium | Every container got the whole `.env`, so the API and the worker saw the owner's database password. | Each container gets only its own settings. |
| security | low | On Render every service got every secret. | Mail and GitHub secrets reach only the worker. |
| own check | low | The very worst job could take 10.6 minutes: GitHub, the largest upload and three attempts that all reach their limit. | Reported as it is in the speed report; such a job ends with a judge. |
| own slip | — | A check of the compose file printed the local database password into the conversation, though not into any file. | Reported to the owner, who may want to change it. |

## Accepted, with reasons

- **The paging of a Supabase listing can miss a file that appears during the listing.** A missed file is kept, not deleted, and the next day sees it.
- **Unknown files are deleted before their audit event is written.** Storage and database cannot share a transaction; if the event fails, the job exits with 3 and says so.
- **The daily job on Render cannot compare with yesterday's anchor.** It prints the anchor to Render's log, outside the database, and checks the chain itself every day.
- **The API receives the gateway key in production**, because the settings check requires it. Separating that would change the start-up rules.
- **Images and tools are named by version, not by digest.** Dependabot proposes updates weekly.
- **The browser tests are not part of the GitHub checks yet.** They need Edge and the whole local system; they are run before a release.
- **The operating-system packages in the base images were not scanned.** The images were built and tried after the checkpoint, with the owner's permission: [`docs/evidence/containers/report.md`](../evidence/containers/report.md).
