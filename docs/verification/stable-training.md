# Stable prescriptions and report-driven training data

Code: `backend/app/training_review.py`, `ai.plan_today`, `ai.generate_report`, `main._finish`. Tests: `backend/tests/test_stable_training.py`, `app/src/test/java/com/example/evolve/data/ModelsJsonTest.java`.

## Starting a session (`POST /today/start` → `ai.plan_today`)

- Start copies the saved weekly prescription for today, exercise by exercise, in the saved order. It makes no model call and never writes the program. Read paths (`/today`, `/program`, coach context) don't write it either.
  - Each copied exercise records `prescription_sig`: a hash of program id, name, kind, sets, reps and template weight. It also records `target_source = template`.
  - The same prescription on two weekdays (Mon and Fri bench 3×8 @60) shares one signature.
- If an adopted next target matches the signature, its weight is used and the exercise records `target_source = adopted` and `next_target_id`. The session notes list the raise, for example `按规则加重：杠铃卧推 60→61.5kg`.
- Days that don't come from the template use one fixed session (`training_review.LIGHT_SESSION`: warmup, elliptical, plank):
  - a rest day, titled `休息日加练：…`
  - a second start on a day already trained, titled `加练：…`
- Legacy cycle programs are laid out as a fixed week on read (`weekly_view`, flagged `legacy_cycle`). The stored rows are not rewritten.
- No program returns 404 with "先去「教练」…让它制定一周计划".
- A repeated start returns the active session, and a cancelled day is restored only by an explicit start (TASK-0005 behaviour, unchanged).
- Adjusting today still goes through the coach's verified `set_today_session`, and a long-term change through `set_program` / `update_program_day`.
  - The coach replanning a session, or the API or coach editing an exercise's targets, clears `prescription_sig`. `target_source` becomes `edited` or empty, so those sessions never count as evidence.

## Facts (`training_review.sync_session`)

- Facts sync runs when a session is finished and after every later correction to a done session: log or delete a set, add, remove or edit an exercise, through the API or a coach tool. Sync does not depend on the AI. A sync failure is logged and never fails the training write.
- One write transaction reads the session and computes a data revision: a hash of date, status, and each exercise's targets, signature and sets. The same revision is a no-op. A new revision does the following:
  - rewrites `set_performance`: one row per logged set of a strength or core exercise, with weight, reps, RPE, set index, session, exercise and set ids, business date, target and revision. Warmup and cardio sets are durations and are skipped.
  - updates `strength` from the top set (same weight/reps/prev/source semantics as before). It is never updated from a target.
  - re-checks targets that used this session as evidence, then evaluates progression.
  - writes `session_review`: revision, sync time and the per-exercise evaluation.
  - refreshes `weekly_review` for the ISO week: sessions, strength sets, volume, cardio minutes, per-exercise sets, volume and best set, the previous week and best-set trends.
- Reports (`ai.generate_report`):
  - The data revision is stored on the `pending` row when generation starts.
  - `services.save_report` writes only to that pending revision. A newer generation makes the older one `superseded`.
  - If the data changed during generation, the report is saved as `outdated`, so the app regenerates it.
  - A failed report leaves the facts intact.
  - The report ends with a host-written block, **数据更新（按实际记录）** and **下次目标**, that separates the targets that were adopted from those that were kept, with reasons. It also states that the report's other suggestions were not adopted. Report prose is never parsed.

## Progression rule `progression-v1` (product default, not a physiological claim)

A weight increase is adopted for an exercise only if all of these hold:

- The exercise is a strength exercise.
- The two most recent completed sessions carry its current template signature. A changed template, or an edited or coach-planned session, doesn't count.
- Both used the same positive prescribed weight, set count and rep prescription.
- The rep target parses to a fixed upper bound (`8`, `8-10` → 10). Seconds or `力竭` don't count.
- In both sessions, every planned set is logged, and every logged set has weight ≥ the prescription, reps ≥ the upper bound, and an RPE that is present and ≤ 8.
- The prescribed weight is the currently effective one. Sessions at a superseded weight can't trigger another increase.
- No target exists yet for this exercise in the ISO week of the latest session. `UNIQUE(exercise, iso_week)` backs this up.
- The increment `floor(weight × 0.025 / 0.25) × 0.25` is at least 0.25 kg.

When the rule passes:

- A `next_target` row is stored with the new weight, previous weight, rule, ISO week, template signature, and both source sessions with their revisions. The previous active target for that signature becomes `superseded`.
- It applies only to sessions created later with a matching signature. Active and historical sessions and the template are never rewritten.
- If a later correction to a source session breaks the evidence, the target becomes `revoked`. Sessions that already used it keep their snapshot.
- `set_program` / `update_program_day` mark targets whose signature is no longer in the template `invalidated`.
- If the evidence is insufficient, the target stays as it is and the reason is stored in `session_review.detail`.

## API (all additive)

- `GET /strength` (and the PUT/DELETE responses) adds `last_session_date`, `last_sets` [{weight, reps, rpe}] and `next_target` {weight, previous_weight, rule_text, created_at, sources, …}.
- `GET /sessions/{id}/review` returns the revision, current revision, `synced`, per-set performance, evaluations and the targets this session contributed to.
- `GET /review/week?offset=0` returns the weekly summary.
- Session exercises add `prescription_sig`, `target_source` and `next_target_id`.
- Old clients ignore the new fields. The new client tolerates their absence (`ModelsJsonTest`).
- `reset("sessions")` clears facts, reviews, weekly summaries and targets. `reset("plans")` clears targets.

## Android

- The strength list shows the last session's sets (`60×8 · 60×8 · 60×8 RPE8`) and an adopted next target (`下次 61.5 kg（原来 60 kg，按实际记录自动加重）`).
- The log-set sheet marks an adopted target (`按上两次的记录加重`).
- Prefill stays: the last logged set, or the target for the first set, which is also correct after an undo.

## Manual acceptance (device, not automated)

1. With a weekly plan that has bench 3×8 @60, start a session on a strength day. The exercises match the plan exactly, and starting again returns the same session.
2. Log 3 sets at 60×8 with RPE ≤ 8 on two plan days, finishing each. The strength list shows the last sets and "下次 61.5 kg", and the report's 下次目标 says 已采用.
3. Start the next session with that exercise: the target shows 61.5 kg with the 加重 hint, and the earlier sessions still show 60 kg.
4. After finishing, add a set with RPE 9 to the evidence session. The target disappears, and the report becomes outdated and regenerates.
5. On a rest day, tap start: you get the fixed light session.
