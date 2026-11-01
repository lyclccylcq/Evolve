# Coach execution, date-scoped cancellation and local-day chat

## How a coach turn runs (`backend/app/ai.py` `chat`, `backend/app/agent_execution.py`)

1. **Decide**: a forced `plan_actions` call classifies the turn as `read_only`, `clarify` or `mutate`. Each planned action carries its tool, its complete `args`, and a summary. The plan's response items (including reasoning) and a matching `function_call_output` stay in the input.
   - The plan call also lists every tool definition, so the model sees each tool's field names and types. `tool_choice` still forces `plan_actions`.
   - A malformed plan is treated as read-only.
   - `set_program` and `update_program_day` are dropped unless the action has `long_term: true`.
   - The whole plan becomes `clarify` and nothing executes if any action's args fail the tool's own parameter schema. Failures include:
     - unknown fields at any depth, for example `target_weight` or an exercise `tempo`
     - wrong types or enum values
     - missing required fields
     - a date that is not a valid `YYYY-MM-DD`
     - an update with no real field, for example only an id, or only `null` values
     - an empty profile or equipment change
   - `null` means "not given": `rpe`, `notes` and `position` keep their optional meaning, and `""` still clears a profile field.
   - A later action can use a record an earlier action creates by writing `{"from_action": N}` in place of `exercise_id`, `meal_id` or `session_id`. N must point to an earlier action whose tool produces that kind of id: `add_session_exercise`, `log_meal` or `set_today_session`.
   - The same happens if there are more than 20 actions.
2. **Bind**: an executed call must canonically equal a pending planned action's args. Canonical form means numbers are normalized, nulls dropped and dates normalized.
   - A different exercise_id, meal_id, session_id, day_index, date or value is rejected before any effects.
   - Unknown tools, invalid JSON and unplanned tools are rejected too.
   - A repeated `call_id` runs once.
   - Identical args in two planned actions run twice, once per action.
   - References resolve only to the `produced` id of an earlier action the host has already verified. That id comes from diffing the host readback, not from the model's text. The call may carry that id or echo `{"from_action": N}` unchanged; either way the host's id is executed.
   - A guessed id, the wrong existing id, or any call made before the producing step is verified is rejected. If the producing step fails, its dependants end `unexecuted`.
   - Actions on the same target (one exercise, meal, date, session, the program or the profile) run in plan order. `set_today_session` counts as the same target as any session or exercise edit, because it replaces unlogged exercises. A later action is rejected while an earlier one on that target is not verified or noop. Once the earlier action is permanently failed, the later one ends `unexecuted`, so a stale retry can never overwrite a later value.
3. **Verify**: the affected scope is snapshotted before and after each call.
   - `effect` records an observed persisted change, independent of success.
   - The readback compares every requested field after service normalization: program days and names, session order, sets, reps, weight, rest, kind and notes, day_index and program_id, set weight, reps and RPE, meal nutrition and date, diet plan values, strength source and date, the equipment set, and the cancellation reason and date.
   - `set_today_session` compares the complete final ordered session against an expectation computed before the call, including every retained logged exercise and set id. Extra, missing or reordered exercises fail, and so does any lost logged set.
   - Fields the request did not ask to change must stay unchanged.
   - A readback mismatch is marked `uncertain` and never retried.
   - A tool exception is retryable once, but only when no effect was observed.
   - If the pre-call snapshot can't be read, the call is not executed (retryable).
   - If the post-call snapshot or readback raises, the action is `failed`, `uncertain` and `changed`, so the client refreshes. It is never retried, so a committed insert can't be duplicated.
4. **Report**: in mutate turns the reply is generated only from the host receipts: saved and verified, already satisfied, not completed, not executed. The model's prose is never kept.
   - In read-only and clarify turns, every sentence of model text that reads like an acknowledgement is dropped. That covers recorded, saved, updated, done, synced, `已…` and the English equivalents. The rest of the coaching is kept.
   - The host then always appends `（这一轮没有修改任何数据。）`. A false acknowledgement that slips past the sentence filter is therefore still contradicted by a host statement.
   - Malformed, dropped or rejected plans add a hint on how to ask for the change.
   - `changed` is true whenever an effect was observed, so the client refreshes.
   - `execution_status` is `completed`, `partial` (some ok or any effect), `failed`, `read_only` or `clarify`.
   - If a model call fails after effects, the turn is persisted with partial receipts and `interrupted: true`.

