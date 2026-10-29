# Coach execution, date-scoped cancellation and local-day chat

## How a coach turn runs (`backend/app/ai.py` `chat`, `backend/app/agent_execution.py`)

1. **Decide**: a forced `plan_actions` function call classifies the message as `read_only`, `clarify` or `mutate`. It also lists each intended mutation with its tool, target, date and summary. The plan's response items (including reasoning) and a matching `function_call_output` stay in the input.
   - A malformed or missing plan is treated as `read_only`, so nothing is written.
   - `set_program` and `update_program_day` are dropped unless `long_term: true`.
   - `cancel_day` and `restore_day` without a valid `YYYY-MM-DD` switch the turn to `clarify`, and nothing runs.
2. **Execute**: the only tools offered are the read tools plus the planned mutation tools.
   - Each call is matched to one pending planned action. Unknown tools, invalid JSON, unplanned mutations, wrong dates and calls beyond the plan are rejected before any effects.
   - A repeated `call_id` runs and gets an answer only once.
   - Distinct calls with identical arguments, such as two equal sets, each match their own planned action.
3. **Verify**: before each mutation the service state is snapshotted. Afterwards it is read back (set count, meal row, override row, program day and so on). Each action ends up as `verified`, `noop` (already satisfied), `failed` or, if the run ended first, `unexecuted`.
   - When the tool raised an error, nothing was committed and one retry is allowed.
   - A readback mismatch is marked uncertain and never retried, so successful inserts can't repeat.
4. **Report**: `changed` is true only when a verified action actually changed state.
   - If every action is verified or `noop`, the model text is kept and a host receipt is appended.
   - Otherwise the reply is replaced by the host-derived report, which lists saved, already-satisfied, failed and unexecuted actions separately. The same happens for an empty reply, an exhausted final round or an interrupted turn.
   - If a later model call fails (quota or network) after effects were persisted, the turn is saved and returned with `interrupted: true` instead of a 502.
   - Read-only turns that claim changes get "（这次没有修改任何数据。）" appended.
   - Response fields added: `execution_status`, `interrupted`, `actions`, `rejected`. Logs contain only tool names and statuses.

## Date-scoped cancellation

- The `day_override` table holds one row per cancelled date. The weekly template is never touched.
- `cancel_day(date)` is idempotent.
  - An unlogged active session on that date is marked `cancelled`, not deleted.
  - A session with logged sets is refused.
  - Previous-day active sessions are not affected.
- `restore_day(date)` removes only that date's override.
- API:
  - `POST /api/days/{date}/cancel` and `DELETE /api/days/{date}/cancel`.
  - `GET /today` exposes `date`, `cancelled` and `cancel_reason`; `week[].cancelled` is also set.
  - `POST /today/start` is an explicit restart: it clears today's override and returns `day_restored`.
- `replan_session` of an unlogged old session now moves `date`, `day_index` and `program_id` together.

## Business dates

- `clock.py` holds the zone and a fixed per-request "now" in ContextVars.
- `require_user` first selects the user, then resolves the zone from the `X-Timezone` header (saved per user), the saved zone, or the default `Australia/Sydney`. It then binds the zone and request time. An invalid zone returns 400.
- The process TZ is never changed.
- New timestamps (`finished_at`, `set_log.created_at`, chat) are written as local wall time in the request zone. Legacy rows are not reinterpreted.
- Report `created_at` and `_minutes_ago` still compare in server time, which is consistent between the two.

## Chat by day

- `chat_message.day` is an additive column. The `coach` thread reads, writes, clears and builds AI context only for today's business date.
- Legacy rows (day NULL) and earlier days are kept but hidden.
- `session-<id>` threads ignore the date, so they continue across midnight.

## Automated checks

- `backend/tests/test_coach_execution.py` (AC-1)
- `backend/tests/test_day_lifecycle.py` (AC-2, AC-3, AC-4 backend)
- `app/src/test/java/com/example/evolve/data/ApiClientTimezoneTest.java`

## Manual acceptance (Android, not automated)

1. With the coach tab open, set the device clock to 23:59. Send a message and keep the tab visible past midnight: within a minute the list clears and shows the new day's (empty) chat.
2. Send a message at 23:59:50 so the reply arrives after midnight: the reply does not appear in the new day's list.
3. Change the device time zone (for example Sydney to Tokyo) and return to the app: the coach chat and the training page reload for the new local date.
4. Ask the coach "今天不练了": the training page shows today as cancelled and next week's same weekday is not. Tap "开始训练" to restore today.
5. In an in-session chat started before midnight, the conversation persists after midnight.
