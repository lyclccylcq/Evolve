package com.example.evolve.timer;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.media.AudioAttributes;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.SystemClock;
import android.os.VibrationAttributes;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.os.VibratorManager;
import android.os.PowerManager;
import android.util.Log;
import android.text.format.DateUtils;
import android.view.View;
import android.widget.RemoteViews;

import androidx.annotation.Nullable;
import androidx.core.app.NotificationCompat;
import androidx.core.app.NotificationManagerCompat;
import androidx.core.app.ServiceCompat;
import androidx.core.content.ContextCompat;

import com.example.evolve.R;
import com.example.evolve.data.Kinds;
import com.example.evolve.data.Models;
import com.example.evolve.data.Prefs;
import com.example.evolve.ui.MainActivity;

/**
 * 计时进行中时常驻通知栏（像音乐播放器一样），锁屏也能看到，可以直接跳过休息、暂停 / 完成计时。
 * 通知里的时间由系统绘制（Android 16 QPR1 起显示成实时活动：状态栏胶囊 + 锁屏顶部），展开后有大字倒计时；
 * 离开训练页时屏幕顶部还有悬浮窗倒计时（FloatingTimer）。
 * 休息结束、计时达到目标时轻微震动并弹出提醒。没有计时的时候服务自己停掉。
 */
public class TimerService extends Service {
    // 不用 IMPORTANCE_LOW：那样会被收进「静默」分组、默认折叠，看不到按钮。
    // 锁屏显示靠通知本身的 VISIBILITY_PUBLIC（频道的锁屏设置 App 改不了），
    // 小米等系统还要用户在通知设置里打开「锁屏通知」，见 BackgroundAccess
    private static final String CHANNEL_TIMER = "workout_timer";
    private static final String CHANNEL_ALERT = "timer_alert";
    private static final int ID_TIMER = 1;
    private static final int ID_ALERT = 2;

    private static final String ACTION_SYNC = "sync";
    private static final String ACTION_SKIP = "skip";
    private static final String ACTION_ADD = "add30";
    private static final String ACTION_TOGGLE = "toggle";
    private static final String ACTION_FINISH = "finish";

    private static boolean running;
    @Nullable private static TimerService instance;
    private static boolean pageVisible;

    /** 整秒刷新晚了这么久，就当作 Evolve 被系统冻结过 */
    private static final long STALL_MS = 3000;

    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable tick = this::tick;
    private long tickDueAt; // 下一次 tick 应该运行的 uptimeMillis
    private FloatingTimer floating;

    static boolean isRunning() {
        return running;
    }

    /** 训练页在前台时它自己显示着计时，悬浮窗收起；离开训练页（切到其他 App、其他标签页）再出来 */
    public static void setTrainingPageVisible(boolean visible) {
        pageVisible = visible;
        refreshFloating();
    }

    /** 悬浮窗开关或授权变了 */
    public static void refreshFloating() {
        if (instance != null && running) instance.floating.update(pageVisible);
    }

    /** 计时状态变了：有计时就启动 / 更新通知，没有就停掉服务 */
    static void sync(Context context) {
        WorkoutTimer.Mode mode = WorkoutTimer.get().mode();
        if (mode == WorkoutTimer.Mode.IDLE && !running) return;
        Intent intent = new Intent(context, TimerService.class).setAction(ACTION_SYNC);
        try {
            if (mode == WorkoutTimer.Mode.IDLE) {
                context.startService(intent);
            } else {
                ContextCompat.startForegroundService(context, intent);
            }
        } catch (Exception ignored) {
            // App 在后台时系统可能不允许启动；训练页里的计时照常工作
        }
    }

    @Override
    public void onCreate() {
        super.onCreate();
        createChannels(this);
        floating = new FloatingTimer(this);
        instance = this;
        // startForegroundService 的请求可能还在排队，计时就已被跳过或到点。
        // 先履行前台服务启动义务，再让 onStartCommand 按最新状态更新或停止。
        showForegroundNotification();
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        WorkoutTimer timer = WorkoutTimer.get();
        String action = intent == null ? ACTION_SYNC : String.valueOf(intent.getAction());
        switch (action) {
            case ACTION_SKIP:
                timer.skipRest(this);
                break;
            case ACTION_ADD:
                timer.addRest(this, 30);
                break;
            case ACTION_TOGGLE:
                timer.toggleStopwatch(this);
                break;
            case ACTION_FINISH:
                timer.finishStopwatch(this);
                break;
            default:
                break;
        }
        update();
        return START_NOT_STICKY;
    }

