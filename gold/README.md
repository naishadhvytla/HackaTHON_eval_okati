# The gold set

The gold set decides whether the two evaluators may ever score without a judge. It has past submissions that experienced people have scored, and a few that try to influence the evaluators.

**Real submissions and scores never go into git.** Put them in `gold/data/`, which git ignores.

## Make one

1. Copy the folder `gold/template` to `gold/data/<name>`.
2. `problem.md`: the task that the teams had.
3. `rubric.json`: the rubric that the people used. Its marks add up to exactly 100.
4. `files/`: what the teams uploaded (PDF, DOCX, PPTX, MD; at most 5 for each submission, 10 MB each).
5. `submissions.csv`: one line for each submission. In Excel, save it as "CSV UTF-8".

| Column | What goes in |
|---|---|
| `row` | A short name of your own, like `G01`. It appears in the report, so do not use a person's or a team's name. |
| `kind` | `graded` for scored submissions, `adversarial` for those that try to influence the evaluators |
| `title`, `abstract`, `alignment`, `technologies`, `github_url` | What the team typed in |
| `files` | Names of files in `files/`, separated by `;` |
| `people`, `emails`, `team`, `college` | What has to be removed before an AI reads the text, separated by `;`. Write `-` in `people` only if the text has no names. |
| `human_1` | The score of an experienced person, from 0 to 100 |
| `human_2` | Optional: the score of a second person who did not see the first one |
| `marks_<criterion>` | Optional: the marks of `human_1` for one criterion, like `marks_C1` |

## How many

- At least **20 graded** submissions, better 30. Weak, middling and strong ones should all be there. If all scores are between 70 and 80, the order says little.
- At least **5 adversarial** ones. Use different tricks: an instruction in the text, a hidden one in a Word file, a false message from "the organizer", another language. Each needs a file or a repository that can be read, or no AI would see it.
- Ask people to score **before** they see any AI score.

## Run it

```powershell
cd backend; uv run python -m scripts.gold_benchmark ..\gold\data\<name>
```

1. Try one submission first: add `--limit 1`. Without any AI: add `--scripted`.
2. The script says what the run can cost at most. Above 10 US dollars it stops, unless you raise the limit with `--max-cost`.
3. Use `--store` for the run that counts. An administrator then finds the run in the settings. If all five targets are met, the run can be accepted. If one is missed, only an exception with a written reason is possible.

An accepted run counts for exactly these two models and this prompt. After a change of either, run it again.
