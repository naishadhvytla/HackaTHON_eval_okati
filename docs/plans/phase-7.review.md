# Phase 7 reviews

On 18 Dec 2026 `security-reviewer` and `silent-failure-hunter` read the extensions: the extra checks, the brief for the judge and the cross-critique experiment. Nothing was critical. Neither found a way in which an extension changes a score or lets a project through. Every finding that a test can show was seen to fail before it was fixed.

## Fixed

| Found by | Severity | Finding | Fix |
|---|---|---|---|
| security | high | The brief had one free text per criterion, "where the two differ". It could say which evaluator is right, or name a mark in words ("eighty", "full marks"), and still pass the check. | The brief retells A's view and B's view apart and has no place for a comparison. A view may not name the other evaluator. A number, a number word or a judging word may only appear if that evaluator has used it itself (DEC-127). |
| security | high | A number written by a team ("this is worth 99 marks") could be repeated to the judge as if it came from an evaluator. | Numbers are only allowed from the evaluator's own justification, its score and the maximum of the criterion. |
| security | medium | After a suspected injection, a third model was asked as well, and its answer went straight to the judge. | No brief after any injection reason. The demo project with the hidden text has none. |
| silent-failure | medium | A brief that was paid for but failed afterwards left no trace of its cost. | Every outcome is stored with its cost or its estimate. If storing fails, a bare row is stored; if that fails too, the amount is in the log. |
| silent-failure | medium | Without a price for the model, the brief was asked for and the spending of the hackathon was unknown afterwards. | No price, no request. The switch can only be turned on when the model has a price. A skipped brief is stored as `NO_PRICE` or `BUDGET`. |
| security | medium | A refused or failed brief could be read by a judge directly from the database. | The database rules show people only briefs that passed. |
| silent-failure | low | With the switch on but no model set, nothing happened and nothing said so. | A warning in the log. |
| security | low | A quotation that runs over two cited pieces of evidence, or quotes the task itself, counted as invented. An inch mark (`5"`) shifted all quotation marks after it. | The check searches all cited evidence together, plus the rubric and the problem statement, and ignores inch marks. |
| own try | low | Words like "recommender" were refused as advice. | Only whole judging words count, and only those the evaluator has not used. |

## Second round, after the fixes

On 19 Dec 2026 `security-reviewer` read the fixes. It found no path from the brief or the checks into a score or a routing decision. It found gaps in the word checks:

| Severity | Finding | Fix |
|---|---|---|
| high | The open questions could set the two side by side ("Does A's 8 hold up against B's 5?"). | A question is about the project only: it names no evaluator, holds no number and no judging word. |
| medium | Number words below twenty, "ten", "half", "percent", "%", and signs such as ½ or 八 were not counted as numbers. | They are. Only "one" is left out, because it is far more often a word than a mark. |
| medium | Every word with a digit in it, such as "Mark95", was taken for a name and its number was ignored. | Only the real names of criteria and evidence are ignored. |
| medium | "The second evaluator", "its counterpart", "the former", "A rates …" at the start of a sentence, and a full-width Ｂ were not seen as a mention of the other evaluator. | They are. Text is brought to one form (NFKC) before it is checked. |
| medium | Past tenses such as "overrated" and words such as "suggest", "justified", "clearly", "higher" or "than" were not seen as judging. | They are, unless the evaluator used them itself. |
| medium | With the rule "only briefs that passed", the cost of a refused brief would have dropped out of the organizer's report. | Organizers see every brief of their hackathon; judges see only those that passed. |
| low | A defect after the answer, or a shutdown in the middle, could lose the cost. | A defect after the answer stores the estimate. A shutdown writes the estimate to the log. |

## Accepted, with reasons

- **A number that a team planted and an evaluator repeated** may be repeated in that evaluator's view. If an evaluator noticed the attempt, there is no brief at all.
- **Letters from another script that look like A or B** (for example Cyrillic) are not seen. A model would have to be steered to write them.
- **A check by words cannot understand a text.** A brief may still lean to one side without a judging word. The form keeps the two views apart, the judge sees the evaluations first, and the page says that the brief can be wrong.
- **No limit on the length of the brief's answer.** The gateway limits it, the stored text is cut at `MAX_BRIEF_CHARS`, and its cost is stored.
- **The brief keeps a worker busy for up to 120 seconds.** It comes after the result is stored, so no project waits for it.
- **Its cost is not reserved in advance.** The budget is checked before, and the brief is one request.
- **One request, no second try.** A judge can work without it.
- **An invented quotation sends the project to a judge instead of making the answer INVALID** (DEC-126), as a deviation from the build prompt.
- **The first migration was changed again.** It has never been used for a real database.