    private void update() {
        if (WorkoutTimer.get().mode() == WorkoutTimer.Mode.IDLE) {
            handler.removeCallbacks(tick);
            floating.hide();
            ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE);
            running = false;
            stopSelf();
            return;
        }
        // 开始休息、开始 / 暂停计时后，上一条提醒已经过时了；留着的话系统会把它和计时通知折叠成一组，看不到大字倒计时
        NotificationManagerCompat.from(this).cancel(ID_ALERT);
        showForegroundNotification();
        running = true;
        floating.update(pageVisible);
        handler.removeCallbacks(tick);
        tickDueAt = SystemClock.uptimeMillis();
        handler.post(tick);
    }

    private void showForegroundNotification() {
        int type = Build.VERSION.SDK_INT >= 34 ? ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE : 0;
        ServiceCompat.startForeground(this, ID_TIMER, buildNotification(), type);
    }

    /** 每到整秒一次：刷新悬浮窗，检查休息是否结束、计时是否到了目标 */
    private void tick() {
        // uptimeMillis 在手机深度睡眠时不走，所以晚了很多说明手机醒着、Evolve 的进程却没能运行（被系统冻结），
        // 悬浮窗这段时间停住不动。记下来，设置页据此提示去放开后台限制
        long late = SystemClock.uptimeMillis() - tickDueAt;
        if (late > STALL_MS) Prefs.recordTimerStall(this, late);
        WorkoutTimer timer = WorkoutTimer.get();
        // 息屏时这里可能很晚才跑到，准时的提醒靠 RestAlarm 的闹钟；这里只是兜底，提醒过了就不会再震
        if (timer.mode() == WorkoutTimer.Mode.REST && timer.restRemainingMs() <= 0) {
            RestAlarm.deliver(this, RestDeadline.ANY);
            return; // restEnded 会触发 sync → update
        }
        if (timer.shouldAlertTarget()) {
            Models.SessionExercise ex = timer.exercise();
            String target = ex == null ? "" : Kinds.isTimed(ex) ? ex.targetReps : timer.targetSec() + " 秒";
            // 计时还在走，提醒只短暂挂一会儿，免得和计时通知折叠在一起太久
            alert(this, (ex == null ? "计时" : ex.name) + " 达到目标", "已经 " + target + "，可以点「完成」记录", 15_000);
            try {
                NotificationManagerCompat.from(this).notify(ID_TIMER, buildNotification());
            } catch (SecurityException ignored) {
                // 通知权限被收回：计时照常，只是通知不刷新
            }
        }
        floating.refreshTime();
        long delay = untilNextSecond(timer);
        tickDueAt = SystemClock.uptimeMillis() + delay;
        handler.postDelayed(tick, delay);
    }

    /**
     * 到显示的数字下一次变化还有多久。对齐整秒而不是固定隔 1 秒，
     * 否则每次都晚一点，累积下来会跳过一秒，看起来一卡一卡的
     */
    private static long untilNextSecond(WorkoutTimer timer) {
        long ms;
        if (timer.mode() == WorkoutTimer.Mode.REST) {
            ms = timer.restRemainingMs() % 1000;
        } else if (timer.isRunning()) {
            ms = 1000 - timer.elapsedMs() % 1000;
        } else {
            ms = 1000;
        }
        // 稍微过了整秒再刷新，保证取整后已经是新的数字
        return (ms == 0 ? 1000 : ms) + 15;
    }

    /**
     * 时间一律用通知模板自带的计时（setUsesChronometer + setWhen，由系统绘制）。锁屏、息屏显示、实时活动、
     * 收起的通知都只显示模板里的标题、正文和这个时间，不显示 App 的自定义布局：以前只在自定义布局里放计时、
     * 又关掉了模板的时间（setShowWhen(false)），锁屏上就只剩「组间休息」几个字，没有倒计时。
     * 能显示成实时活动的系统（Android 16 QPR1 起）不放自定义布局（放了系统就不升级），由系统在状态栏胶囊和锁屏顶部显示倒计时；
     * 其他系统在展开的通知里另外放大字倒计时。
     */
    private Notification buildNotification() {
        WorkoutTimer timer = WorkoutTimer.get();
        boolean live = BackgroundAccess.liveUpdatesAllowed(this);
        NotificationCompat.Builder nb = new NotificationCompat.Builder(this, CHANNEL_TIMER)
                .setSmallIcon(R.drawable.ic_fitness)
                .setOngoing(true)
                .setOnlyAlertOnce(true)
                .setSilent(true)
                .setCategory(NotificationCompat.CATEGORY_STOPWATCH)
                .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
                .setContentIntent(openApp(this));
        if (live) {
            // 请求升级为实时活动（Notification.EXTRA_REQUEST_PROMOTED_ONGOING，SDK 36 里还没有这个常量）
            Bundle extras = new Bundle();
            extras.putBoolean("android.requestPromotedOngoing", true);
            nb.addExtras(extras);
        }
        long wallNow = System.currentTimeMillis();
        if (timer.mode() == WorkoutTimer.Mode.REST) {
            String next = timer.restNext();
            String label = next.isEmpty() ? "组间休息" : "组间休息 · 下一组：" + next;
            nb.setContentTitle("组间休息")
                    .setContentText(next.isEmpty() ? "休息结束后会震动提醒" : "下一组：" + next)
                    .setUsesChronometer(true)
                    .setChronometerCountDown(true)
                    .setWhen(wallNow + timer.restRemainingMs())
                    .setShowWhen(true)
                    .addAction(0, "+30 秒", action(ACTION_ADD))
                    .addAction(0, "跳过", action(ACTION_SKIP));
            if (!live) setBigTimerView(nb, label, timer.restEndAt(), true, null);
        } else {
            Models.SessionExercise ex = timer.exercise();
            String name = ex == null ? "计时" : ex.name;
            int target = timer.targetSec();
            String targetText = target <= 0 ? "" : target >= 60 && ex != null && Kinds.isTimed(ex)
                    ? "目标 " + target / 60 + " 分钟" : "目标 " + target + " 秒";
            String state = timer.isRunning() ? "计时中" : "已暂停";
            String label = name + " · " + state + (targetText.isEmpty() ? "" : " · " + targetText);
            String elapsed = DateUtils.formatElapsedTime(timer.elapsedMs() / 1000);
            nb.setContentTitle(name)
                    .setContentText(timer.isRunning()
                            ? (targetText.isEmpty() ? "计时中" : "计时中 · " + targetText)
                            : "已暂停 " + elapsed + (targetText.isEmpty() ? "" : " · " + targetText))
                    .addAction(0, timer.isRunning() ? "暂停" : "继续", action(ACTION_TOGGLE))
                    .addAction(0, "完成", action(ACTION_FINISH));
            if (timer.isRunning()) {
                nb.setUsesChronometer(true).setWhen(wallNow - timer.elapsedMs()).setShowWhen(true);
            } else {
                nb.setShowWhen(false); // 暂停时的时长写在正文里
            }
            if (!live) {
                setBigTimerView(nb, label, SystemClock.elapsedRealtime() - timer.elapsedMs(), false,
                        timer.isRunning() ? null : elapsed);
            }
        }
        return nb.build();
    }

    /**
     * 展开时的大字倒计时；收起的通知用系统模板（锁屏显示的就是它）。base 是 elapsedRealtime 时间（倒计时是结束时刻，正向计时是开始时刻）。
     * paused 不为空表示已暂停，用普通文字显示这个固定时长：停住的 Chronometer 每次被系统重新绘制都按当时的时间重算，越放越多。
     */
    private void setBigTimerView(NotificationCompat.Builder nb, String label, long base, boolean countDown,
                                 @Nullable String paused) {
        nb.setStyle(new NotificationCompat.DecoratedCustomViewStyle())
                .setCustomBigContentView(timerView(R.layout.notification_timer_big, label, base, countDown, paused));
    }

    private RemoteViews timerView(int layout, String label, long base, boolean countDown, @Nullable String paused) {
        RemoteViews v = new RemoteViews(getPackageName(), layout);
        v.setTextViewText(R.id.timer_label, label);
        if (paused != null) {
            v.setViewVisibility(R.id.timer_time, View.GONE);
            v.setViewVisibility(R.id.timer_paused, View.VISIBLE);
            v.setTextViewText(R.id.timer_paused, paused);
            return v;
        }
        // 先设倒计时方向再设起点，否则第一次显示的是负数
        v.setChronometerCountDown(R.id.timer_time, countDown);
        v.setChronometer(R.id.timer_time, base, null, true);
        return v;
    }

    /** 休息结束（RestAlarm 已经确认只提醒这一次）：可能是闹钟刚把进程拉起来，服务没在跑 */
    static void alertRestEnded(Context context, String next) {
        createChannels(context);
        alert(context, "休息结束", next.isEmpty() ? "开始下一组" : "下一组：" + next, 60_000);
    }

    /** 休息结束 / 达到目标：轻微震动两下 + 弹出提醒（提醒频道本身不震动，不会震两遍） */
    private static void alert(Context context, String title, String text, long timeoutMs) {
        vibrate(context);
        Notification n = new NotificationCompat.Builder(context, CHANNEL_ALERT)
                .setSmallIcon(R.drawable.ic_fitness)
                .setContentTitle(title)
                .setContentText(text)
                .setPriority(NotificationCompat.PRIORITY_HIGH)
                .setCategory(NotificationCompat.CATEGORY_REMINDER)
                .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
                .setAutoCancel(true)
                .setTimeoutAfter(timeoutMs)
                .setContentIntent(openApp(context))
                .build();
        try {
            NotificationManagerCompat.from(context).notify(ID_ALERT, n);
        } catch (SecurityException ignored) {
            // 没有通知权限时只震动
        }
    }

    /**
     * 按闹钟类震动：息屏时普通震动可能被系统压掉。勿扰模式下是否震动仍由用户的勿扰设置（是否允许闹钟）决定
     */
    @SuppressWarnings("deprecation") // 带 AudioAttributes 的旧接口只在 Android 13 以下用
    public static void vibrate(Context context) {
        Vibrator vibrator;
        if (Build.VERSION.SDK_INT >= 31) {
            VibratorManager vm = context.getSystemService(VibratorManager.class);
            vibrator = vm == null ? null : vm.getDefaultVibrator();
        } else {
            vibrator = context.getSystemService(Vibrator.class);
        }
        if (vibrator == null || !vibrator.hasVibrator()) {
            Log.i("EvolveRest", "vibration unavailable");
            return;
        }
        PowerManager power = context.getSystemService(PowerManager.class);
        Log.i("EvolveRest", "vibration requested screenOff=" + (power != null && !power.isInteractive())
                + " usage=alarm");
        long[] pattern = {0, 180, 120, 180};
        if (Build.VERSION.SDK_INT >= 33) {
            vibrator.vibrate(VibrationEffect.createWaveform(pattern, -1),
                    VibrationAttributes.createForUsage(VibrationAttributes.USAGE_ALARM));
            return;
        }
        AudioAttributes attrs = new AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_ALARM)
                .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                .build();
        if (Build.VERSION.SDK_INT >= 26) {
            vibrator.vibrate(VibrationEffect.createWaveform(pattern, -1), attrs);
        } else {
            vibrator.vibrate(pattern, -1, attrs);
        }
    }

    private PendingIntent action(String action) {
        Intent intent = new Intent(this, TimerService.class).setAction(action);
        return PendingIntent.getService(this, action.hashCode(), intent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    static PendingIntent openApp(Context context) {
        Intent intent = new Intent(context, MainActivity.class)
                .setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        return PendingIntent.getActivity(context, 0, intent, PendingIntent.FLAG_IMMUTABLE);
    }

    public static void createChannels(Context context) {
        if (Build.VERSION.SDK_INT < 26) return; // Android 8 以前没有通知频道
        NotificationManager nm = context.getSystemService(NotificationManager.class);
        if (nm == null) return;
        NotificationChannel timer = new NotificationChannel(CHANNEL_TIMER, "训练计时", NotificationManager.IMPORTANCE_DEFAULT);
        timer.setDescription("组间休息和计时，常驻通知栏");
        timer.setShowBadge(false);
        timer.enableVibration(false);
        timer.setSound(null, null);
        nm.deleteNotificationChannel("timer"); // 测试版用过的旧频道
        NotificationChannel alert = new NotificationChannel(CHANNEL_ALERT, "休息结束提醒", NotificationManager.IMPORTANCE_HIGH);
        alert.setDescription("休息结束、计时达到目标时提醒");
        // 震动由 App 自己控制（轻微的两下），通知本身不再额外震动和响铃
        alert.enableVibration(false);
        alert.setSound(null, null);
        nm.createNotificationChannel(timer);
        nm.createNotificationChannel(alert);
    }

    @Override
    public void onDestroy() {
        handler.removeCallbacks(tick);
        floating.hide();
        instance = null;
        running = false;
        super.onDestroy();
    }

    @Nullable
    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
