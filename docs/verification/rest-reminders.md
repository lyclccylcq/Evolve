# Rest reminder verification (TASK-0004)

Device checks for the screen-off rest vibration fix. Use a synthetic workout (test server or dummy session); no real user data. Every status below starts as **NOT RUN**. Mark a row PASS or FAIL only after you run it on a real device, and record the device, Android version and date.

## What changed

- Rest expiry is delivered by `RestAlarm`. It sets an `ELAPSED_REALTIME_WAKEUP` alarm that targets the internal, non-exported `RestAlarmReceiver` through an explicit, immutable `PendingIntent`. The alarm wakes the CPU but not the screen. It is set once per rest, never once per second.
- The `TimerService` Handler tick (`uptimeMillis`) now only updates the display. It still acts as a fallback, and so does the training-page check.
- Alarm, tick and page all go through `RestAlarm.deliver` → `consume`. Each rest has a persisted deadline, generation token and boot count. Stale, duplicate, early and post-reboot events are rejected. Consumption is written with `commit()` before the alert is posted.
- Vibration uses `USAGE_ALARM` attributes (`VibrationAttributes` on API 33+, `VibrationEffect` plus `AudioAttributes` on API 26–32, and the legacy pattern plus `AudioAttributes` on API 24–25). DND still applies: whether alarms can break through is the user's DND setting. The alert channel itself has vibration turned off, so the device vibrates only once. A denied notification permission still lets the vibration happen.
- Settings → 训练计时 → 息屏准时提醒 (Android 12+) opens the system "Alarms & reminders" page. The row and the armed alarm are rechecked in `onResume`.

## Guarantees and limits

| Condition | Exact alarm access granted | Exact access denied / revoked |
|---|---|---|
| Ordinary screen-off (not idle) | `setExactAndAllowWhileIdle`, on time | `setAndAllowWhileIdle` plus a timeout-bounded `PARTIAL_WAKE_LOCK` (remaining + 10 s, max 30 min) during the countdown. Expected on time |
| Deep Doze | Fires while idle, but the system limits allow-while-idle alarms to about one per ~9 min per app. A second rest soon after the first may be late | Doze ignores wake locks. The inexact alarm may be deferred to a maintenance window, so **late delivery is expected** |
| OEM force-stop / "clear all" on aggressive ROMs | Alarms are removed. No reminder until the app is opened again | Same |
| Reboot | Alarms are cleared. The persisted boot count invalidates the old deadline | Same |

## Device matrix

Before starting: install the debug build, start a training session and set a short rest (for example 30–60 s). For Doze cases use `adb shell dumpsys deviceidle force-idle` with the screen off and unplugged (or `dumpsys battery unplug`). Afterwards run `adb shell dumpsys deviceidle unforce` and `dumpsys battery reset`.

| # | Case | Steps | Expected | Status |
|---|---|---|---|---|
| 1 | Screen off, exact granted | Start a 60 s rest, press power and wait without touching the device | Two short vibrations at about 60 s and the "休息结束" notification. The screen stays off | NOT RUN |
| 2 | Deep Doze, exact granted | Start a rest, screen off, `force-idle` | Vibration at the deadline (allow-while-idle) | NOT RUN |
| 3 | +30 s extension | Start a 30 s rest, tap "+30 秒" in the notification, then turn the screen off | One vibration at about 60 s, none at 30 s | NOT RUN |
| 4 | Skip | Start a rest, tap "跳过", screen off past the old deadline | No vibration | NOT RUN |
| 5 | Two consecutive rests | Finish a set (rest A runs out), log the next set (rest B), screen off for both | Exactly one vibration per rest. In deep Doze, B may be late because of the ~9 min allow-while-idle limit | NOT RUN |
| 6 | Switch to stopwatch | Start a rest, then start a timed exercise | No rest vibration. Stopwatch notification, pause/continue/完成 and the floating timer still work | NOT RUN |
| 7 | Exact access denied | Settings → 息屏准时提醒 → turn it off, return. Start a 60 s rest, screen off (not idle) | No crash. Row shows the "没有允许" text. Vibration at about 60 s through the wake-lock fallback | NOT RUN |
| 8 | Exact access denied + Doze | As 7, then `force-idle` | No crash. Vibration may be late (documented limit) | NOT RUN |
| 9 | Exact access revoked mid-rest | Start a rest, revoke "Alarms & reminders" in system settings (the system kills the app), reopen Evolve before the deadline | No crash. The rest is restored and re-armed under the same token. Exactly one vibration | NOT RUN |
| 10 | Process recreation | Start a 2 min rest, `adb shell am kill com.example.evolve` (or swipe away on stock Android), screen off | The alarm brings up the process. One vibration and the notification. Opening the app shows no rest | NOT RUN |
| 11 | Notifications denied | Revoke notification permission, start a rest, screen off | Vibration still happens, with no notification and no crash | NOT RUN |
| 12 | DND | Turn on DND with alarms disallowed, then with alarms allowed | Follows the user's DND alarm setting. The app does not override it | NOT RUN |
| 13 | Screen on, page visible | Stay on the training page until the rest ends | One vibration. The page returns to idle | NOT RUN |
| 14 | Reboot mid-rest | Start a long rest (e.g. 5 min), reboot, and open Evolve within the old rest's remaining time, while elapsed time since boot is still below the old deadline | No stale reminder and no restored rest. Saved timer state carries the boot count, and a different or unknown boot rejects the rest | NOT RUN |
| 15 | Foreground notification / floating timer | Rest and stopwatch with the app in background | Countdown and stopwatch display, actions and the floating timer behave as before | NOT RUN |

## Wake lock review checklist

- `Evolve:restCountdown`: held only while a rest is armed **and** exact access is unavailable. Always acquired with a timeout. Released on consume, cancel (skip, switch to stopwatch, rest end), re-arm with exact access and refresh with nothing armed.
- `Evolve:restAlert`: 3 s timeout, acquired only on a consumed (FIRE) delivery to cover the asynchronous vibration.
