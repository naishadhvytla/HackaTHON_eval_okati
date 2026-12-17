# TDD evidence: Phase 5, the website

**Source plan:** [`phase-5.plan.md`](phase-5.plan.md). **Reviews:** [`phase-5.review.md`](phase-5.review.md).

## What is tested where

| Level | What | Result on 17 Dec 2026 |
|---|---|---|
| Unit tests (Vitest) | Logic and pages with a made-up API | 188 passed, 89% of lines, 86% of branches. Below 80% the run fails. |
| Browser (Playwright, Microsoft Edge) | The whole way against the real API, worker and database | 11 passed |
| Types | The client is made from the API's description; a test fails if the two differ | up to date |
| Backend | The complete run before the reviews; afterwards only the demo system changed, and its tests were run | 1,806 passed, 100% line and branch coverage |

Twenty rules were then broken on purpose, one at a time. The unit tests caught 19. A test for the last one, the colour of the gap, was added, and a second round caught all 20.

## What the browser tests prove

- **The whole way:** an organizer creates and publishes a hackathon and approves its rubric. Two teams submit. D = 5.00 is scored by the rule, 5.01 goes to a judge. The judge opens the evidence and decides. After the release each team sees its result, but no internal note and no evidence ID.
- **Doubtful cases:** an answer that breaks the rules and an attempted injection both go to a judge. Marks above a maximum are refused. A correction keeps the old score.
- **Administration:** roles, settings, the audit log and its check with an anchor. Pages of other roles stay closed.
- **Accessibility:** no violation of WCAG 2.2 AA that axe can find on 17 pages, all usable at a width of 360 pixels. Signing in and publishing work with the keyboard alone. After a decision the focus is at the result.
- **TC-27:** the built website has no secret and no name of a server setting in it. The test also proves that the scan finds a planted one.

## What the process found

- **Two tests for the lost text passed although the bug was there.** They looked before the page had changed. Seeing every test fail first showed it.
- **One browser test failed now and then.** It took an invisible element of Next.js for the server's refusal and typed while a question was open. It now waits for the message itself.

## Not tested yet

- A real Supabase project: registration, its emails, its storage.
- Firefox and Safari. The test browsers would have to be downloaded, which needs the owner's permission.
- A person who uses a screen reader every day.
- How fast the pages are (NFR-01), in Phase 8.
