# Coach execution, date-scoped cancellation and local-day chat

## How a coach turn runs (`backend/app/ai.py` `chat`, `backend/app/agent_execution.py`)

1. **Decide**: a forced `plan_actions` call classifies the turn as `read_only`, `clarify` or `mutate`. Each planned action carries its tool, its complete `args`, and a summary. The plan's response items (including reasoning) and a matching `function_call_output` stay in the input.
   - A malformed plan is treated as read-only.
   - `set_program` and `update_program_day` are dropped unless the action has `long_term: true`.
   - The whole plan becomes `clarify` and nothing executes if any action has missing or invalid required args. Invalid means ids that are not integers, a date that is not a valid `YYYY-MM-DD`, or an update with no fields.
   - The same happens if there are more than 20 actions.
2. **Bind**: an executed call must canonically equal a pending planned action's args. Canonical form means numbers are normalized, nulls dropped and dates normalized.
   - A different exercise_id, meal_id, session_id, day_index, date or value is rejected before any effects.
   - Unknown tools, invalid JSON and unplanned tools are rejected too.
   - A repeated `call_id` runs once.
   - Identical args in two planned actions run twice, once per action.
3. **Verify**: the affected scope is snapshotted before and after each call.
   - `effect` records an observed persisted change, independent of success.
   - The readback compares every requested field after service normalization: program days and names, session order, sets, reps, weight, rest, kind and notes, day_index and program_id, set weight, reps and RPE, meal nutrition and date, diet plan values, strength source and date, the equipment set, and the cancellation reason and date.
   - Fields the request did not ask to change must stay unchanged.
   - A readback mismatch is marked `uncertain` and never retried.
   - A tool exception is retryable once, but only when no effect was observed.
4. **Report**: in mutate turns the reply is generated only from the host receipts: saved and verified, already satisfied, not completed, not executed. The model's prose is never kept.
   - Read-only or clarify turns whose model text claims changes, or whose plan was malformed or dropped, get a host statement that nothing was modified.
   - `changed` is true whenever an effect was observed, so the client refreshes.
   - `execution_status` is `completed`, `partial` (some ok or any effect), `failed`, `read_only` or `clarify`.
   - If a model call fails after effects, the turn is persisted with partial receipts and `interrupted: true`.

## Date-scoped cancellation

- `day_override` holds one row per cancelled date. The weekly template is not touched.
- `cancel_day` is idempotent and takes `BEGIN IMMEDIATE` before its checks. It refuses a session that has logged sets and marks unlogged active sessions on that date `cancelled`.
- `log_set`, `add_exercise` and `replan_session` take the same lock and refuse to record into a cancelled session. A stale `exercise_id` therefore can't hide real sets.
- An explicit restart clears only the matching date, in the same transaction as the session write. This covers `set_today_session` (create, or replan including a prior-day unlogged session moved to today) and `/today/start` via `plan_today`. If creation or the replan fails, the cancellation is kept.
- `reset("sessions")` and `reset("all")` delete `day_override`.

## Time

- `clock.py` binds the zone and a fixed request "now" per request.
- New timestamps are absolute ISO instants with an offset (`finished_at`, `set_log.created_at`, chat, override).
- Legacy offset-free rows are interpreted as server-local time (how they were written) by `clock.parse_instant`. They are not shifted into the user zone and not rewritten.
- Set durations and the 16-hour recent-finish window compare parsed instants.

## Chat by day

- `chat_message.day` scopes the coach thread to today's business date. Legacy and earlier rows are retained but hidden.
- Session threads ignore the date, so they continue across midnight.

## Automated checks

- `backend/tests/test_coach_execution.py`: the chat flow, binding mismatches, effect tracking, and field-fault injection for every mutation family.
- `backend/tests/test_day_lifecycle.py`: cancellation and atomic restore, cancel-vs-record race, reset, time zones, DST, mixed legacy timestamps, chat isolation and the API.
- `app/src/test/java/com/example/evolve/data/ApiClientTimezoneTest.java`

## Manual acceptance (Android, not automated)

1. With the coach tab open, set the device clock to 23:59. Send a message and keep the tab visible past midnight: within a minute the list clears and shows the new day.
2. Send a message at 23:59:50 so the reply arrives after midnight: the reply does not appear in the new day's list.
3. Change the device time zone and return to the app: the coach chat and the training page reload for the new local date.
4. Ask the coach "今天不练了": today shows as cancelled and next week's same weekday is unaffected. Tapping "开始训练" restores today.
5. An in-session chat started before midnight persists after midnight.
