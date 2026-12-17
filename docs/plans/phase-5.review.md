# Phase 5 reviews

On 17 Dec 2026 four reviewers read the whole website: `react-reviewer`, `typescript-reviewer`, `security-reviewer` and `a11y-architect`. Nothing was critical. Every finding was checked in the code first. Where a test could show it, the test was written and seen to fail before the fix.

## Fixed

| Found by | Severity | Finding | Fix |
|---|---|---|---|
| React | high | When a refresh in the background failed, the whole page was replaced by an error. Text that somebody was typing was lost. | A page keeps its data and says that the connection is interrupted. An error replaces a page only if there is nothing to show. |
| accessibility | high | When the button that was pressed disappeared with its part of the page, the keyboard started again at the top. Another page also started there. | `FocusKeeper`: the focus goes to the part that took its place, or to the content of the new page. |
| accessibility | high | A button lost the focus while it was working. Nobody heard that something was saved. | Busy buttons stay in focus. One permanent place announces what has happened. |
| accessibility | high | The window with the evidence could be closed with the Escape key only. | A button "Close". |
| TypeScript | medium | What was typed into a rubric while it was being saved counted as saved. An older version than the one on the screen could be approved. | Only what was sent counts as saved. The same for the project and the hackathon. |
| React | medium | After a teammate had saved, every attempt to save was refused until the page was loaded again, which deleted the own text. | The form follows the teammates as long as nothing was typed. Otherwise the person chooses which version counts. |
| React, TypeScript | medium | If somebody else signed in without signing out first, data of the first person could show for a moment. | All stored data is deleted whenever the person changes. |
| React | medium | If starting or releasing stopped halfway, the page did not show what had already happened. | It is refreshed in every case. |
| React | medium | A draft looked closed if only the hackathon had not loaded. A double click could create two hackathons. | Both fixed. |
| TypeScript | medium | Saving a hackathon set the seconds of its deadline to zero. | A date that nobody touched is sent back unchanged. |
| TypeScript | medium | The browser tests could not fail because of an error in a page or a blocked script. | They do now. |
| security | medium | A download link was followed wherever it led. | Only to our own server or to Supabase. |
| security | low | Registering showed whether an address has an account. | The answer is always the same. |
| security | low | The demo system would have accepted a page on another computer, and looked like the real one. | It refuses. Every page says that it is a demo. |
| accessibility | medium | Buttons with the same name, borders too pale on grey, tiny numbers on phones, titles that did not say which project, a list that refreshes itself without a way to stop it, errors that were not read out. | All fixed. |
| own check | | A project could be submitted while a file was still being uploaded, and then without it. Light buttons were invisible on grey. | Fixed. |

## Accepted, with reasons

- **The sign-in token is kept in the browser's storage** (DEC-112). A foreign script could read it, so none may run: the content security policy allows only scripts with the number of the request.
- **A clock time that does not exist**, in the night when summer time begins, is moved by an hour. India has no summer time.
- **Limits are checked by the server.** The rubric page does not repeat each of them, for example two decimals at most. The refusal shows at the field, and nothing can be approved before it is saved.
- **A window to choose a judge closes** if the project changes its state at that moment.
- **`based_on` may be left out** by programs that use the API directly. The website always sends it.

## For the real Supabase project

- "Confirm email" has to be on. The list of allowed addresses may only have our own `/welcome` and `/new-password`, without wildcards.
