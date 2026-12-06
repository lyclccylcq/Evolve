# Rest reminder verification (TASK-0004)

Device checks for the screen-off rest vibration fix. Use a synthetic workout (test server or dummy session); no real user data. Every status below starts as **NOT RUN**. Mark a row PASS or FAIL only after you run it on a real device, and record the device, Android version and date.

## Follow-up to 1.15 on 2026-12-05

The published 1.15 APK still declares only `SCHEDULE_EXACT_ALARM`. The pending permission and reminder changes in the main workspace were excluded from the photo-question release. This was verified against the actual signed APK. The user reports that vibration starts only after waking the screen, on a Redmi K70. No physical phone is connected to the host.

The current fix uses Android's `setAlarmClock` for each user-started rest. This schedules a visible system alarm and allows the system to leave Doze for delivery. The system can show an alarm icon during the rest. Countdown state remains based on `elapsedRealtime`; the protected `TIME_SET` system broadcast recalculates the wall-clock trigger from the remaining duration. `MY_PACKAGE_REPLACED` re-arms an active saved rest after app upgrade, including the migration from the old alarm path. [Android alarm scheduling](https://developer.android.com/develop/background-work/services/alarms), [Doze behavior](https://developer.android.com/training/monitoring-device-state/doze-standby), [time-change broadcasts](https://developer.android.com/develop/background-work/background-tasks/broadcasts/broadcast-exceptions).

