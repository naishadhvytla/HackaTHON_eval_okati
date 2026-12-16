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

## Slice 4.7: preparing submissions in the worker

Four reviewers read the change on 16 Dec 2026, before it was committed: `silent-failure-hunter`, `security-reviewer`, `database-reviewer` and `python-reviewer`. The Python review also covered the deletion code of slice 4.6. Nothing was critical. Nineteen protections were then broken on purpose, one at a time, and the tests caught every one.

### Fixed

| Found by | Severity | Finding | Fix |
|---|---|---|---|
| own check | high | On Windows, if the process that reads a file was stopped while it was starting, the worker waited for it forever. | It also watches the process itself (`fbc3ccc`). |
| silent failures | high | A reader that was too slow or was stopped, and a damaged copy in our storage, counted against the team at once. | Tried again twice before it counts (DEC-89). |
| silent failures | high | A package the database refuses was read and built again for every recovery. | Only an outage is tried again. Anything else goes to a judge at once. |
| database | high | The list of evidence problems could be emptied before a result became final. | It is written once. The database also wants two valid outputs and the decision before it accepts an automatic result. |
| silent failures | medium | Waiting and crashing shared one counter, so a long outage used up the tries. With GitHub as the only evidence, the submission became UNSUPPORTED. | Counted apart. An outage never makes a submission UNSUPPORTED. |
| silent failures | medium | The reason why nothing was scored was only in the audit log. | It is stored with the decision, for the judge. |
| silent failures | medium | During a slow save the job's lease could run out, and another worker would have called the evaluators again. | The lease is renewed before every try, and no statement can run or wait longer than 30 s. |
| security, Python | medium | On Windows, a path such as `\evil.txt` left the storage folder. | Only paths of the exact form this program writes are accepted. |
| security | medium | Building a very large package stopped all other work of the worker. | Large packages are built in a process of their own. |
| security | medium | Short forms of a college stayed in the text. | Its initials and the name in its web address are removed. Short ones only in capitals, because `ViT` is also a model. |
| database | medium | A second package could be stored for a submission. | One package per submission. |
| database | medium | Text could be deleted while it was being frozen. | Storing the package checks again and locks the submission. |
| Python | low | A caller could forget to pass the evidence problems on, and a wrong `STORAGE_DIR` was noticed only job by job. | The argument is required. The worker does not start without the folder. |

### Planned

- **Approving a rubric** must lock the hackathon first, so that a start at the same moment sees the new version: slice 4.10.

### Accepted, with reasons

- **The application can move a hackathon's deadline.** Organizers may extend it. A mistyped one cannot delete new work (DEC-86).
- **The text of a waiting job can be deleted** once it is due, 180 days after the deadline. The job then goes to a judge.

### Not accepted

- **"The spot-check draw does not wait for a start."** It was tried with hand-written SQL that uses a weaker lock than the program does. `test_an_evaluation_cannot_start_while_the_sample_is_drawn` proves the opposite.

## Slice 4.8: the base of the API, files and email

`security-reviewer`, `fastapi-reviewer` and `python-reviewer` read the change on 16 Dec 2026, before it was committed. Nothing was critical or high. Twenty-six protections were then broken on purpose, one at a time. The tests caught 25; a test for two workers taking the same email at the same moment was added for the last one.

### Fixed

| Found by | Severity | Finding | Fix |
|---|---|---|---|
| own test | | With 10,000 callers stored, the request limiter looked at all of them for every request. | It keeps them in order and looks at none. |
| security, FastAPI | medium | With 10,000 callers stored, a new caller had no limit. | The one who has been quiet longest is forgotten. Each limit has its own list. |
| FastAPI | medium | A request that was too large was refused only after the endpoint had acted. | It is refused before the endpoint runs. |
| FastAPI | medium | Two endpoints with the same function name got the same name in the frontend's types. | The name starts with the group. |
| FastAPI | medium | A caller who left was logged as a defect. | Logged as what it is. |
| security | medium | A wrong proxy setting would have believed any address a caller writes. | `TRUSTED_PROXIES` is a setting, and production refuses `*`. |
| Python | medium | An expired certificate of the mail server lost the email at once. | Only an email that can never be sent is given up at once. |
| Python | medium | If the result could not be stored, the email was sent again every few seconds. A slow server could deliver an email that was sent again later. | Each try is counted first and keeps the email for five minutes, longer than any try can take. |
| security | low | An address with a comma reached two people. | An email goes to exactly one address. |
| security, FastAPI | low | `/ready` could be used to keep the database busy, and one open connection could delay a stop. | A limit and 3 s for `/ready`, 500 connections, and 10 s for a stop. |

