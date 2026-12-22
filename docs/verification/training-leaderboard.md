# Training volume leaderboard — TASK-0019

## 1.37 visual checks

Use synthetic participants or the current account on a physical device. Check a solo leader, a full podium, and a tie at the third position. The podium uses actual ranks and switches to equally styled rows for ties or limited space. The same participant appears only once. Check both light and dark appearances, large text, long display names and a fractional score. Tap a member for full details. The untrained section expands without a network request. Logged bodyweight sets remain visible alongside the other trained members. Verify that the current user is marked, previous-period movement is absent without history and the difference targets the next distinct score.

## Behavior

Open **Stats → 榜单** and select **日榜 / 周榜 / 月榜**. The initial period is the current week. Previous periods, pull-to-refresh and restored selection after rotation are supported. Weeks start Monday and months use calendar boundaries in the requesting device timezone. Every recorded set belongs to its stored training date, including late additions, consistently with existing statistics.

Capacity is the sum of **weight × reps**, in kg with two-decimal precision. Equal capacity receives competition ranks (1, 1, 3). Recorded bodyweight/timed sets qualify with zero kg; time/bodyweight are not converted to weight. Own rank and the current user’s row are highlighted.

Since 1.20.1, weekly/monthly rankings include all current configured owner/registered accounts. Accounts without eligible sets in the selected period have zero kg, zero sessions and zero sets, even if their database has not been initialized. Daily rankings still require an actual recorded set. Cancelled/future records never add capacity; removed accounts remain excluded. Zero-capacity users share the appropriate competition rank. No database is created for an unused peer.

**GET /api/leaderboard?period=week&offset=0** uses existing authentication and SQLite read-only peer connections. It does not create/migrate peer databases, call AI, change request database context or persist a leaderboard copy. Unreadable/corrupt existing databases return a retryable 503 instead of a partial ranking. As of 1.37 each entry contains the display name, built-in avatar identifier, current built-in title and its identifier, aggregate volume and counts, rank and `is_me`. The top-level `previous_rank` describes only the caller, and only if the caller logged sets in both periods. A BMI title requires a deliberate choice in the app. Changes to the underlying measurements clear an ineligible BMI title before the next board read. No account identifier, credential, profile, exercise or individual set is exposed. The leaderboard uses the current display name for all periods. Until the user edits it in My Profile, the owner appears as 主用户 and invited accounts use their registration label or a neutral fallback. Equal names remain separate entries.

Loading, empty and retry states are explicit. Changing periods clears stale rows and cancels earlier calls; generation and existing account checks reject late responses. Pausing cancels requests and returning refreshes the data.

## Validation on the published 1.19 baseline

The release branch starts at `cdfc034f84ce03134261f27116251c0fbe6f07ba` and preserves existing photo-meal and coach-review functionality. The release target is **1.20 / versionCode 22**. All test data is synthetic; no real training/diet records, credentials or production model calls are used.

| Check | Result |
|---|---|
| Backend syntax and isolated API smoke | PASS |
| Full isolated backend regressions | PASS — 189 tests, including 8 leaderboard behavior tests |
| Android debug build | PASS — JDK 21, SDK 36 and offline Gradle 8.13 |
| Android JVM tests | PASS — 38 tests, no failures/errors/skips |
| Android lint | PASS |
| Leaderboard API 36 emulator tests | PASS — 6 tests, individual identities checked with the project parser, no AndroidRuntime crash |
| Signed 1.20 release build | PASS — same signer as the previous official 1.19 APK; HTTPS server and empty built-in token verified |
| Workflow Spec validation / whitespace | PASS |
| Physical phone | User acceptance pending |

Backend cases cover multiple exercises/sessions, active/finished/cancelled/empty/zero-weight records, date boundaries, earlier periods, owner/current identity, tie precision, deleted sets/sessions, read-only legacy/missing peers, corruption, auth, public field allowlists and post-read account isolation.

The emulator checks cover Stats navigation, capacity/ties/own highlighting, period/history/rotation/refresh, empty/error/retry, stale response rejection, dark theme, landscape and 1.5× font. The standard Android runner is invoked directly with adb on an isolated temporary emulator. Its full event stream and crash log are checked; adb exit status alone is insufficient.

Use `python3 scripts/verify_project.py backend`, `backend-tests`, `android` and `android-test-apks`. Supply `EVOLVE_VERIFY_PYTHON` pointing to an existing environment with current dependencies. This host uses `/private/tmp/evolve-report-check-0017/bin/python`; no local dependency was installed. No timeout, isolation guard, assertion or check configuration was relaxed.

## Authorized rollout and evidence

The user explicitly authorized commit and deployment on 2026-12-11. The release used a separate worktree on branch `codex/training-leaderboard-1-20`. The primary checkout’s earlier uncommitted work and unrelated draft PRs are retained. This task does not authorize an automatic main merge.

Operational evidence, exact source/APK hashes, CI results, screenshots and the publication/rollback report are retained in ignored `AI_WORK/TASK-0019/` records. Rollout replaces code only, preserves the existing service configuration, retains previous code/package privately, switches APK before update metadata, and verifies public health, missing-token rejection and the complete download hash. Deployment tests do not query real user records.

No database schema or persistent aggregate store is added. Revert the task commit and publish a subsequent compatible version to roll back the feature. Aggregation is synchronous for the current small invited group; a larger deployment would need a separate aggregate store.

## 1.20.1 zero-training membership revision

The user requested weekly/monthly inclusion of untrained users for the current small test group. The release target is 1.20.1 / code 23, based on the published 1.20 commit d9da056. Earlier validation counts above are retained as historical evidence. This revision uses the established minimal verification policy from TASK-0018/f33166f: affected leaderboard behavior checks and necessary Android compilation only, with no emulator or full product suite. Runtime dependencies/schema remain unchanged. UI and actual account behavior await user device acceptance.

This revision's local code checks passed: 11 isolated leaderboard regressions and 81 selected verification-tool tests, plus the debug application build. The tool tests include mocked profile/CI cases; they are not full product checks. Unselected suites, JVM/lint expansion and emulators were not run. UI text and zero-row JSON stay compatible with existing models; the signed release build is recorded with the patch publication evidence.

User device acceptance:

1. Open the week/month board: an account without training in that period is present with 0 kg, 0 sessions and 0 sets.
2. Compare positive and zero users: positive capacity sorts first; zero capacity shares the next rank, or first place if everyone has zero.
3. Open the daily board: accounts without records for that date are absent, preserving the daily rule.
4. Record a group and refresh: the value/rank updates; deleting the last group returns week/month totals to zero.

No device result has been supplied; acceptance remains pending.
