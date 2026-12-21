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
   - A literal `exercise_id`, `meal_id` or `session_id` must already exist when the plan is made. An id that doesn't exist yet can only be a guess at a future row, so the plan becomes `clarify`.
   - The same happens if there are more than 20 actions.
2. **Validate and execute.** The host checks the plan before executing its steps in order. Valid proposals need no further model call. All model work ends before the first write.
   - A new full week, edits to distinct template weekdays, or edits to distinct dates can receive up to two correction requests per turn. Only one of these operations may be present in the batch. Records, active sessions and mixed commands follow the ordinary execution path.
   - Each round includes all remaining rejected drafts and their latest rule violations in one request. A date accepted in the first round stays fixed. Both rounds enforce the original limits on named movements and weights. The only available tool, `repair_plan_days`, returns exercise lists keyed by the host's slot numbers. It cannot change the original tool, target, day type or other dates. It has no write capability.
   - The host verifies the complete set of corrections before applying any to the draft. It checks the current plan, equipment and profile again, then checks the relevant revision inside the write transaction. Invalid corrections, conflicts, quota failures or a missed deadline cannot trigger a replay of the original batch.
   - Both rounds share the original 150-second model budget and each consumes the normal per-account quota. As soon as all dates pass, the server proceeds directly to execution. A verified correction appears in the final reply and the affected action carries `repair_reasons`.
   - A reference resolves only to the `produced` id of an earlier action the host has already verified. That id comes from diffing the host readback, not from the model's text. If the producing step fails, its dependants end `unexecuted`.
   - Actions on the same target (one exercise, meal, date, session, the program or the profile) run in plan order. `set_today_session` counts as the same target as any session or exercise edit, because it replaces unlogged exercises. If an earlier action on that target is permanently failed, the later one ends `unexecuted`.
   - Identical args in two planned actions run twice, once per action.
   - When answering a `read_only` turn, the model only gets the read tools (`get_exercise_history`, `get_meals`). A mutating tool, an unknown tool or invalid JSON is rejected without effects, and a repeated `call_id` runs once.
3. **Verify**: the affected scope is snapshotted before and after each call.
   - `effect` records an observed persisted change, independent of success.
   - The readback compares every requested field after service normalization: program days and names, session order, sets, reps, weight, rest, kind and notes, day_index and program_id, set weight, reps and RPE, meal nutrition and date, diet plan values, strength source and date, the equipment set, and the cancellation reason and date.
   - `set_today_session` compares the complete final ordered session against an expectation computed before the call, including every retained logged exercise and set id. Extra, missing or reordered exercises fail, and so does any lost logged set.
   - Fields the request did not ask to change must stay unchanged.
   - A readback mismatch is marked `uncertain` and never retried.
   - A transient tool failure can be retried once when the host has verified there was no effect. A rule violation stops the tool immediately.
   - If the pre-call snapshot can't be read, the call is not executed (retryable).
   - If the post-call snapshot or readback raises, the action is `failed`, `uncertain` and `changed`, so the client refreshes. It is never retried, so a committed insert can't be duplicated.
4. **Report**: in mutate turns the reply is generated only from the host receipts: saved and verified, already satisfied, not completed, not executed. The model writes no prose in these turns.
   - **Completion-claim recheck**: a read-only answer may claim a change, or the model may try to call a mutating tool while answering. Either means the model misread a change request as chat, so the host asks it once to plan again (`RECHECK_PROMPT`).
     - If the new plan is `mutate`, the host executes it and replies with the receipts, so the change really happens.
     - Otherwise the claim sentences are removed before the reply is forwarded, and an empty remainder becomes `这次没有改任何数据。要改的话，具体说一下改哪一项、改成什么。`
     - Ordinary replies carry no extra host text.
   - **Claim detection** (`ai._ACK`) matches completed-change statements only:
     - `已 / 帮你 / 给你 + 动词`
     - `动词 + 好了 / 上了 / 掉了 / 了`
     - `保存 / 同步 / 记录 + 到 / 在 / 进`
     - `搞定`, `算你完成`
     - English `logged / saved / updated / done …`
   - Nouns, suggestions and descriptions of existing data, such as `饮食记录`, `可以改成 62.5kg` or `周计划里周三安排了有氧`, are forwarded unchanged. `test_completion_claim_detection` pins both lists.
   - A plan with a dropped template change appends a hint on how to ask for a long-term change.
   - `changed` is true whenever an effect was observed, so the client refreshes.
   - `execution_status` is `completed`, `partial` (some ok or any effect), `failed`, `read_only` or `clarify`.
   - `interrupted` stays in the response for old clients and is always `false`.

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
  - single-call execution of valid edits, up to two corrections before the first write, protected targets, stale writes, malformed responses and quota failures
  - schema validation: unknown fields, wrong types, empty patches, guessed new ids
  - completion-claim detection and recheck: claim then mutate, eight alternate claims, coaching kept, mutation attempts while answering
  - whole-session expectations: omitted deletion, lost logged set, duplicate names
  - references: add then log, failed predecessor, duplicate names, invalid references
  - same-target ordering: retry before the later step, permanent failure, replan before session edits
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
