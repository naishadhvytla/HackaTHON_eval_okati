# Phase 7: extensions beyond the SRS

Covered by the owner's approval of all phases. From section "Phase 7" of the build prompt, DEC-05 and DEC-11. This phase is the first to be cut if time gets short: the system is complete without it.

## The rule for every extension

It is switched off at the start. Switching it on needs a written reason and is in the audit log. It can only send a project to a judge, or tell the judge something. It can never set a score, change one, or let a project pass that the core rules would stop. For each extension a test proves this.

## Slices

| Slice | What | Reason code |
|---|---|---|
| 7.1 | The frame: switches in the settings, a place in the routing where extensions may add reasons and do nothing else, a line for each in the hackathon report | |
| 7.2 | **Quotes.** If an evaluator puts text in quotation marks, the text must be in one of the evidence units it names. An invented quote sends the project to a judge. | `QUOTE_NOT_FOUND:<criterion>` |
| 7.3 | **More reasons for a judge.** The mean is close to a limit that matters, such as the pass mark. An evaluator says that a heavy criterion has too little evidence. | `NEAR_CUT_OFF`, `WEAK_EVIDENCE:<criterion>` |
| 7.4 | **A short brief for the judge.** For projects that go to a judge, a third model describes neutrally where the two differ and what each one cites. It has no field for a score. If it fails, the judge works without it. | none |
| 7.5 | **Cross-critique, only as an experiment.** `scripts/cross_critique_experiment.py` runs on the gold set. The first scores are sealed before the evaluators see each other's. The report says whether a second round is closer to the people. The worker never imports it, which a test checks. | none |
| 7.6 | Reviews, records, checkpoint | |

## Decisions

- **An invented quote does not make the answer INVALID**, as the build prompt says. The stored gates must mean the same with and without extensions, or old and new results could not be compared. The effect is the same: a judge decides.
- **Not built: low confidence.** The evaluators are not asked how sure they are. Asking would change the prompt, and every benchmark would have to be run again.
- **Not built: an inaccessible repository.** The core already sends such projects to a judge (`EVIDENCE_INCOMPLETE:REPOSITORY`, DEC-79).
- The brief goes through the same gateway, with names removed as before. Its cost counts towards the budget.

## Risks

| Risk | What I do |
|---|---|
| The brief influences the judge | It is shown below both evaluations, is marked as written by an AI, names no winner, and is refused if it contains a number of marks that neither evaluator gave. |
| More reasons mean more work for judges | Each extension has its own switch, and the report says how often it was the reason. |
