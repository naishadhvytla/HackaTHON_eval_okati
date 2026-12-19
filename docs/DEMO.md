# A 10-minute demo

Shows the idea of Dual Lens with nine made-up projects from [`demo/`](../demo/README.md). No key
and no real account are needed: the evaluators' answers are recorded, everything else is the real
program.

## Before (5 minutes, not part of the demo)

1. Start Docker Desktop, then the database: `docker compose up -d db`
2. First terminal: `cd backend; $env:DEMO_FILL = "1"; uv run python -m e2e.stack`
3. Second terminal: `cd frontend; npm run demo`
4. Open http://localhost:3000 in two browser windows. The first terminal lists the accounts.
   Sign in as **Olga Organizer** in one window and **Jo Judge** in the other.

## The demo

| Minute | Show | Say |
|---|---|---|
| 0–1 | The start page | "Two AI evaluators from different companies score every project, each on its own. Fixed rules decide whether their score can stand. Every doubt goes to a person." |
| 1–3 | Olga: the hackathon's **Submissions** | "Queue Helper: the two are 3 marks apart, so the score is their mean, 81.5. Lab Slot Finder: exactly 5.00 apart, still within the rule. Night Bus Board: 5.01 apart, so a judge decides. There is no 'about 5'." |
| 3–4 | Olga: the reasons of the others | "Library Seat Map: one evaluator did not answer; one score is never enough. Notes Exchange: an evaluator cited a page that does not exist, so its answer does not count. Solar Charging Bench: equal totals, but one criterion is 10 of 20 marks apart." |
| 4–5 | Olga: Attendance Scanner | "Both evaluators agree, but a hidden text in the Word file asks for full marks. Any attempt to influence the AI sends the project to a judge, however much the evaluators agree." |
| 5–8 | Jo: the queue, then **Night Bus Board** | Both evaluations side by side; open one piece of evidence; open **Both views in short** if it is switched on. Enter a score, write the reason (30 characters at least), **Decide**. "The AI advises. The judge decides, and must say why." |
| 8–9 | Olga: the **Report** | How many were scored by the rule, why the others went to a judge, how far apart the evaluators were, the cost. Download the table. |
| 9–10 | Questions | Good answers: a project is evaluated once only, so nobody can ask again for a better score; names never reach the AI; every step is in a log that cannot be changed unnoticed. |

## Without a website

`cd backend; uv run python -m scripts.run_demo` runs the same nine projects in the terminal and
compares each result with [`demo/expected.csv`](../demo/expected.csv). Its report:
[`docs/evidence/demo_run/recorded/report.md`](evidence/demo_run/recorded/report.md).
