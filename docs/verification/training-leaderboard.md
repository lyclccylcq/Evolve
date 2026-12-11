# Training volume leaderboard — TASK-0019

## Behavior

Open **Stats → 榜单** and select **日榜 / 周榜 / 月榜**. The initial period is the current week. Previous periods, pull-to-refresh and restored selection after rotation are supported. Weeks start Monday and months use calendar boundaries in the requesting device timezone. Every recorded set belongs to its stored training date, including late additions, consistently with existing statistics.

Capacity is the sum of **weight × reps**, in kg with two-decimal precision. Equal capacity receives competition ranks (1, 1, 3). Recorded bodyweight/timed sets qualify with zero kg; time/bodyweight are not converted to weight. Own rank and the current user’s row are highlighted.

Only configured owner/registered accounts with at least one recorded set in the selected period qualify. Empty starts, cancelled sessions, future training dates, missing databases and removed accounts’ orphan files are excluded. Membership is not frozen: a newly recorded eligible account appears automatically.

**GET /api/leaderboard?period=week&offset=0** uses existing authentication and SQLite read-only peer connections. It does not create/migrate peer databases, call AI, change request database context or persist a leaderboard copy. Unreadable/corrupt existing databases return a retryable 503 instead of a partial ranking. Only nickname, aggregate capacity/counts, rank and `is_me` are returned. No account identifier, credential, profile, exercise or individual set is exposed. Legacy accounts without a nickname receive a neutral label; the owner is 主用户.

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

The user explicitly authorized commit and deployment on 2026-12-11. The release worktree is `/Users/yukina/.codex/worktrees/training-leaderboard-release/Evolve`, branch `codex/training-leaderboard-1-20`. The primary checkout’s earlier uncommitted work and unrelated draft PRs are retained. This task does not authorize an automatic main merge.

Operational evidence, exact source/APK hashes, CI results, screenshots and the publication/rollback report are retained in ignored `AI_WORK/TASK-0019/` records. Rollout replaces code only, preserves the existing service configuration, retains previous code/package privately, switches APK before update metadata, and verifies public health, missing-token rejection and the complete download hash. Deployment tests do not query real user records.

No database schema or persistent aggregate store is added. Revert the task commit and publish a subsequent compatible version to roll back the feature. Aggregation is synchronous for the current small invited group; a larger deployment would need a separate aggregate store.
