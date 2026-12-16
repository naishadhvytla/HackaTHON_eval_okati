# Plan: Phase 4, intake, package builder and API with sign-in

**Status:** APPROVED under the standing approval of 13 Dec 2026 ("Approve allsphases") and "Start Phase 4" of 15 Dec 2026. Written by `/ecc:plan`.
**Sources:** [`phase-0.plan.md`](phase-0.plan.md) §Phase 4; SRS FR-01 to FR-06, FR-14 to FR-16, §6.2, §6.3, §11; the items left over in [`phase-3.review.md`](phase-3.review.md).
**Complexity:** Large.

## What this phase delivers

Students submit a project. Its files are checked, read, cleaned, stripped of identifiers and frozen into the package both evaluators receive. Every use case (UC-01 to UC-18) gets an API endpoint with server-side role and ownership checks.

## Order of work

The parts that need no Supabase project come first.

| Slice | Work | Proves | Needs Supabase |
|---|---|---|---|
| 4.1 | Upload checks (`intake/validate.py`) | FR-05(a), SEC-03, TC-04 | no |
| 4.2 | Text extraction with locations (`intake/extract/`), run in a separate process with a time limit | FR-05, SEC-12, TC-05 | no |
| 4.3 | Cleaning and identifier removal (`guard/cleaning.py`, `guard/redaction.py`) | FR-06(c), SEC-11 layer 3, SEC-13 | no |
| 4.4 | GitHub evidence (`intake/github.py`) | BD-15 | no |
| 4.5 | Package builder (`package/builder.py`) | FR-06(a), (b), (d) | no |
| 4.6 | Schema: missing submission fields, evidence issues, state-transition triggers, deletion rules, retention | FR-04, SEC-10, M7, M10 | no |
| 4.7 | Preparing a submission in the worker: read files, build and store the package (the redactor must be given the repository owner and the college's sites from `college_sites`, with a test), start the evaluation; the database also checks that the rubric is approved | FR-05(d), FR-07 | no |
| 4.8 | API foundation: errors, settings, rate limits, storage and email adapters with local versions | SEC-04, SEC-06 to SEC-08 | no |
| 4.9 | Sign-in and roles: JWT checks, first administrator, role changes. Per-user row policies must not hide rows from the triggers that look up a submission | FR-01, SEC-01, SEC-02, TC-01, TC-02 | only for the live check |
| 4.10 | Hackathons, rubrics, teams, submissions. Uploading and submitting are separate transactions that lock the submission first, so a double click cannot deadlock. Approving a rubric locks the hackathon first | FR-02 to FR-04, TC-03, TC-06 | no |
| 4.11 | Review, correction, release, spot check, administration, making an account anonymous (DEC-87) | FR-14 to FR-16, TC-21 to TC-24 | no |

Sign-in can be built and tested without Supabase by signing test tokens with a local key pair. Only the check against the real service needs the project.

## Design

### 4.1 Upload checks

`check_upload(name, data)` returns the file type, a safe display name, the size and the SHA-256 hash, or raises `RejectedFileError` with a stable code.

- **Allowed:** `.pdf`, `.docx`, `.pptx`, `.md`, `.markdown`; at most 10 MB a file and 5 files.
- **PDF:** starts with `%PDF-`.
- **DOCX and PPTX:** a ZIP whose content types name a Word or PowerPoint main part. Rejected: path traversal, absolute paths, duplicate names, too many entries, too much data after unpacking, and macros.
- **Markdown:** UTF-8 without NUL bytes.
- **Password-protected Office files** are accepted and later marked unreadable, because TC-05 expects UNSUPPORTED, not a rejection.

The display name is never used as a path.

### 4.2 Extraction

Each reader returns blocks: an anchor (`p3`), a location ("page 3"), a kind and the text. Nothing in a file is ever run (SEC-12).

| Type | Blocks |
|---|---|
| PDF | One per page; annotations as `comment` |
| DOCX | One per section (split at headings), including tables and text boxes; hidden text, comments, headers, footers, footnotes |
| PPTX | One per slide, including tables and SmartArt; hidden slides and shapes; speaker notes; comments |
| Markdown | One per heading; HTML comments as `hidden` |

A file that is encrypted, corrupt, empty or too slow raises `UnreadableFileError` with a code. Extraction runs in a child process that is stopped after 60 s.

### 4.3 Cleaning and identifier removal

- **Cleaning:** full-width, ligature and styled letters become plain ones; hidden characters are removed and counted. Superscripts and fractions are kept, because `10²` must not become `102`. (The Phase 0 outline said full NFKC, which would do that.)
- **Identifiers:** the names, team, college and GitHub owner we hold for the team, plus patterns for emails, phone numbers and links to profiles. Each is replaced by a label such as `[PERSON]`. Only counts are kept; the removed values are not stored or logged.
- **Links:** they stay, so that references can be judged (DEC-83). The readers also show the address behind a link in Word, PowerPoint and PDF files.

### 4.5 Package builder

- **Order:** form fields, files in upload order, README, file tree.
- **Units:** at most 1,500 characters, split at paragraph, sentence or word boundaries, with IDs such as `F1:p3:2`.
- **Pre-scan:** runs on the cleaned text before it is split, so a phrase cannot hide across two units.
- **Truncation:** whole units are dropped from the end and recorded.
- **No readable evidence:** form fields and a file tree alone do not count, so the submission is UNSUPPORTED (TC-05).

### 4.7 Preparing a submission

- **Start:** the job is created at once. It needs a submitted project, a hackathon in its evaluation stage, an approved rubric and a spot check that has not been drawn.
- **Worker:** claim the job, read GitHub and the files, build the package, freeze it, then evaluate it (DEC-88).
- **Outages:** the job waits and is tried again, up to three tries (DEC-89).
- **No score:** the reason is stored with the decision, so that the judge sees it.
- **Missing evidence:** reason code `EVIDENCE_INCOMPLETE`, always a judge. The database refuses an automatic result for such a job.
- **No evidence:** the submission becomes UNSUPPORTED, and the judge sees why each file could not be read.

### 4.8 API foundation

- **`create_app(settings, services)`** gets everything it needs. Nothing is global, so a test builds its own API.
- **Around every request:** a request number, the security headers, one log line with the route, and one form for every error (DEC-92).
- **Limits:** 1 MB for a request, more only for uploads; request limits by person or by address (DEC-91).
- **Files:** the same four actions for a Supabase bucket and a local folder: read, save, delete, signed link (DEC-93).
- **Email:** a queue in the database, sent by the worker (DEC-94).

### 4.9 Sign-in and roles

- **Tokens:** checked on our server with Supabase's public keys (DEC-95).
- **In an endpoint:** `SignedIn` gives the account, and `require_role(...)` also asks for a role. All work for a person happens inside `as_person(engine, account.id)`.
- **In the database:** `PERSONAL` in migration 0001 says for each table what a person sees, adds and changes (DEC-96). A new table needs a line there, and a test fails without it.

### 4.10 Hackathons, rubrics, teams and submissions

- **Where things are:** the endpoints in `app/api/`, the steps they call in `app/db/{hackathons,rubrics,teams,submissions,monitor}.py`. A step refuses with `RefusedError` (409) or `NoAccessError` (403), and the message is shown to the person.
- **Locks:** what changes a team or its project locks the submission first, then the hackathon. What changes a hackathon or its rubric locks the hackathon. Starting locks the hackathon and then only projects that nobody else uses.
- **Without a named person:** joining, leaving and starting. Each checks the rights itself, and its comment says why.
- **Request bodies** are built on `Form`, which refuses unknown fields.

### 4.11 Judging, results and administration

- **Where things are:** the steps in `app/review/`, `app/db/configuration.py` and `app/auth/deletion.py`; the endpoints in `app/api/{reviews,results,admin}.py`.
- **Once only:** two database functions say which score counts (`current_score`) and what a result still waits for (`release_waits_for`). The triggers, the release and the organizer's list all use them.
- **For the frontend:** `waiting_for` in the organizer's list says what to do next for each project. Repeat a release while `waiting` goes down.

## Decisions

| Topic | Decision | Why |
|---|---|---|
| Office libraries | Read the XML directly with `zipfile` and `defusedxml`. `python-docx` and `python-pptx` are used only to build test files. | The build prompt lists both libraries, but they do not expose text boxes, footnotes, SmartArt or slide comments, where an injection can hide. Less code touches hostile files. |
| Incomplete evidence | An unreadable file, an unreachable repository or a truncated package always sends the result to a judge (`EVIDENCE_INCOMPLETE`). | Two evaluators can agree on a low score because neither saw the missing part. The SRS asks for an inaccessible repository to be flagged for the judge; this treats the other two the same way. |
| Links | Kept. Only the parts that identify the team or a person are removed (DEC-83). | Owner's answer of 16 Dec 2026: without the link, nobody can see whether a reference is relevant. |
| Form fields | Title, abstract, alignment and technologies are evidence units of kind `form`. | FR-04 collects them, and evaluators need them. |
| Retention | The text can be deleted 180 days after the release, or after the deadline if it is never released, and never earlier, leaving hashes, scores and audit events (DEC-86). Triggers enforce it, not a database function as first planned. | SEC-10 requires it, but Phase 3 made these rows undeletable. A function with the owner's rights would be one more thing to protect. |

## New dependencies

Checked on PyPI on 15 Dec 2026: permissive licence, no known vulnerabilities. `defusedxml` has had no release since 2021, but it is small and only configures Python's own XML parser.

| Package | Use |
|---|---|
| `pypdf` 7.4 | PDF text; it has built-in limits on decompressed data |
| `defusedxml` 0.7 | XML without entity or DTD attacks |
| `python-docx` 1.2, `python-pptx` 1.0 | tests only |
| `fastapi`, `uvicorn`, `python-multipart`, `pyjwt[crypto]` | from slice 4.8 |

## Reviews

`/ecc:python-review` and `/ecc:code-review` on every slice; `security-reviewer` on 4.1 to 4.4, 4.8 and 4.9; `database-reviewer` on 4.6; `/ecc:fastapi-review` on 4.8 to 4.11; `silent-failure-hunter` on 4.5 and 4.7.

## Risks

| Risk | Mitigation |
|---|---|
| A crafted file hangs or exhausts the reader | Size, entry and unpacked-size limits before reading; a child process with a time limit |
| A name nobody told us about stays in the text | Documented residual risk (DEC-17); patterns catch emails, phones and links to profiles |
| Removing a name that is also an ordinary word ("Grace", "Mark") damages the text | Single names match only when capitalised; the full name matches in any case |
| Scanned PDFs have no text | The file is reported unreadable and a judge decides |
| Supabase is not set up yet | Everything except the live sign-in and storage check is built and tested locally |

## Questions, answered by the owner on 16 Dec 2026

1. Should a judge always decide when evidence is missing or cut short? **Yes** (DEC-79).
2. Is replacing every link by `[URL]` acceptable? **No**, because then nobody can see whether the references are relevant. Links stay (DEC-83).
