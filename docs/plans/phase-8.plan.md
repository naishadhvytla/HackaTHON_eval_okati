# Phase 8: hardening, operation and delivery

Covered by the owner's approval of all phases. **Nothing is deployed and nothing is pushed without the owner's go-ahead.**

## Slices

| Slice | What | Open since |
|---|---|---|
| 8.1 | `scripts/daily.py`, to run once a day: delete text and files that are due after 180 days (SEC-10), look for stored files that no project knows, check the audit log and store its anchor outside the database | BD-08, DEC-74, DEC-103 |
| 8.2 | Speed, measured and not guessed: pages with the largest hackathon we expect, and the time from start to result (NFR-01, BD-09) | Phase 5 |
| 8.3 | Running it: images for the API, the worker and the website, a `docker compose` that starts everything on one computer, and settings for Render and Vercel with health checks. All tried on this computer only. | |
| 8.4 | Automatic checks for GitHub (tests, types, known vulnerabilities, secrets). They start to work once the owner pushes. | |
| 8.5 | One security pass over everything: SEC-01 to SEC-13, OWASP Top 10, secrets in the whole git history and in the built website, vulnerable packages. Report in `docs/evidence/security/`. | NFR-05 |
| 8.6 | Guides in plain words: for judges, for organizers, for whoever runs it (new key, gateway down, budget reached, restoring a backup); architecture with a diagram; the API; a 10-minute demo script; a form for the usability session (TC-30) | NFR-03, NFR-08 |
| 8.7 | Evidence pack, traceability without open rows except those that need the owner, last checkpoint | |

## Needs the owner

| What | For |
|---|---|
| Gateway address, key and prices in `.env`; its data terms confirmed | the first live run, TC-29, SEC-13 |
| 20 to 30 graded submissions and a few attacks | TC-29, automatic scoring |
| A Supabase project | sign-in, storage and email for real |
| Permission to download the test browsers for Firefox and Safari | NFR-10 |
| Two or three people who try it out for half an hour | TC-30 |
| Accounts at the hosts, and the go-ahead | deployment |
| Whether a new rubric needs a new benchmark (DEC-121) | automatic scoring |
