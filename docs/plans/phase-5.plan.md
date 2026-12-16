# Phase 5 plan: the website

**Approved** under the standing approval of 13 Dec 2026, confirmed on 17 Dec 2026 ("just continue with everything"). **Goal:** every role can do its work in the browser (SRS 6.1, UC-01 to UC-18 except reports, NFR-08 to NFR-10, TC-27).

## How it is built

| Topic | Decision | Why |
|---|---|---|
| Pages | Client components in the Next.js App Router. The server sends only the frame of a page. | All data is personal and comes from FastAPI with the person's own token. The web server never sees it. |
| Data | `@tanstack/react-query` with a client generated from `/openapi.json` (`openapi-typescript`, `openapi-fetch`) | The organizer's list refreshes itself while evaluations run. Generated types stop the two sides from drifting apart: a test fails if they are out of date. |
| Sign-in | `@supabase/supabase-js`, for signing in only | DEC-21. The database of Supabase is never asked from the browser. |
| Content security | A policy with a new number (nonce) for every request, set in `proxy.ts`. For that, pages are rendered for each request, so `cacheComponents` is switched off. | The token is in the browser, so foreign scripts must never run. Our pages have no shared data that caching could speed up. |
| Text from students, judges and the AI | Always shown as plain text. No HTML and no Markdown. Links from teams say where they lead and open in a new window without a reference. | SEC-06, DEC-25. |
| Without a Supabase project | `e2e/auth-server.mjs` answers like Supabase for development and tests, with keys made at its start | The owner's project does not exist yet. The final check needs it. |
| Appearance | Tailwind with a small set of our own parts. States are shown as words, never by colour alone. | NFR-09. |

## Slices

| # | Content | Requirements |
|---|---|---|
| 5.1 | Base: packages, generated client, errors, content security, look, navigation by role, sign-in server for tests | SEC-05, SEC-06, SEC-08 |
| 5.2 | Public pages: start, sign in, register, confirm the address, forgotten password, own profile | UC-01, FR-01 |
| 5.3 | Students: hackathons, team, project with uploads and the notice about its use, result | UC-02 to UC-04, FR-04, FR-16, NFR-06 |
| 5.4 | Organizers: hackathon, rubric builder, submissions and progress, judges, spot check, release, corrections | UC-05 to UC-07, UC-17, UC-18 |
| 5.5 | Judges: queue, comparison side by side with evidence, decision | UC-09 to UC-11, FR-14 |
| 5.6 | Administrators: people and roles, settings, audit log and its check | UC-12 to UC-14, UC-18 |
| 5.7 | The whole way in a real browser (Playwright), accessibility (axe, keyboard), scan of the build for secrets (TC-27), screenshots, reviews, checkpoint | NFR-08 to NFR-10, TC-27 |

Reports and CSV (UC-08) belong to Phase 6.

## Reviews

`/ecc:react-review` and `typescript-reviewer` on every slice, `security-reviewer` on 5.1, 5.2 and 5.5, `a11y-architect` on 5.7.

## Risks

| Risk | Mitigation |
|---|---|
| The real Supabase behaves differently from the stand-in | Only the official library talks to either. The first check against the real project is listed in the checkpoint report. |
| The comparison screen is too much at once | First the decision and the reasons, then one criterion after the other, evidence on demand. Checked with a package of the largest allowed size. |
| Screens drift from the API | Types are generated, and the end-to-end tests run against the real API, database and worker. |
