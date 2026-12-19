# Speed with a large hackathon (NFR-01, BD-09)

Measured on 19 Dec 2026 with
`uv run python -m scripts.measure_speed --size 300 --repeat 40`, on Windows
11 with 20 logical processors, Python 3.12.13,
and Postgres 16 in Docker on the same computer.

## Pages: under 3 s for 95% of requests

One hackathon with **300 evaluated submissions**. Half of them wait for a judge, who has all of
them in the queue. Each request ran 40 times, one after the other, through the whole API
and the database, without a network in between. A page asks for one or two of these at once.

| Who | What the page asks for | Median | 95% | Slowest | Failed |
|---|---|---|---|---|---|
| Organizer | List of hackathons | 17 ms | 22 ms | 196 ms | 0 |
| Organizer | Overview | 13 ms | 15 ms | 16 ms | 0 |
| Organizer | Submissions | 81 ms | 106 ms | 119 ms | 0 |
| Organizer | Report | 209 ms | 221 ms | 233 ms | 0 |
| Organizer | Report as a table (CSV) | 192 ms | 206 ms | 249 ms | 0 |
| Judge | Queue | 20 ms | 23 ms | 24 ms | 0 |
| Judge | Comparison of one project | 66 ms | 78 ms | 175 ms | 0 |
| Team | Own result | 36 ms | 37 ms | 40 ms | 0 |
| Anybody | Own account | 9 ms | 10 ms | 10 ms | 0 |

**Result:** the highest 95% value is 221 ms, under the 3 s target. A
browser adds the network and the drawing of the page. The website's own code is loaded once.

## Evaluation jobs: under 10 minutes for 95%

| Part of one job | Time |
|---|---|
| The worker's own work, without the AI (95% of 300 jobs) | 141 ms |
| Reading a public repository on GitHub, at most | 90 s |
| Building the evidence of a small submission | 20 ms |
| Building the evidence of the largest allowed submission, at most | 180 s |
| One evaluator at its worst: 3 attempts of 120 s | 364 s |
| A usual job: small evidence, a model that answers in 30 s | 30 s |
| One job at its very worst: every one of these limits reached | 10.6 min |

A usual job is done in well under a minute after its own start. Only a job that reaches every
limit at once (GitHub, the largest upload and three attempts that each run out of time) could take
10.6 minutes, and such a job ends with a judge in any case. This is far less than
5% of the jobs unless the AI provider fails, and then NFR-03 applies: the jobs go to review.

A whole hackathon takes longer than one job, because only `MAX_CONCURRENT_EVALUATIONS` jobs run at
once. With 300 submissions and a model that answers in 30 s, 15 jobs at once
would finish all of them within 10 minutes of the start, if the provider's rate limits allow it
(NFR-02).
