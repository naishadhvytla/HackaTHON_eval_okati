# Phase 3 database review: fix list for migration 0001

**Source:** the `database-reviewer` agent, 14 Dec 2026, run read-only on `app/db/models.py`, `alembic/versions/0001_initial.py` and `alembic/env.py`.

**Verdict:** the table design is sound. The uniqueness and idempotency keys are correct. Migration 0001 has never been applied anywhere, so these fixes go into 0001 itself rather than a 0002.

**Status, 15 Dec 2026:** every "must fix" item is done in 0001, plus M4, M5, M6 (`config_changes`), M8 and the `search_path` part of M9. The fixes were test-first against a real Postgres 16.16. Run against the old schema, the new tests gave 60 failures; now all pass (`tests/integration/test_schema_rules.py`).

Where the result differs from the plan below:

- **H1:** the role is called `dual_lens_app`. It is created by the migration, cannot log in and does not own the tables. A deployment makes its login user a member.
- **H4:** the trigger also recomputes each row's hash, so separate hex-format checks are not needed.
- **M2, found while fixing:** `package_hash` was unique across all submissions. Packages carry no team identity (SEC-13), so two teams with identical work share a hash, and the second could never have been evaluated. The key is now `(submission_id, package_hash)`. The package is stored as its exact canonical text, and the database checks it against the hash.
- **M3:** `final_score` columns are plain NUMERIC with a one-decimal check. `NUMERIC(5,1)` would have rounded silently.
- **M3, extra:** the database refuses an AUTO_FINALIZED decision unless `D <= 5.00`, `D = |SA - SB|` and the method is `MEAN_OF_TWO`.
- **Reviewer suggestion not taken:** `manual_reviews.final_score` stays nullable, because a judge may leave an unsupported submission unscored (DEC-24).
- **M5:** no index on `hackathons(state)`. There will be a handful of hackathons, so it would never be used.

Still open, for Phase 4: M7 (state transitions), M9 (helpers for per-user policies), M10 (`ON DELETE` and anonymisation), and the M1 check that a package's rubric is APPROVED.

## Must fix before CHECKPOINT 3

| ID | Finding | Planned fix |
|---|---|---|
| C1 | Supabase grants `anon` and `authenticated` access to every table in `public`, and RLS is deferred to Phase 4. Anyone holding the anon key could insert into `user_roles` and make themselves an ADMINISTRATOR. | In 0001, enable RLS on all 24 tables. Revoke all table privileges in `public` from `anon` and `authenticated`, including the default privileges. Phase 4 adds the policies. |
| H1 | Immutability can be bypassed in three ways: the table owner can run DISABLE or DROP TRIGGER, a session can set `session_replication_role=replica`, and nothing separates the roles. | Use `ENABLE ALWAYS TRIGGER` for every guard trigger. Document the two-role model: the migration owner, and an `app_backend` role with no UPDATE, DELETE or TRUNCATE on append-only tables. The hash chain detects owner tampering. |
| H2 | `guard_rubric_criteria` checks only the NEW parent, so a criterion can be moved out of an approved rubric. A plain SELECT also lets a criterion be added while a rubric is being approved. There is no TRUNCATE guard on `rubrics` or `rubric_criteria`. | Check the parents of both OLD and NEW rows, reading them with `FOR SHARE`. Pin `search_path`. Add `_no_truncate` triggers to both tables. |
| H3 | `guard_rubric` compares only five columns, and a DRAFT rubric can jump straight to SUPERSEDED. | Compare `to_jsonb(NEW) - 'state'` with `to_jsonb(OLD) - 'state'`. Allow from DRAFT only DRAFT or APPROVED. Pin `search_path`. |
| H4 | The database does not enforce the hash chain's continuity. | Add a BEFORE INSERT trigger on `audit_logs` that takes the same advisory lock and checks `sequence = head + 1` and `previous_hash = head.row_hash`. Add a UNIQUE `previous_hash` and hex-format checks. Run the append at READ COMMITTED, as the final step before commit. |
| H5 | A criterion can be scored twice. | Add UNIQUE(`evaluation_id`, `criterion_id`) and UNIQUE(`criterion_score_id`, `unit_id`). |
| H6 | The job-claim index does not suit the claim query. | Add a partial index on `(created_at, id)` WHERE `state = 'PENDING'`, matching `claim_next_job`. Add CHECK (`locked_by` IS NULL) = (`locked_until` IS NULL). Set `updated_at` on every update. |
| M1 | Rows can point at a team, package or rubric that belongs to a different parent. | Composite foreign keys: `submissions(team_id, hackathon_id)` and `evaluation_jobs(package_id, submission_id)`. Phase 4 adds a trigger checking that a package's rubric is APPROVED. |
| M2 | `package_hash` must be unique per prompt version. | The hash already covers `prompt_version` (`FrozenPackage` includes it). Add a test that proves this. |
| M3 | NUMERIC columns accept NaN, `final_score` has no 0 to 100 range, and Numeric(5,1) rounds silently. | Add CHECKs: finite values, `max_marks > 0`, `score >= 0`, `final_score` BETWEEN 0 AND 100, `share` between 0 and 1. The app quantizes scores before inserting. |

## Next, in Phase 3 or Phase 4

| ID | Finding | Plan |
|---|---|---|
| M4 | Five indexes duplicate the leading column of a unique key. | Remove `index=True` where a unique key already covers the column. Add `(user_id, team_id)` and `(judge_id, job_id)` indexes. |
| M5 | Missing lookup indexes. | Add `corrections(submission_id, corrected_at)`, `submissions(hackathon_id, state)`, `hackathons(state)`, a partial index on pending outbox rows, and `lower(email)` uniqueness. |
| M6 | Some log-like tables are still mutable. | Make `config_changes` append-only. Review `review_assignments`, `spot_checks` and `submission_files`. |
| M7 | The database does not enforce the job and submission state transitions. | Add a BEFORE UPDATE trigger generated from the domain transition tables (Phase 4). |
| M8 | Text checks are weak. | Justification length should ignore surrounding spaces (`btrim`). Add a `sha256` format check, outcome-shape checks, and `budget_cap >= 0`. |
| M9 | RLS will interfere with the trigger lookups. | Use SECURITY DEFINER helpers with a pinned `search_path` (Phase 4). |
| M10 | ON DELETE behaviour should be explicit. | Use RESTRICT for references into append-only data. Plan user anonymisation, and CASCADE only for profiles and roles. |
| L1 to L7 | Lease times, env.py options, UUID v7, downgrade, identifier lengths, enum check drift, the `sa` column name. | Use `clock_timestamp()` for leases. Add `compare_type` and `compare_server_default` in `env.py`. Add a test that identifiers stay within 63 characters. Add a test that the check constraints match the enums (it exists). |
