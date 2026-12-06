package com.example.evolve.timer;

import android.annotation.SuppressLint;
import android.app.AlarmManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;
import android.os.PowerManager;
import android.os.SystemClock;
import android.provider.Settings;
import android.util.Log;

import androidx.annotation.Nullable;

/**
 * 休息结束提醒由系统 alarm-clock 闹钟唤醒 CPU，再由 RestAlarmReceiver 震动。
 * 不能只靠 TimerService 的整秒刷新：Handler 按 uptimeMillis 计时，CPU 睡着时不走，息屏后提醒会一直拖到亮屏。
 * 闹钟、整秒刷新、训练页三条路径都走 deliver → consume：按存下来的代号只放行一次，先记下「提醒过了」再震动。
 *
 * 闹钟是主路径：进程被杀、前台服务没能启动（休息在 App 退到后台后才开始）时只有它能送达，所以必须精确。
 * Android 13 起靠安装时授予的 USE_EXACT_ALARM，Android 12 靠 SCHEDULE_EXACT_ALARM（默认允许，用户可以关掉），见 AndroidManifest。
 * alarm-clock 闹钟用于用户刚设定的休息结束提醒，避免短间隔连续休息受到 allow-while-idle 配额推迟。
 * 系统会显示下一次闹钟；点击后回到 App。拿不到权限时才退回不精确闹钟，可能晚到。
 *
 * 倒计时期间不管闹钟精不精确都开一个有时限的防睡眠锁，让整秒刷新在息屏时也走，系统推迟闹钟时还有第二条路。
 * 防睡眠锁救不了被冻结或杀掉的进程，这时只有闹钟。强行停止 App 会清掉所有闹钟。
 */
public final class RestAlarm {
    private RestAlarm() {}

    static final String ACTION_DUE = "com.example.evolve.timer.REST_DUE";
    static final String EXTRA_GENERATION = "generation";

    private static final String TAG = "EvolveRest";
    private static final String PREFS = "rest_alarm";
    /** 震动是异步的，提醒时让 CPU 多醒这么久，震完再睡 */
    private static final long ALERT_LOCK_MS = 3000;

    @Nullable private static PowerManager.WakeLock countdownLock;

    /** WorkoutTimer 状态变了：在休息就（重新）定闹钟，不在休息就取消 */
    static synchronized void sync(Context context, boolean resting, long endAt, String next) {
        Context app = context.getApplicationContext();
        RestDeadline before = load(app);
        if (!resting) {
            RestDeadline after = before.cancel();
            if (after != before) save(app, after);
            cancelAlarm(app);
            releaseCountdownLock();
            return;
        }
        RestDeadline after = before.arm(endAt, next, bootId(app));
        if (after != before) save(app, after);
        arm(app, after);
    }

    /**
     * 进程重建后恢复还没结束的休息：同一次开机按原来的代号重新定闹钟；
     * 不会把上次开机留下的休息换成这次的开机次数（只有新开始的休息才绑定当前开机次数）
     */
    static synchronized void resume(Context context, long endAt, String next) {
        Context app = context.getApplicationContext();
        RestDeadline before = load(app);
        RestDeadline after = before.resume(endAt, next, bootId(app));
        if (after != before) save(app, after);
        arm(app, after);
    }

    /** 从系统设置页回来：权限可能变了，按现在的权限把当前的闹钟重新定一次 */
    public static synchronized void refresh(Context context) {
        Context app = context.getApplicationContext();
        arm(app, load(app));
    }

    /**
     * 休息到点了。token 是闹钟带来的代号；整秒刷新和训练页传 RestDeadline.ANY，它们已经确认休息到点，
     * 所以即使提醒已经由闹钟发过，也要把计时切回空闲。
     */
    static void deliver(Context context, long token) {
        Context app = context.getApplicationContext();
        // 先接住 CPU，再消费并释放倒计时锁，避免两把锁之间的空档让震动拖到下次亮屏。
        PowerManager.WakeLock alertLock = holdAlertLock(app);
        String next = consume(app, token);
        if (next != null) {
            TimerService.alertRestEnded(app, next);
        } else if (alertLock != null && alertLock.isHeld()) {
            alertLock.release();
        }
        if (next != null || token == RestDeadline.ANY) {
            // 闹钟可能把已经被杀掉的进程拉起来，这时 WorkoutTimer 还没恢复
            WorkoutTimer timer = WorkoutTimer.get();
            timer.restore(app);
            timer.restEnded(app);
        }
    }

    /** 这次该提醒就返回下一组的说明（已经先存下「提醒过了」），否则返回 null */
    @Nullable
    private static synchronized String consume(Context app, long token) {
        RestDeadline d = load(app);
        long now = SystemClock.elapsedRealtime();
        boolean byAlarm = token != RestDeadline.ANY;
        RestDeadline.Verdict verdict = d.check(token, now, bootId(app));
        if (byAlarm || verdict == RestDeadline.Verdict.FIRE) {
            Log.i(TAG, "delivery " + verdict + " byAlarm=" + byAlarm + " lateMs=" + (now - d.endAt));
        }
        if (verdict == RestDeadline.Verdict.EARLY && byAlarm) {
            arm(app, d); // 闹钟来早了：按原来的代号重新定
            return null;
        }
        if (verdict != RestDeadline.Verdict.FIRE) return null;
        RestDeadline done = d.consumed();
        save(app, done);
        recordDelivery(app, d.generation, byAlarm, now - d.endAt);
        cancelAlarm(app);
        releaseCountdownLock();
        return done.label;
    }