## Date-scoped cancellation

- `day_override` holds one row per cancelled date. The weekly template is not touched.
- `cancel_day` is idempotent and takes `BEGIN IMMEDIATE` before its checks. It refuses a session that has logged sets and marks unlogged active sessions on that date `cancelled`.
- `log_set`, `add_exercise`, `update_exercise`, `remove_exercise`, `delete_set`, `finish_session` and `replan_session` take the same lock and refuse to change a cancelled session. A stale `exercise_id` or `session_id` cached in the app can't hide real sets. It also can't edit a hidden cancelled session, or mark one done while the date stays cancelled.
  - Restoring the date does not reopen that session; the user starts a new one.
- `replan_session` takes the write lock before it reads anything: the session, its logged rows, and the prior-day identity check (`keep_logged_day`). A set committed just before the lock is therefore seen and kept.
  - A prior-day session that has just gained a set is refused. It keeps its date, `day_index`, title and the set, and today's cancellation is unchanged.
- Each planned exercise is paired one-to-one, in order, with a logged exercise of the same name (`services.match_logged`). Duplicate-named logged exercises are all kept, with their sets.
- An explicit restart clears only the matching date, in the same transaction as the session write. This covers `set_today_session` (create, or replan including a prior-day unlogged session moved to today) and `/today/start` via `plan_today`. If creation or the replan fails, the cancellation is kept.
- `reset("sessions")` and `reset("all")` delete `day_override`.

## Time

- `clock.py` binds the zone and a fixed request "now" per request.
- New timestamps are absolute ISO instants with an offset (`finished_at`, `set_log.created_at`, chat, override).
- Legacy offset-free rows are interpreted as server-local time (how they were written) by `clock.parse_instant`. They are not shifted into the user zone and not rewritten.
- Set durations and the 16-hour recent-finish window compare parsed instants.
- The window start is computed by subtracting 16 hours from "now" in UTC, not in local wall time. Across DST it is therefore 16 real hours.

## Chat by day

- `chat_message.day` scopes the coach thread to today's business date. Legacy and earlier rows are retained but hidden.
- Session threads ignore the date, so they continue across midnight.

## Automated checks

- `backend/tests/test_coach_execution.py`:
  - the chat flow, binding mismatches and effect tracking
  - field-fault injection for every mutation family
  - schema validation: unknown fields, wrong types, empty patches
  - alternate false acknowledgements in read-only replies
  - whole-session expectations: omitted deletion, lost logged set, duplicate names
  - references: add then log, literal echo, failed predecessor, duplicate names, guessed or wrong id
  - same-target ordering with a stale retry
  - pre- and post-write snapshot failures
- `backend/tests/test_day_lifecycle.py`:
  - cancellation and atomic restore
  - the cancel-vs-record race
  - cached edit, remove and finish on a cancelled session
  - fixed interleavings, where another connection commits just before the lock: replan vs log, prior-day identity, cancel vs finish or edit, finish vs cancel
  - duplicate-name replan
  - reset, time zones and DST, including the 16-hour window across DST start and end
  - mixed legacy timestamps
  - chat isolation and the API
- `app/src/test/java/com/example/evolve/data/ApiClientTimezoneTest.java`

## Manual acceptance (Android, not automated)

1. With the coach tab open, set the device clock to 23:59. Send a message and keep the tab visible past midnight: within a minute the list clears and shows the new day.
2. Send a message at 23:59:50 so the reply arrives after midnight: the reply does not appear in the new day's list.
3. Change the device time zone and return to the app: the coach chat and the training page reload for the new local date.
4. Ask the coach "今天不练了": today shows as cancelled and next week's same weekday is unaffected. Tapping "开始训练" restores today.
5. An in-session chat started before midnight persists after midnight.