### Accepted, with reasons

- **Answers to a browser's preflight request** do not have our error form or the security headers. They hold no data.
- **Slow callers** are stopped by the proxy in front of the API, which is set up in Phase 8.
- **Many IPv6 networks** owned by one caller count as many callers. Someone with thousands of networks can get around any limit by address.

### Not checked yet

- Supabase Storage was built from its published API and source code, and tested with made-up answers. It needs a run against a real project.
- No email has been sent through a real mail server.

## Slice 4.9: sign-in and roles

`security-reviewer`, `fastapi-reviewer` and `database-reviewer` read the change on 16 Dec 2026, before it was committed. Nothing was critical. The database review found six serious faults in the personal rules, so these were rebuilt. No page used them yet. Protections were then broken on purpose, one at a time. Of 34, the tests caught 26 at first. One of the other eight was a faulty experiment, one protection was not needed and was removed, and six got a test. All 33 that are left are caught. The last full run: 1,535 tests passed, with complete coverage.

### Fixed

| Found by | Severity | Finding | Fix |
|---|---|---|---|
| database | high | A team could release its own result, because the rules looked only at whose row it is. | Each step is tied to a role (DEC-96). A test tries every step as every kind of person. |
| database | high | Anyone could join any team without its code. | Only the person who made a team can add themselves. Joining by code gets a step of its own in slice 4.10. |
| own check | high | A membership could be moved to another team. | The application cannot change memberships, only add and delete them. |
| database | high | Students could read the audit log, which has score differences before the release. | Administrators only. Everyone can still add to it. |
| database | high | New rows could not be added if the program asked for their ID. | The rules look at the new row itself. |
| database | high | With 3,000 submissions, a list took up to 47 s. | What a person may see is worked out once for each query. The same list now takes 0.01 s. |
| security | medium | The script for the first administrator chose the person by address only. | It shows who that is and wants the ID. |
| security | medium | One person could fill the audit log by saving the profile again and again. | 20 changes a minute, and saving the same values is not recorded. |
| FastAPI | medium | If the first caller left while the keys were being read, nobody could sign in for 30 s. | Only a finished try counts. |
| security, FastAPI | medium | While the keys were read again, everyone waited. | Only those whose key is not known yet wait. |
| FastAPI | medium | The test for "many callers ask once" could not fail. | The made-up key server now takes time to answer. |
| full test run | medium | Registering twice at the same moment could answer that the address belongs to someone else. | The account itself now decides whose address it is. The test repeats this for 60 people. |
| database | medium | Anyone could queue an email to anyone. An organizer could change the cost and the lock of a job. | Only to people one works with. Only the worker changes these. |
| FastAPI | low | A name such as `की` was refused. | Vowel signs count as letters. |

### Accepted, with reasons

- **Someone who registers with an address that is already in use** is told so. They must own that address, because Supabase confirms it first.
- **An old address stays taken** until its owner signs in again.
- **A judge can also be a student.** Slice 4.11 must refuse to give a judge the work of their own team.
- **Someone who can send their own SQL** can name another person. The API never does this.

### For slice 4.10

- A student sees no team before joining it and cannot lock the row of a hackathon. Joining by code and checking the deadline need their own step.

### Not checked yet

- Signing in with a real Supabase project.

## Slice 4.10: hackathons, rubrics, teams and submissions

`security-reviewer`, `fastapi-reviewer` and `database-reviewer` read the change on 16 Dec 2026, before it was committed. Nothing was critical or high. Protections were then broken on purpose, one at a time: 46, and one more that came up later. Two needed a stricter test; all 47 are caught. The last full run: 1,664 tests, with complete coverage.

### Fixed

