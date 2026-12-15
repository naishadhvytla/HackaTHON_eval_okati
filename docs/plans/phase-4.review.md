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
