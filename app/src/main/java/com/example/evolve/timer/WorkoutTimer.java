package com.example.evolve.timer;

import android.content.Context;
import android.content.SharedPreferences;
import android.os.SystemClock;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;

import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Kinds;
import com.example.evolve.data.Models;
import com.google.gson.Gson;

import java.util.LinkedHashSet;
import java.util.Set;

import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;

/**
 * 训练计时：组间休息倒计时，或者某个动作的正向计时（有氧、热身、平板支撑）。
 * 同一时间只有一个在跑。训练页和通知栏（TimerService）都读这里的状态。
 */
public final class WorkoutTimer {
    public enum Mode { IDLE, REST, STOPWATCH }

    public interface Listener {
        void onTimerChanged();

        /** 从通知栏点「完成」记录后，训练页用它刷新 */
        default void onSessionUpdated(Models.Session session) {}
    }

    private static final WorkoutTimer INSTANCE = new WorkoutTimer();

    public static WorkoutTimer get() {
        return INSTANCE;
    }

    private final Set<Listener> listeners = new LinkedHashSet<>();
    private Mode mode = Mode.IDLE;

    // 组间休息（SystemClock.elapsedRealtime 时间）
    private long restEndAt;
    private long restDurationMs; // Presentation only; never used to schedule the alarm.
    private String restNext = "";
    @Nullable private RestTarget restTarget;

    // 正向计时
    @Nullable private Models.SessionExercise exercise;
    private long runningSince;   // 正在计时时，本段开始的时间
    private long accumulatedMs;  // 之前几段累计的时间（暂停过）
    private boolean running;
    private boolean targetAlerted;

    private WorkoutTimer() {}

    private static final String PREFS = "workout_timer";
    private static final Gson GSON = new Gson();
    private boolean restored;
    private int accountGeneration;

    /** 退出或切换账号只结束本机计时，不向服务器写入或删除任何训练数据。 */
    public void clearForAccountSwitch(Context context) {
        accountGeneration++;
        restored = true;
        mode = Mode.IDLE;
        exercise = null;
        restEndAt = 0;
        restDurationMs = 0;
        restNext = "";
        restTarget = null;
        running = false;
        accumulatedMs = 0;
        changed(context);
    }

    /**
     * App 被系统杀掉后重新打开时恢复计时（小米等系统后台管得严）。
     * 时间用的是开机以来的 elapsedRealtime，进程重启也不受影响；手机重启过就作废（按开机次数判断，
     * 只比 elapsedRealtime 的话重启后时间重新走到保存时刻之后就分不出来了）。
     */
    public void restore(Context context) {
        if (restored) return;
        restored = true;
        SharedPreferences p = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        long now = SystemClock.elapsedRealtime();
        long savedAt = p.getLong("saved_at", Long.MAX_VALUE);
        String savedMode = p.getString("mode", Mode.IDLE.name());
        if (!RestDeadline.mayRestore(Mode.REST.name().equals(savedMode), savedAt, p.getInt("boot", -1),
                now, RestAlarm.bootId(context))) {
            return; // 没有保存过，或者手机重启过
        }
        try {
            Mode saved = Mode.valueOf(savedMode);
            if (saved == Mode.REST) {
                restEndAt = p.getLong("rest_end_at", 0);
                restNext = p.getString("rest_next", "");
                restTarget = RestTarget.restore(p.getString("rest_target", ""), restNext);
                restDurationMs = RestProgress.duration(p.getLong("rest_duration_ms", 0), restEndAt, savedAt, now);
                if (restEndAt <= now) return; // 被杀期间休息已经结束了
                mode = Mode.REST;
            } else if (saved == Mode.STOPWATCH) {
                exercise = GSON.fromJson(p.getString("exercise", ""), Models.SessionExercise.class);
                if (exercise == null) return;
                accumulatedMs = p.getLong("accumulated_ms", 0);
                runningSince = p.getLong("running_since", now);
                running = p.getBoolean("running", false);
                targetAlerted = p.getBoolean("target_alerted", false);
                mode = Mode.STOPWATCH;
            }
        } catch (Exception e) {
            mode = Mode.IDLE;
        }
        // 休息还没完：按原来的代号重新定一次闹钟（权限被收回时系统会杀掉进程并清掉闹钟）
        if (mode == Mode.REST) RestAlarm.resume(context, restEndAt, restNext);
        if (mode != Mode.IDLE) TimerService.sync(context.getApplicationContext());
    }