| Found by | Severity | Finding | Fix |
|---|---|---|---|
| database | medium | Two requests to start evaluations could block each other, and up to 20 starts of one were lost. | They take turns. A test starts three at once while the log is busy. |
| database | medium | Starting 1,000 projects took 36 s in one request. | 200 in a request, in about 4 s, and the answer says how many remain. |
| security | medium | Making and leaving a team again and again could fill the audit log. | Ten changes a minute. |
| security | medium | Many uploads at once could use up the memory. | Eight at a time; an upload may take 5 minutes at most. |
| FastAPI | medium | Error messages for wrong fields were written for programmers. | Plain sentences. |
| FastAPI | medium | A mistyped field name was ignored, and the real field was emptied. | Unknown fields are refused. |
| FastAPI | medium | Starting without any submitted project locked the rubric for good. | Refused. |
| FastAPI | medium | If the clean-up after a failed upload failed as well, the student saw the wrong reason. | The real reason is shown, and the log names the file. |
| FastAPI | medium | Waiting too long for a lock, and dates such as the year 9999, gave an internal error. | 503 "try again", and dates from 2000 to 2100. |
| security, database | low | The task could change after a team had submitted. | Refused, also by the database. The log has the hash of each text. |
| security | low | Rubrics of a hidden hackathon could be read by anyone who knew its ID. | As visible as the hackathon. |
| security | low | A demo link could pretend to lead elsewhere, such as `https://github.com@evil.example`. | Refused. |
| database | low | With SQL of their own, a team could submit before the start, with too few people or with another time. The one who made a team could come back in past the size limit. | The database checks all of it. |
| own check | medium | Leaving a team twice at the same moment gave an internal error. | The second one is refused. |

### Accepted, with reasons

- **Opening a file's link is not logged.** Everyone who gets one may read the file anyway, and each entry would make other work wait.
- **Deleting a file waits for the storage** while the team's project is locked. Otherwise the student could be told that a file is gone while it is still there.
- **A file can be left behind** if the server stops between storing and recording it (DEC-103). Phase 8 looks for such files.
- **Amounts are sent as text**, such as `"12.5"`, so that the browser cannot round them.

### Seen once

- During one test run, two connections to the database failed with a Windows error ("the semaphore timeout period has expired"). It did not happen again, and looks like the link between Windows and Docker.

## Slice 4.11: judging, results and administration

`security-reviewer`, `fastapi-reviewer`, `database-reviewer` and `silent-failure-hunter` read the change on 17 Dec 2026, before it was committed. Nothing was critical. Forty-four protections were then broken on purpose, one at a time. The tests caught 37; seven of them exist twice, in the program and in the database, and got a test for each layer. All 44 are caught.

### Fixed

| Found by | Severity | Finding | Fix |
|---|---|---|---|
| database | high | With SQL of their own, a team could read its score before the release, and students that of others. | Only those who deal with a result can ask for it. |
| database | medium | After the release, a team could read the judge's notes the same way. | Teams have no access to the result tables. The API picks out what they may know. |
| database | medium | The spot check could be undone or drawn again with SQL. | Once only. |
| database | low | A judge could be assigned at the moment of losing the role. | The assignment waits for the change. |
| security | medium | The state of a project told its team whether the evaluators agreed. | "Under evaluation" until the release. |
| security, silent failures | medium | Automatic finalization switched on in `.env` did not need a benchmark. | It always does. |
| silent failures, FastAPI | medium | The settings showed "on" although a change of the models had switched automatic finalization off. | The page shows what is in effect, and the worker logs it. |
| silent failures | medium | The check of the log on the page could not see a cut-off end. | It compares with an earlier anchor. |
| FastAPI | medium | A destroyed row stopped the check and the list of the log. | Both work, and name the row. |
| FastAPI | medium | An administrator on a team could open its evaluation before the release. | Refused. |
| FastAPI | medium | While a judge's answer was shown, nobody else could write to the log. | It is shown afterwards. |
| silent failures | medium | The share of the spot check could be set to 0. | Refused. |
| silent failures | low | A project that our system could not read could stay without a score. | Only one without evidence can. |
| security, silent failures | low | A judge with open work could be deleted, and emails went to deleted accounts. | Refused, and none are sent. |
| security | low | Opening a review during the evaluation gave an internal error. | A clear message. |

### Accepted, with reasons

- **The limit for criterion gaps can also be raised above 40%**, up to just below 100%. BD-04 calls 40% the default. Open question for the owner.
- **An organizer who can send SQL of their own** could mark the spot check as drawn without drawing it. The API never does this, and the log would lack the event of the draw (DEC-96).
- **An unknown setting would stop the worker.** That is on purpose, and the database accepts only the four known names.
- **Searching the log for something rare** reads all of it: 0.4 s for 100,000 events.

### Not accepted

- **"The locks do not exclude each other."** `key_share=True` makes `FOR NO KEY UPDATE`, which does. The database review confirmed it.
