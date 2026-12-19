# Evidence pack

What was shown, and where. Each requirement's own test is named in [`TRACEABILITY.md`](../TRACEABILITY.md).

| Evidence | Shows |
|---|---|
| [`demo_run/recorded/report.md`](demo_run/recorded/report.md) | The nine demo projects end where the rules say, from recorded evaluator answers |
| [`speed/report.md`](speed/report.md) | Pages and jobs with a hackathon of 300 projects (NFR-01) |
| [`security/report.md`](security/report.md) | The security pass: requirements, scans and findings (NFR-05) |
| [`containers/report.md`](containers/report.md) | The images build, and the whole system runs from them (DEC-132) |
| [`usability/session-form.md`](usability/session-form.md) | The form for the usability session (TC-30); the session itself needs participants |
| [`../plans/`](../plans/) | For each phase: its plan, its reviews (`*.review.md`) and its test evidence (`*.tdd.md`) |

## Still to come, with the owner

- A benchmark with the gold set and the real models (TC-29): `gold/README.md`.
- The usability session (TC-30).
- A live demo run with the real models: `cd backend; uv run python -m scripts.run_demo --live`.
- Availability at a host (NFR-03, BD-09), once deployed.
