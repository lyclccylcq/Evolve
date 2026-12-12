# Training and in-app rest UI — 1.21

TASK-0020, based on released 1.20.1 (adc789a). The user approved concept 03 after requesting a dimmer warm-gray background, lightweight completed-set records and removal of soft separators. Codex implements directly under the current project arrangement.

## Scope and behavior

Light mode uses warm gray, charcoal target values and warm-orange actions. Dark mode keeps the same identity. Supporting text is darkened rather than made faint; training/navigation grouping uses space and solid surfaces. Shared palette changes apply to existing pages, without redesigning their flows.

During active training, one current exercise is shown with actual target values and a horizontal row of actual completed records. The all-exercise selector includes completed and pending exercises; next-exercise navigation never writes training data. Focus survives refresh and recreation, advances after an exercise is completed, and falls back safely if an exercise is removed. Names still open movement guidance; long press still offers exercise removal, and record tokens retain deletion confirmation. Weighted/bodyweight, minutes and seconds remain distinct.

The main record action and adjustment action open the existing log sheet. Weight increments, actual values, optional RPE, server submission, corrections to completed sessions and report generation use the original flows. No set is submitted merely by switching focus, opening the rest screen or rendering a target.

The new non-exported RestActivity is an in-app view. It uses the existing monotonic WorkoutTimer deadline, large remaining time and a smooth remaining arc, with +30 seconds, end-rest and back controls. Back leaves the rest running; the training bar reopens it. Returning to an active training page may offer the existing optional floating-timer permission prompt. The render loop runs only while this activity is resumed; text updates only when values change. Existing account-switch cleanup remains in force.

A new display-duration preference supports the arc and total label, including legacy saved rests and extensions. Alarm scheduling, receiver delivery, notification/service content, deadline calculations and backend API/schema are unchanged. The screen calls the same existing expiry fallback and never schedules its own alarm or vibration. Native lock-screen graphics are not changed.

Session summary shows real completed-set/target and volume data. The mockup's example elapsed session clock is not fabricated from the record date.

## Validation

Run python3 scripts/verify_project.py minimal --base adc789a98d44d3a37621b362b8c1399a4e0ad615. Related tests cover ordering/selection, completed/removed/skipped exercises, actual units, target ranges, legacy display duration, add-time progress, expiry rounding and hour formatting. The selector also runs the directly affected existing timer/manifest tests and application compilation.

Resource XML, text contrast, task scope, whitespace, lifecycle paths and unchanged protected timing/backend files are reviewed separately. Local evidence records the actual final results. No backend suite, host suite, emulator or major suite is claimed. Building is not visual or physical-device acceptance.

TASK-0020 prepared a signed local 1.21 / versionCode 24 review APK. Local application compilation, 38 selected JVM cases, resource XML, text contrast and signature/empty-token checks passed. On 2026-12-12 the user explicitly requested merge/deploy; TASK-0021 records that one-task authorization and release integration. Its documentation-only changes preserve the application/backend trees, so the exact reviewed signed package is reused. Actual PR/main checks and public delivery are recorded separately in Evolve-docs/releases/1.21.md. No user-device pass is inferred from the release authorization.

## User-device acceptance (pending)

1. Check light/dark mode, larger fonts and a long exercise name: muted background, legible targets/history/navigation, no clipped controls or content hidden under the rest bar.
2. Select any exercise, log real weight/reps and optional RPE, inspect its completed record, cancel a deletion, and refresh/rotate: values, selection and confirmation behavior must remain correct.
3. Start rest: compare ring/time with the notification, add 30 seconds, return to training and reopen. Lock/background the app and check the existing end reminder; leaving the rest page must not cancel it.
4. Try a warmup/cardio timer and a seconds-based core exercise: start, pause, continue, finish and manual recording must use the correct units without changing unrelated records.
5. Switch exercises, finish the session, inspect the report and add a completed-session correction. Existing guide, plan and coach entry points must remain available.

## Rollback

Revert this isolated UI change and rebuild a compatible signed package. No backend deployment, training-data migration or API conversion is required.