TimerService promotes itself in onCreate before processing queued actions. This covers a rest ending or being skipped before the service receives its start command. The short alert wake lock is acquired before consuming the deadline and releasing the countdown lock. It covers the asynchronous vibration request and expires after 3 seconds. Stale deliveries release it immediately. The receiver keeps its broadcast active for one second with `goAsync` while the roughly 480 ms vibration completes, then finishes it. Each delivered generation is recorded independently, so tests cannot mistake an older reminder for the current one. [Broadcast receiver lifetime](https://developer.android.com/reference/android/content/BroadcastReceiver#goAsync()). Reminder logs contain only generation, timing and screen state.

### Android emulator acceptance for 1.16

| Case | Evidence | Status |
|---|---|---|
| Signed APK contains the new alarm permissions | APK permission dump | PASS (API 36 emulator / release inspection) |
| Screen off, TimerService absent | Instrumented alarm delivery and vibrator log | PASS (API 36 emulator / release inspection) |
| Two consecutive short rests in forced Doze | Instrumented generation and delivery timestamps | PASS (API 36 emulator / release inspection) |
| Extension, stale delivery and cancellation | Unit and instrumented regressions | PASS (API 36 emulator / release inspection) |
| System time changes | Pure deadline conversion and receiver integration | PASS (API 36 emulator / release inspection) |
| Process dies before expiry | Host kills the synthetic app process and observes the alarm with screen off | PASS (API 36 emulator / release inspection) |
| Notifications denied | Actual alarm and vibration request while no notification is permitted | PASS (API 36 emulator / release inspection) |

The final acceptance suite includes 24 reminder JVM tests and 7 Android instrumented tests. The instrumentation log is also checked for process crashes, even when JUnit prints an OK summary. A quick-start/skip regression covers foreground-service startup racing with timer completion. The process-death probe delivered generation 67 while the display remained Asleep, 169 ms after the deadline, with notification permission denied. VibratorManager recorded both pulses as a finished ALARM effect. The 1.15 control remained ARMED after its deadline with the process killed and the device in deep idle. Its 35 s timer had a 26.243 s inexact window. Full evidence is retained under the ignored `AI_WORK/TASK-0009-codex/` directory.

Emulator evidence can verify Android service delivery and vibration requests. Physical vibration and the user's K70 system behavior require phone confirmation. Historical physical-device rows below remain NOT RUN until actually observed.

## Follow-up to 1.14: "sometimes no vibration when locked"

The device report came after 1.14 shipped. No device was attached while this was fixed, so the failure was not reproduced. The cause below comes from the code and the platform rules, and it is the most likely cause rather than a proven one.

- **Cause.** 1.14 declared only `SCHEDULE_EXACT_ALARM`. From Android 14 that permission is denied by default for apps targeting 13 or higher, including when an update first asks for it. Unless the user allowed it under 设置 → 训练计时 → 息屏准时提醒, or exempted Evolve from battery optimization (which also passes `canScheduleExactAlarms()`), every rest used `setAndAllowWhileIdle`, which AOSP may defer by up to 75% of the time remaining (a 90 s rest can fire as late as about 157 s). The Android docs only promise delivery within an hour.
- **How to confirm on a phone still running 1.14.** Open that settings row. If it says 没有允许「闹钟和提醒」, this cause applies to that phone. If it says 已允许, the phone was already on the exact path, so look at OEM deferral or the vibrator using "Reading a failure" below.
- **Why it was intermittent.** On time depended on the wake lock and the `TimerService` tick, and these do not always run. If the set's server response arrives after the screen is locked, `startForegroundService` can be refused, and `TimerService.sync` swallows the error. Then there is no tick, and the wake lock of a cached process may be disabled. An OEM freeze or a process kill has the same effect.
- **Fix.** Declare `USE_EXACT_ALARM`, which is granted at install and cannot be revoked (Android 13+), and limit `SCHEDULE_EXACT_ALARM` to API 32 and below. Hold the countdown wake lock whenever a rest is armed, so users on Android 14+ keep the tick path alongside the alarm. Send the alarm broadcast with `FLAG_RECEIVER_FOREGROUND`.
- **Policy limit.** Google Play allows `USE_EXACT_ALARM` only for alarm and calendar apps. Evolve is distributed from its own server. A Play listing would need this changed.
- **Not the cause, per AOSP.** `USAGE_ALARM` is allowlisted for background processes and battery saver, and silent mode does not suppress it. The vibration does not depend on the notification channel or on notification permission. The wake lock and `consume` logic only affect timing and duplicates.
- **Not fixed.**
  - A rest starts only after the server responds to the logged set. If the request fails, or the process is frozen before the response arrives, no alarm exists yet and nothing vibrates.
  - The stopwatch "target reached" alert has no alarm path.
  - OEM force-stop and auto-start policies remain outside the app's control.

### Lock-screen acceptance (run these first)

Install the debug build and use a 60 s rest. Each run should show one double pulse at about 60 s. To read each result, open 设置 → 训练计时 → 息屏准时提醒: the last line says how the most recent reminder arrived and how late it was. With adb, also run `adb logcat -s EvolveRest` and, after the pulse, `adb shell dumpsys vibrator_manager` (find the latest alarm-usage entry and its status).

Check first: `adb shell dumpsys package com.example.evolve | grep EXACT_ALARM` should show `USE_EXACT_ALARM: granted=true` on Android 13+. While a rest runs, `adb shell dumpsys alarm | grep -A3 com.example.evolve` should show `window=0` with an `exactAllowReason` other than `not-applicable`. Exact wording can vary by Android version.

| # | Case | Steps | Expected | Status |
|---|---|---|---|---|
| A | Screen just off | Log a set so the rest starts, press power at once, leave the phone untouched | Pulse at about 60 s. Settings line says 闹钟送达 or 计时服务或训练页送达, 准时 | NOT RUN |
| B | Locked before the response | Turn on a slow network or log the set and press power immediately. Rest must start after the lock (no countdown notification is acceptable) | Pulse at about 60 s after the rest started. Settings line says 闹钟送达, 准时 | NOT RUN |
| C | Doze after minutes off | Use a 5 min rest and keep the screen off, unplugged and still. With adb: `adb shell dumpsys battery unplug`, screen off, `adb shell dumpsys deviceidle force-idle`. Afterwards `adb shell dumpsys deviceidle unforce` and `adb shell dumpsys battery reset` | Pulse at about 5 min. Settings line says 准时 | NOT RUN |
| D | Notifications denied | `adb shell pm revoke com.example.evolve android.permission.POST_NOTIFICATIONS` or use system settings, then repeat A | Pulse at about 60 s, no notification, no crash | NOT RUN |
| E | Exact alarm denied, Android 12 only | Settings → 息屏准时提醒 → turn "Alarms & reminders" off, repeat A. On Android 13+ this cannot be denied: confirm the row has no arrow and tapping it does nothing | Android 12: no crash, row shows 没有允许, pulse may be late and the settings line reports how late | NOT RUN |

Reading a failure:

- Settings line says 准时 but nothing was felt: the alert ran, so check the vibrator. Look at the `dumpsys vibrator_manager` status (`IGNORED_*`), `adb shell settings get system alarm_vibration_intensity`, DND alarm settings, and whether the two short pulses are simply too weak to feel in a pocket.
- Settings line says 晚了 or shows an older result: the alarm arrived late or not at all. Compare with `dumpsys alarm` and check OEM battery settings, such as 省电策略 and auto-start on Xiaomi. If exact alarms are still deferred on that ROM, the next option is `setAlarmClock`, which the docs say is never adjusted and leaves low-power modes, at the cost of an alarm icon in the status bar during rests.

## What changed

- Rest expiry is delivered by `RestAlarm`. It sets an alarm-clock event targeting the non-exported `RestAlarmReceiver` through an explicit, immutable `PendingIntent`. Only the protected system time-change action is accepted implicitly. The app requests vibration without explicitly turning on the screen. It sets one alarm per rest.
- The `TimerService` Handler tick (`uptimeMillis`) updates the display. It is also the second delivery path, kept running with the screen off by the countdown wake lock, and the training page has its own check.
- Alarm, tick and page all go through `RestAlarm.deliver` → `consume`. Each rest has a persisted deadline, generation token and boot count. Stale, duplicate, early and post-reboot events are rejected. Consumption is written with `commit()` before the alert is posted.
- Vibration uses `USAGE_ALARM` attributes (`VibrationAttributes` on API 33+, `VibrationEffect` plus `AudioAttributes` on API 26–32, and the legacy pattern plus `AudioAttributes` on API 24–25). DND still applies: whether alarms can break through is the user's DND setting. The alert channel itself has vibration turned off, so the device vibrates only once. A denied notification permission still lets the vibration happen.
- Settings → 训练计时 → 息屏准时提醒 (Android 12+) shows whether exact alarms are available and how the last reminder arrived. On Android 12 it opens the system "Alarms & reminders" page. On Android 13+ the permission is granted at install, so it opens the page only if the system still reports no access. The row and the armed alarm are rechecked in `onResume`.

## Guarantees and limits

A timeout-bounded `PARTIAL_WAKE_LOCK` (remaining + 10 s, max 30 min) is held during every countdown, in both columns.

| Condition | Exact alarm available (Android 13+ by default, Android 12 unless revoked) | Exact access denied (Android 12 revoked by the user, or a ROM that does not honor `USE_EXACT_ALARM`) |
|---|---|---|
| Ordinary screen-off (not idle) | `setAlarmClock`, delivered through the system alarm-clock path | `setAndAllowWhileIdle`, deferrable by up to 75% of the time remaining. On time only if the tick keeps running |
| Deep Doze | The system can leave idle to deliver the visible alarm-clock event; verify consecutive rests | Doze may ignore the wake lock, and the inexact fallback may be deferred, so **late delivery is expected** |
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
| 5 | Two consecutive rests | Finish a set (rest A runs out), log the next set (rest B), screen off for both | Exactly one vibration per rest | NOT RUN |
| 6 | Switch to stopwatch | Start a rest, then start a timed exercise | No rest vibration. Stopwatch notification, pause/continue/完成 and the floating timer still work | NOT RUN |
| 7 | Exact access denied (Android 12 only) | Settings → 息屏准时提醒 → turn it off, return. Start a 60 s rest, screen off (not idle) | No crash. Row shows the "没有允许" text. Vibration at about 60 s through the wake-lock fallback | NOT RUN |
| 8 | Exact access denied + Doze (Android 12 only) | As 7, then `force-idle` | No crash. Vibration may be late (documented limit) | NOT RUN |
| 9 | Exact access revoked mid-rest (Android 12 only) | Start a rest, revoke "Alarms & reminders" in system settings (the system kills the app), reopen Evolve before the deadline | No crash. The rest is restored and re-armed under the same token. Exactly one vibration | NOT RUN |
| 10 | Process recreation | Start a 2 min rest, `adb shell am kill com.example.evolve` (or swipe away on stock Android), screen off | The alarm brings up the process. One vibration and the notification. Opening the app shows no rest | NOT RUN |
| 11 | Notifications denied | Revoke notification permission, start a rest, screen off | Vibration still happens, with no notification and no crash | NOT RUN |
| 12 | DND | Turn on DND with alarms disallowed, then with alarms allowed | Follows the user's DND alarm setting. The app does not override it | NOT RUN |
| 13 | Screen on, page visible | Stay on the training page until the rest ends | One vibration. The page returns to idle | NOT RUN |
| 14 | Reboot mid-rest | Start a long rest (e.g. 5 min), reboot, and open Evolve within the old rest's remaining time, while elapsed time since boot is still below the old deadline | No stale reminder and no restored rest. Saved timer state carries the boot count, and a different or unknown boot rejects the rest | NOT RUN |
| 15 | Foreground notification / floating timer | Rest and stopwatch with the app in background | Countdown and stopwatch display, actions and the floating timer behave as before | NOT RUN |

## Wake lock review checklist

- `Evolve:restCountdown`: held while a rest is armed, with or without exact access. Always acquired with a timeout. Released on consume, cancel (skip, switch to stopwatch, rest end) and refresh with nothing armed.
- `Evolve:restAlert`: 3 s timeout, acquired before consumption so CPU protection overlaps the countdown lock. Stale deliveries release it immediately; an actual alert keeps it through the asynchronous vibration.
