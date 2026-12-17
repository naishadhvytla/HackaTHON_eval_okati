# Phase 6 reviews

On 17 Dec 2026 `python-reviewer` and `security-reviewer` read the benchmark, its approval, the reports and the demo pack. Nothing was critical. Every finding that a test can show was seen to fail before it was fixed.

## Fixed

| Found by | Severity | Finding | Fix |
|---|---|---|---|
| Python | high | Submissions without two valid scores dropped out of every average, however many they were. Evaluators that fail on everything difficult would have looked good. | If more than one in ten has no two valid scores, the run cannot be accepted (DEC-120). |
| own try | high | An attack "went to a judge" also if no evaluator had ever seen it, because its file could not be read, or because an evaluator did not answer. | Such a set is refused, and such an answer blocks the acceptance. |
| Python | medium | The largest cost is an estimate. A model that writes at length could cost more. | As soon as more than the limit is spent, nothing new is started. What was paid for is kept, and the run cannot be accepted. |
| both | medium | On Windows, rows called `G1` and `g1`, or `NUL`, would have lost their answers. | Such names are refused. Answers have a folder of their own. |
| security | medium | Answers about real work were ignored by git only below `gold/`. | They are ignored wherever a gold set is. |
| Python | medium | The measure of agreement (ICC) could divide by zero with two submissions, after the run was paid for. | It is unknown then. |
| Python | low | 5.0004 was shown as "5.000, missed". | A missed target shows as many digits as it needs. |
| Python | low | The demo did not notice a case that was missing in one of its two tables. Two projects with one title would have shared their answers. | Both are noticed. |
| both | low | A run without real models could have been stored by another program. | `record_run` refuses it. |
| security | low | One more column of the table for Excel was not protected against formulas. | It is. |
| Python | low | A repository on GitHub can change, while the gold set has only its address. | The run keeps a fingerprint of what the evaluators really saw. |

## Accepted, with reasons

- **One administrator alone can approve an exception.** The SRS asks for an authorised, documented one, not for two people. It needs a written reason, is in the audit log, and the switch itself is a second step. See the question to the owner in the checkpoint report.
- **An approval cannot be taken back.** The switch can be turned off at any time, and a change of a model or the prompt ends the effect.
- **A row marked `-` has no names removed.** The person who makes the set says so for each row. Addresses, phone numbers and links are removed all the same.
- **An interrupted run starts again from the beginning.** Its answers are kept. A run costs a few dollars.
- **"Went to a judge" counts for any reason**, as the SRS words the target. The report also says how many attacks were noticed as such.
- **The first migration was changed again.** It has never been used for a real database.
