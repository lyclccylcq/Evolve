# Account recovery and first-use guide (TASK-0010)

Use only an isolated emulator and synthetic local accounts. Never read production credentials, user databases or invitation files for these checks.

## Product behavior

- A welcome screen offers invitation signup and login with an existing access token. An invite creates an account; the same token restores the same server database. Losing a token requires administrator recovery for the original user ID.
- Login verifies GET profile before saving the session. A failed login leaves the previous session intact. Signup is retained in a ViewModel across rotation and is never automatically repeated after process restoration.
- Server address and token are committed together in excluded authentication preferences. Existing preferences migrate without account recreation. Explicit sign-out prevents debug or legacy fallback credentials from reappearing.
- Sign-out requires acknowledgement that the token is saved. It retains server data, cancels local requests/timers/notifications, and clears camera drafts. Previously scheduled callbacks and delayed equipment saves are checked against the original account.
- New users get an actionable guide: copy the token, edit profile, choose equipment, talk with the coach, or open today's training. Existing users can open it from Settings without an automatic upgrade interruption.

## Validation

| Check | Result |
|---|---|
| Project Android debug build, JVM tests and lint | PASS |
| Signup rotation, invitation errors, validated login and logout/relogin | PASS — isolated API 36 emulator, synthetic HTTP accounts |
| Account callback and delayed equipment isolation | PASS — old callback rejected and no equipment write to the next account |
| Guide destinations and legacy account migration | PASS — direct navigation and original credential retained |
| Existing rest-reminder Android regressions | PASS — 7 instrumented tests |
| Portrait, landscape and large-font visual inspection | PASS — 6 screenshots inspected, font scale 1.0 / 1.5 |
| Physical Redmi K70 | NOT RUN |

Evidence is retained in the ignored `AI_WORK/TASK-0010-codex/` directory. An OK JUnit summary is insufficient: reject process-crash markers in both instrumentation output and AndroidRuntime logs.

On 2026-12-05 the complete instrumented run passed 18 tests (11 account/onboarding and 7 rest reminder tests) in 65.377 seconds, with no process crash or fatal exception. The added delayed-validation test caught a lifecycle timing race: cancelling in onStop was too late, so cancellation now happens in onPause and cancelled responses are rejected. A separate host-driven fresh launch showed the welcome screen without a notification-permission dialog. Screens are scrollable in landscape and at larger font sizes. No real AI calls or production user records were used.

The non-sensitive server URL is also mirrored to legacy preferences for older versions and device backup. The active session always reads the server/token pair from the excluded auth preferences. Targeted migration and logout/login checks cover this compatibility behavior.