    private static void arm(Context app, RestDeadline d) {
        if (!d.armedOn(bootId(app))) {
            releaseCountdownLock();
            return;
        }
        AlarmManager am = app.getSystemService(AlarmManager.class);
        boolean exact = false;
        if (am != null) {
            PendingIntent pi = pendingIntent(app, d.generation);
            if (Build.VERSION.SDK_INT < 31 || am.canScheduleExactAlarms()) {
                try {
                    long triggerAt = RestDeadline.alarmClockTime(d.endAt,
                            SystemClock.elapsedRealtime(), System.currentTimeMillis());
                    am.setAlarmClock(new AlarmManager.AlarmClockInfo(triggerAt, TimerService.openApp(app)), pi);
                    exact = true;
                } catch (SecurityException ignored) {
                    // 检查之后权限刚好被收回：按没有权限处理
                }
            }
            if (!exact) am.setAndAllowWhileIdle(AlarmManager.ELAPSED_REALTIME_WAKEUP, d.endAt, pi);
        }
        Log.i(TAG, "armed generation=" + d.generation + " alarmClock=" + exact
                + " inMs=" + (d.endAt - SystemClock.elapsedRealtime()));
        holdCountdownLock(app, d.endAt);
    }

    private static void cancelAlarm(Context app) {
        AlarmManager am = app.getSystemService(AlarmManager.class);
        if (am != null) am.cancel(pendingIntent(app, 0));
    }

    /** 同一个 requestCode，重新定闹钟会替换掉旧的；代号放在 extra 里，送达时核对 */
    private static PendingIntent pendingIntent(Context app, long generation) {
        Intent intent = new Intent(app, RestAlarmReceiver.class)
                .setAction(ACTION_DUE)
                .addFlags(Intent.FLAG_RECEIVER_FOREGROUND) // 到点的提醒不排在后台广播后面等
                .putExtra(EXTRA_GENERATION, generation);
        return PendingIntent.getBroadcast(app, 0, intent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    // ---------- 防睡眠锁 ----------

    private static synchronized void holdCountdownLock(Context app, long endAt) {
        PowerManager pm = app.getSystemService(PowerManager.class);
        if (pm == null) return;
        if (countdownLock == null) {
            countdownLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "Evolve:restCountdown");
            countdownLock.setReferenceCounted(false);
        }
        // 再次 acquire 会用新的时限替换旧的
        countdownLock.acquire(RestDeadline.countdownLockTimeout(endAt, SystemClock.elapsedRealtime()));
    }

    private static synchronized void releaseCountdownLock() {
        if (countdownLock != null && countdownLock.isHeld()) countdownLock.release();
    }

    @Nullable
    private static PowerManager.WakeLock holdAlertLock(Context app) {
        PowerManager pm = app.getSystemService(PowerManager.class);
        if (pm == null) return null;
        PowerManager.WakeLock lock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "Evolve:restAlert");
        lock.setReferenceCounted(false);
        lock.acquire(ALERT_LOCK_MS);
        return lock;
    }

    // ---------- 存储 ----------

    private static RestDeadline load(Context app) {
        SharedPreferences p = app.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        return RestDeadline.fromStored(p.getLong("generation", 0), p.getLong("end_at", 0),
                p.getString("label", ""), p.getInt("boot", -1), p.getString("state", ""));
    }

    /** 同步写入（commit）：进程随时可能被杀，提醒前必须已经记下 */
    @SuppressLint("ApplySharedPref")
    private static void save(Context app, RestDeadline d) {
        app.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
                .putLong("generation", d.generation)
                .putLong("end_at", d.endAt)
                .putString("label", d.label)
                .putInt("boot", d.bootId)
                .putString("state", d.state.name())
                .commit();
    }

    private static void recordDelivery(Context app, long generation, boolean byAlarm, long lateMs) {
        app.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
                .putBoolean("delivered", true)
                .putLong("delivered_generation", generation)
                .putBoolean("delivered_by_alarm", byAlarm)
                .putLong("delivered_late_ms", lateMs)
                .apply();
    }

    /** 设置页显示最近一次提醒是怎么送达的，没提醒过是 null。锁屏没感觉到震动时，靠它分清是提醒晚了还是震动没被感觉到 */
    @Nullable
    public static String lastDeliveryText(Context context) {
        SharedPreferences p = context.getApplicationContext().getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        if (!p.getBoolean("delivered", false)) return null;
        return "最近一次提醒：" + RestDeadline.describeDelivery(
                p.getBoolean("delivered_by_alarm", false), p.getLong("delivered_late_ms", 0));
    }

    /** 开机次数；读不到返回 -1（当作未知） */
    static int bootId(Context context) {
        return Settings.Global.getInt(context.getContentResolver(), Settings.Global.BOOT_COUNT, -1);
    }
}
