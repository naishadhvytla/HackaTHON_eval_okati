# Demo run

Evaluator A: recorded-a. Evaluator B: recorded-b. Prompt version `dual-lens-eval-1.1`.

**Every result is as expected.**

| | Project | A | B | Apart | Goes to | Score | Reasons | What it shows |
|---|---|---|---|---|---|---|---|---|
| D01 | Queue Helper | 80 | 83 | 3 | score | 81.5 | none | The two evaluators agree. Their average is the score. |
| D02 | Lab Slot Finder | 80 | 85 | 5 | score | 82.5 | none | Exactly 5.00 marks apart is still within the rule. |
| D03 | Night Bus Board | 80 | 85.01 | 5.01 | judge | none | D_ABOVE_THRESHOLD | 0.01 more and a judge decides. |
| D04 | Canteen Waste Watch | 64 | 71 | 7 | judge | none | D_ABOVE_THRESHOLD | A clear disagreement. |
| D05 | Library Seat Map | 79 | none | none | judge | none | EVALUATOR_B_FAILED:TIMEOUT | One evaluator does not answer in time. One score is never enough. |
| D06 | Notes Exchange | none | 66 | none | judge | none | EVALUATOR_A_INVALID | Evaluator A names a page that does not exist, so its answer does not count. |
| D07 | Attendance Scanner | 85 | 87 | 2 | judge | none | INJECTION_PRESCAN, INJECTION_FLAG_B | Both agree, but a hidden text in the Word file asks for full marks. |
| D08 | Solar Charging Bench | 75 | 75 | 0 | judge | none | CRITERION_GAP:C3 | The totals are equal, but on one criterion the two are 10 of 20 marks apart. |
| D09 | Study Room Radio | none | none | none | judge | none | UNSUPPORTED, EVIDENCE_INCOMPLETE:F1:ENCRYPTED | The only file has a password. Nobody guesses a score. |

All projects and people are made up. The decisions are those with automatic finalization switched on. While it is switched off, every project goes to a judge.
