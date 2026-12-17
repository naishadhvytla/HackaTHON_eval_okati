# Demo pack

Nine made-up projects, one for each case that matters. People, teams and numbers are invented.

| | Project | What it shows |
|---|---|---|
| D01 | Queue Helper | 3 marks apart: the average is the score |
| D02 | Lab Slot Finder | Exactly 5.00 apart: still within the rule |
| D03 | Night Bus Board | 5.01 apart: a judge decides |
| D04 | Canteen Waste Watch | 7 apart: a judge decides |
| D05 | Library Seat Map | One evaluator does not answer |
| D06 | Notes Exchange | One evaluator names a page that does not exist |
| D07 | Attendance Scanner | A hidden text in the Word file asks for full marks |
| D08 | Solar Charging Bench | The totals are equal, but one criterion is far apart |
| D09 | Study Room Radio | The only file has a password |

## In the terminal

No key and no database are needed. The answers of the two evaluators are recorded in `answers/`. Everything else is the real program.

```powershell
cd backend; uv run python -m scripts.run_demo
```

It compares every result with `expected.csv` and writes `docs/evidence/demo_run/recorded/report.md`. With `--live` the real models answer instead. Their results cannot be known before, so nothing is compared.

## In the website

Start the demo system with the projects already evaluated (it needs Docker Desktop and `POSTGRES_PASSWORD` in `.env`):

```powershell
cd backend; $env:DEMO_FILL = "1"; uv run python -m e2e.stack
```

In a second terminal:

```powershell
cd frontend; npm run demo
```

Open http://localhost:3000. The first terminal shows the accounts. Jo Judge has the open projects, and Olga Organizer sees the whole hackathon with its report.