    private void save(Context context) {
        SharedPreferences.Editor e = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().clear()
                .putLong("saved_at", SystemClock.elapsedRealtime())
                .putInt("boot", RestAlarm.bootId(context))
                .putString("mode", mode.name());
        if (mode == Mode.REST) {
            e.putLong("rest_end_at", restEndAt).putString("rest_next", restNext)
                    .putLong("rest_duration_ms", restDurationMs)
                    .putString("rest_target", restTarget == null ? "" : GSON.toJson(restTarget));
        } else if (mode == Mode.STOPWATCH && exercise != null) {
            e.putString("exercise", GSON.toJson(exercise))
                    .putLong("accumulated_ms", accumulatedMs)
                    .putLong("running_since", runningSince)
                    .putBoolean("running", running)
                    .putBoolean("target_alerted", targetAlerted);
        }
        e.apply();
    }

    public void addListener(Listener l) {
        listeners.add(l);
    }

    public void removeListener(Listener l) {
        listeners.remove(l);
    }

    public Mode mode() {
        return mode;
    }

    // ---------- 组间休息 ----------

    public void startRest(Context context, int seconds, String next) {
        startRest(context, seconds, next, null);
    }

    public void startRest(Context context, int seconds, Models.Session session, Models.SessionExercise current) {
        RestTarget target = RestTarget.afterRecording(session, current);
        startRest(context, seconds, target == null ? "" : target.label(), target);
    }

    private void startRest(Context context, int seconds, String next, @Nullable RestTarget target) {
        if (seconds <= 0) return;
        mode = Mode.REST;
        restEndAt = SystemClock.elapsedRealtime() + seconds * 1000L;
        restDurationMs = seconds * 1000L;
        restNext = next == null ? "" : next;
        restTarget = target;
        changed(context);
    }

    public void addRest(Context context, int seconds) {
        if (mode != Mode.REST) return;
        restDurationMs = RestProgress.extendedDuration(restDurationMs, restRemainingMs(), seconds * 1000L);
        restEndAt = Math.max(restEndAt, SystemClock.elapsedRealtime()) + seconds * 1000L;
        changed(context);
    }

    public void skipRest(Context context) {
        if (mode != Mode.REST) return;
        mode = Mode.IDLE;
        changed(context);
    }

    public long restEndAt() {
        return restEndAt;
    }

    public long restDurationMs() {
        return Math.max(restDurationMs, restRemainingMs());
    }

    public long restRemainingMs() {
        return Math.max(0, restEndAt - SystemClock.elapsedRealtime());
    }

    public String restNext() {
        return restNext;
    }

    @Nullable public RestTarget restTarget() {
        return mode == Mode.REST ? restTarget : null;
    }

    /**
     * 训练页每秒调用：通知栏服务没在跑时（被系统限制），由训练页结束休息。
     * 和闹钟、通知栏服务走同一个 RestAlarm.deliver，已经提醒过就不再震动
     */
    public void checkRestEnded(Context context) {
        if (mode != Mode.REST || restRemainingMs() > 0 || TimerService.isRunning()) return;
        RestAlarm.deliver(context, RestDeadline.ANY);
    }

    /** 休息时间到了（RestAlarm 已经处理过提醒） */
    void restEnded(Context context) {
        if (mode != Mode.REST) return;
        mode = Mode.IDLE;
        changed(context);
    }

    // ---------- 正向计时 ----------

    public boolean isTiming(long exerciseId) {
        return mode == Mode.STOPWATCH && exercise != null && exercise.id == exerciseId;
    }

    @Nullable
    public Models.SessionExercise exercise() {
        return mode == Mode.STOPWATCH ? exercise : null;
    }

    public boolean isRunning() {
        return mode == Mode.STOPWATCH && running;
    }

    public long elapsedMs() {
        return accumulatedMs + (running ? SystemClock.elapsedRealtime() - runningSince : 0);
    }

    /** 目标时长（秒）：平板支撑「45秒」、有氧「30分钟」；没有写就是 0 */
    public int targetSec() {
        return exercise == null ? 0 : targetSeconds(exercise);
    }

