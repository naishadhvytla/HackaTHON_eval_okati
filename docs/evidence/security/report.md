# Security pass before delivery (NFR-05, SEC-01 to SEC-13)

19 Dec 2026. One reading of the whole system by `security-reviewer`, against SEC-01 to SEC-13
and the OWASP Top 10, plus scans of the git history, the built website and the packages. Earlier
phases each had their own reviews ([`docs/plans/`](../../plans/), `phase-*.review.md`).

**Result: no critical and no high finding.** Two medium findings are fixed; the rest are fixed or
accepted below, with reasons.

## Scans

| What | How | Result |
|---|---|---|
| Secrets in the whole git history (93 commits) | Patterns for keys of OpenAI, Supabase (`sb_secret_`), AWS, GitHub, Slack, private keys and signed tokens over `git log --all -p` | None |
| Real settings in git | Every non-empty value of the local `.env` searched in the whole history | None of the secret values; only defaults such as "development" and the model names of `.env.example` |
| `.env` ever committed | File names in the whole history | Never; only `.env.example` |
| Secrets in the built website | The same values and the words `LLM_API_KEY`, `LLM_BASE_URL`, `sb_secret_`, `SUPABASE_SECRET`, `chat/completions`, `api.openai.com` in all 42 JavaScript files of the build | None; the website never calls the AI gateway |
| Model names in code | `git grep` | Only in `.env.example`, tests and the source brief; the code reads them from the environment |
| Known vulnerabilities, website | `npm audit` | 0 |
| Known vulnerabilities, backend | All 62 locked packages and versions asked at [osv.dev](https://osv.dev) | 0 |

From now on the GitHub checks repeat the scans on every push: gitleaks over the whole history,
`pip-audit`, `npm audit` and, for pull requests, a review of new dependencies.

## Requirements

| Item | Status | Where |
|---|---|---|
| SEC-01 Sign-in | Met; relies on Supabase settings | Only asymmetric tokens, audience, issuer, expiry and subject checked (`app/auth/tokens.py`) |
| SEC-02 Roles, least privilege | Met | Role read from the database on every request; row-level security for the limited login; history tables cannot be changed |
| SEC-03 Input checks | Met | Every request through Pydantic; files by type and content; no SQL from user input |
| SEC-04 Private files | Met | Private bucket; links for 30 s to 1 h that always download |
| SEC-05 Secrets | Met | Only from the environment; never in git, logs or the website (scans above) |
| SEC-06 Transport and headers | Met | Exact CORS origins, CSP with a nonce, HSTS in production, no API docs in production |
| SEC-07 Rate limits | Met with residual risk | See M2 |
| SEC-08 Audit | Met with residual risk | Hash chain in the same transaction; daily check with an anchor (DEC-130); see L1, L5 |
| SEC-09 No personal data in logs | Met | Route templates and error types only; production refuses the console mailer |
| SEC-10 Deleting text after 180 days | Met | `scripts/daily.py`; scores, titles and the evaluators' answers stay (DEC-86) |
| SEC-11 Prompt injection | Met | Seven layers; any flag sends the project to a judge |
| SEC-12 Code never runs | Met | Readers in a separate process with limits (not on Windows); no `eval`, `exec` or subprocess on student input |
| SEC-13 No names in prompts | Met | Names, emails, team and college names removed from the evidence and the task |

OWASP Top 10: access control, cryptography, injection, insecure design, logging and SSRF met;
misconfiguration, authentication and integrity met with the residual risks below; vulnerable
components checked by the scans above.

## Findings

| # | Severity | Finding | Status |
|---|---|---|---|
| M1 | medium | `docker-compose.yml` gave every container the whole `.env`, so the API and the worker saw the owner's database password. | **Fixed:** each container gets only its settings; the API and the worker get only the limited login, the setup step only the owner's. |
| M2 | medium | On Render, without the addresses of Render's proxy in `TRUSTED_PROXIES`, every caller looks like one address and the sign-in limit is shared by all. Limits are kept per process. | **Documented** in `render.yaml` and the runbook; the value has to come from Render's documentation when it is deployed. Per-process limits are accepted for one API process. |
| L1 | low | The daily job on Render has no file for anchors, so it does not compare with yesterday's anchor. | **Accepted:** the anchor is printed to Render's log, outside the database; whoever runs it keeps a copy (runbook). The chain itself is checked every day. |
| L2 | low | A deleted account can still sign in at Supabase, but the API refuses it. | **Accepted:** deleting the Supabase login is a manual step (`app/auth/deletion.py`). |
| L3 | low | Base images, uv and `pip-audit` are named by version, not by digest. | **Accepted:** Dependabot proposes updates weekly; digests can be pinned before the first deployment. |
| L4 | low | On Render every service got every secret. | **Partly fixed:** mail and GitHub secrets only reach the worker. The API still receives the gateway key, because the settings check requires it in production; separating that changes the start-up rules and is left for later. |
| L5 | low | Files that no project names are deleted before the audit event is written; if that write fails, the deletion has no record. | **Accepted:** storage and database cannot share a transaction. The job then exits with 3 and says so. |
| L6 | low | Local file links work for anyone who has the link. | **Accepted:** for development only; production refuses local storage. |

## Not verified by reading

- Supabase itself: asymmetric signing keys on, "Confirm email" on, the bucket private.
- Render: secrets typed in the dashboard inside groups, Docker for the daily job, its proxy
  addresses, how long it keeps logs.
- The real AI gateway and its data terms (SEC-13).
- The operating-system packages in the base images. The images themselves were built and tried:
  no secret inside, no root user ([`containers/report.md`](../containers/report.md)).
