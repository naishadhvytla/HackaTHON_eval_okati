# Phase 4 reviews

## Slices 4.1 to 4.3 and 4.5: uploads, extraction, cleaning, names and the package builder

`security-reviewer` and `python-reviewer` read commit `0cc969a` on 16 Dec 2026. Nothing was critical. The main findings were reproduced before they were fixed, and every fix started with a failing test.

### Fixed

| Found by | Severity | Finding | Fix |
|---|---|---|---|
| security | high | Invisible characters used as spaces were removed before the injection scan, so "ignore all previous instructions" ran together and was not recognised. | The text is scanned both as it was and after cleaning. All sources are scanned as one text. |
| security | high | The upload check parses part of an Office file outside the protected process. A tiny crafted file could take gigabytes of memory. | Those parts may be at most 1 MB, checked before parsing. Other parts may be at most 25 MB. |
| Python | high | Ordinary technical text was removed: `Node.js/Express`, `numpy@1.26.0`, `7500000000`, and "dev" or "RAM" if a team member is called Dev or Ram. | Narrower patterns. A name that is also a word is removed alone only when written as a name. |
| security | medium | Parts of a Word file that Word never shows were read as ordinary text, so evaluators could read something a judge cannot see. | Only parts the main document points to are read, and only headers and footers that a page uses. |
| security | medium | An old Office file with macros could pass as a password-protected one. | It must contain the streams of a protected file and none of an old one. Macro parts are also found by name. |
| security | medium | The process that reads files inherited this program's keys. | Its environment is cleared before it looks at the file. |
| both | medium | Hidden text in headers, notes, comments and diagrams was not labelled as hidden; charts and PDF form fields were not read. | Labelled and read. Text of 2 points or less also counts as hidden. |
| Python | medium | Markdown comments that span a heading were shown as visible text, and nested code fences split sections. | The reader follows comments and fences line by line. |
| security | medium | Nobody was told when most of a file was pictures, which the evaluators cannot see. | The file is reported as `MOSTLY_IMAGES` if more than half of its pages or slides have pictures but no text. A judge then decides. |
| both | low | A child process that stalled halfway through its answer could block the reader. | The child is stopped at the deadline whatever it is doing. |
| Python | low | Three rare characters changed again when cleaned twice. | Fixed, and tested for every character that cleaning changes. |
| security | low | Underscores and Markdown marks hid injection phrases. | They are treated like invisible characters (`phrases-2`). |
| own check | | Indentation was removed from code in README files. | Kept. |

### Accepted, with reasons

- **No memory limit on Windows.** It exists only on Linux, where the service will run. On Windows the size and time limits apply.
- **Text in white or placed off the page** is read as ordinary text. It cannot be told apart reliably, and dark slides use white text properly. The scan and the evaluators still see it.
- **Not read:** pictures, alternative text, PDF attachments, slide masters, and text deleted with "track changes". None of it reaches the evaluators.
- **A name disguised on purpose**, with look-alike letters or added accents, can stay in the text (DEC-17). A team that wants to reveal itself can always do so in plain words.
- **Links inside an original Word file**, such as a remote template, are not removed. Ordinary files often have them. Judges should open originals in Protected View, and the judge guide will say so.

## Slice 4.4 (GitHub evidence) and links in the evidence

`security-reviewer` and `python-reviewer` read the link change (DEC-83) on 16 Dec 2026, before it was committed. The security review also covered the GitHub reader. Nothing was critical, and every fix started with a failing test. Sixteen protections were then broken on purpose, one at a time. Tests caught 15; the test for the GitHub time limit was too weak and was tightened.

### Fixed

| Found by | Severity | Finding | Fix |
|---|---|---|---|
| security | high | A profile was not recognised if its address was written oddly, as in `github.com\someone` or `github.com/./someone`. | Addresses are read the way a browser reads them. |
| security | high | A name in percent-encoded full-width letters stayed in a link. | Links are decoded and cleaned like the text before names are looked for. |
| security | medium | Webhook addresses, access tokens, links to shared documents and phone numbers stayed in links. | Long runs of mixed letters and digits become `[KEY]`; phone numbers are removed. |
| security | medium | Several profile pages were not recognised, also inside addresses of web archives. | More sites and folders are known, and an address inside another address is checked too. |
| Python | medium | Ordinary text such as `Fig.in/out` changed its case, and accents in a link were rewritten when a name was removed from it. | Links are kept as they were written. |
| Python | medium | The address of a link was repeated if the text showed it without `https://`, and left out if the text showed a longer address. | The comparison ignores the start and the case, and stops at the end of the address. |
| Python | medium | Older Word links put the address before the text, sometimes twice. | They are read like other links. |
| security | low | A damaged link made a whole PDF unreadable. | The link is skipped. |
| security | low | A GitHub server that answers very slowly could hold the reader for minutes. | 90 s for all requests together. |
| own check | | YouTube links lost their video, and `ac.in` could count as the team's college. | A short ID stays; a site shared by many colleges is ignored. |

### Accepted, with reasons

- **Accounts nobody told us about** stay in addresses such as `github.com/account/project`. Removing every owner would also hide who made a library.
- **Organisation pages** such as `github.com/tensorflow` are removed, because they cannot be told apart from a person's page. Links to a project stay.
- **Hugging Face** addresses with one part stay, because older models are written that way (`huggingface.co/gpt2`).
- **Search terms and the part after `#`** are dropped, although they sometimes help. They can hold tokens.
- **Keys outside links**, for example in a README, are not removed. They were not removed before either.

## Slice 4.6: database fields, statuses, locks and deletion

`database-reviewer` read the change on 16 Dec 2026, before it was committed, and tested its findings on the test database. Nothing was critical.

### Fixed

| Severity | Finding | Fix |
|---|---|---|
| high | A draft could be marked as "text deleted" and then submitted without an abstract. | The mark is allowed only when the text is due, and never together with a change of status. |
| medium | The application could choose the time of deletion, which is the proof for SEC-10. | The database sets it, like the time of release. |
| low | The daily search for text to delete reads every submission that still has its text. | Accepted: it runs once a day over a few thousand rows. An index was added and removed again when unreleased submissions were included. |

### Planned

- **Deadlock on a double click** while uploading and submitting: slice 4.10 uses separate transactions that lock the submission first.
- **Per-user row policies** could hide rows from the triggers: slice 4.9.
- **Making an account anonymous** needs its own code: slice 4.11 (DEC-87).

### Accepted, with reasons

- **Evaluators' outputs and judges' comments stay** after the text is deleted, although they can quote it. They are part of the score's history (DEC-86).

### Not accepted

- **"`start.py` takes `FOR KEY SHARE` and can deadlock."** SQLAlchemy sends `FOR NO KEY UPDATE`, as explained in [`phase-3.review.md`](phase-3.review.md).