    public static int targetSeconds(Models.SessionExercise ex) {
        String reps = ex.targetReps == null ? "" : ex.targetReps;
        java.util.regex.Matcher m = java.util.regex.Pattern.compile("\\d+").matcher(reps);
        if (!m.find()) return 0;
        int n = Integer.parseInt(m.group());
        return Kinds.isTimed(ex) ? n * 60 : n;
    }

    public void startStopwatch(Context context, Models.SessionExercise ex) {
        mode = Mode.STOPWATCH;
        exercise = ex;
        accumulatedMs = 0;
        runningSince = SystemClock.elapsedRealtime();
        running = true;
        targetAlerted = false;
        changed(context);
    }

    public void toggleStopwatch(Context context) {
        if (mode != Mode.STOPWATCH) return;
        if (running) {
            accumulatedMs += SystemClock.elapsedRealtime() - runningSince;
            running = false;
        } else {
            runningSince = SystemClock.elapsedRealtime();
            running = true;
        }
        changed(context);
    }

    public void cancelStopwatch(Context context) {
        if (mode != Mode.STOPWATCH) return;
        mode = Mode.IDLE;
        exercise = null;
        changed(context);
    }

    boolean shouldAlertTarget() {
        if (mode != Mode.STOPWATCH || !running || targetAlerted) return false;
        int target = targetSec();
        if (target > 0 && elapsedMs() >= target * 1000L) {
            targetAlerted = true;
            return true;
        }
        return false;
    }

    /**
     * 结束计时并记录：有氧和热身记分钟数（至少 1 分钟），平板支撑这类记秒数。
     * 按秒计的动作记完后，如果还有组没做，自动开始组间休息。
     */
    public void finishStopwatch(Context context) {
        if (mode != Mode.STOPWATCH || exercise == null) return;
        Models.SessionExercise ex = exercise;
        long elapsed = elapsedMs();
        int reps = Kinds.isTimed(ex) ? (int) Math.max(1, Math.round(elapsed / 60000.0)) : (int) Math.max(1, elapsed / 1000);
        mode = Mode.IDLE;
        exercise = null;
        changed(context);

        Context app = context.getApplicationContext();
        int requestAccount = accountGeneration;
        ApiClient.get(app).logSet(ex.id, new Models.SetRequest(ex.targetWeight, reps, null))
                .enqueue(new Callback<Models.Session>() {
                    @Override
                    public void onResponse(@NonNull Call<Models.Session> call, @NonNull Response<Models.Session> resp) {
                        if (requestAccount != accountGeneration) return;
                        Models.Session session = resp.body();
                        if (!resp.isSuccessful() || session == null) {
                            Toast.makeText(app, "记录失败，请在训练页手动记录", Toast.LENGTH_LONG).show();
                            return;
                        }
                        for (Listener l : listeners.toArray(new Listener[0])) l.onSessionUpdated(session);
                        if (session.isActive() && !Kinds.isTimed(ex)) {
                            Models.SessionExercise updated = find(session, ex.id);
                            if (updated != null && updated.sets.size() < updated.targetSets && updated.restSec > 0) {
                                startRest(app, updated.restSec, session, updated);
                            }
                        }
                    }

                    @Override
                    public void onFailure(@NonNull Call<Models.Session> call, @NonNull Throwable t) {
                        if (requestAccount != accountGeneration || call.isCanceled()) return;
                        Toast.makeText(app, "记录失败：连接不上服务器，请在训练页手动记录", Toast.LENGTH_LONG).show();
                    }
                });
    }

    // ---------- 通用 ----------

    @Nullable
    private static Models.SessionExercise find(Models.Session s, long id) {
        for (Models.SessionExercise ex : s.exercises) if (ex.id == id) return ex;
        return null;
    }

    /** 休息结束后要做什么：同一个动作的下一组，或者下一个还没做完的动作 */
    public static String nextLabel(Models.Session s, Models.SessionExercise current) {
        RestTarget target = RestTarget.afterRecording(s, current);
        return target == null ? "" : target.label();
    }

    private void changed(Context context) {
        save(context.getApplicationContext());
        // 开始 / 延长休息换新闹钟；跳过、切到正向计时、休息结束都取消
        RestAlarm.sync(context, mode == Mode.REST, restEndAt, restNext);
        for (Listener l : listeners.toArray(new Listener[0])) l.onTimerChanged();
        TimerService.sync(context.getApplicationContext());
    }
}
