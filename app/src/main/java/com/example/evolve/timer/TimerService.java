package com.example.evolve.timer;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.os.VibratorManager;

import androidx.annotation.Nullable;
import androidx.core.app.NotificationCompat;
import androidx.core.app.NotificationManagerCompat;
import androidx.core.app.ServiceCompat;
import androidx.core.content.ContextCompat;

import com.example.evolve.R;
import com.example.evolve.data.Kinds;
import com.example.evolve.data.Models;
import com.example.evolve.ui.MainActivity;

import java.util.Locale;

/**
 * 计时进行中时常驻通知栏（像音乐播放器一样），锁屏也能看到，可以直接跳过休息、暂停 / 完成计时。
 * 休息结束、计时达到目标时轻微震动并弹出提醒。没有计时的时候服务自己停掉。
 */
public class TimerService extends Service {
    // 不用 IMPORTANCE_LOW：那样会被收进「静默」分组、默认折叠，看不到按钮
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

    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable tick = this::tick;

    static boolean isRunning() {
        return running;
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
            ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE);
            running = false;
            stopSelf();
            return;
        }
        // 开始新一轮休息时，上一次的「休息结束」提醒已经没用了
        if (WorkoutTimer.get().mode() == WorkoutTimer.Mode.REST) NotificationManagerCompat.from(this).cancel(ID_ALERT);
        int type = Build.VERSION.SDK_INT >= 34 ? ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE : 0;
        ServiceCompat.startForeground(this, ID_TIMER, buildNotification(), type);
        running = true;
        handler.removeCallbacks(tick);
        handler.post(tick);
    }

    /** 每秒检查一次：休息是否结束、计时是否到了目标 */
    private void tick() {
        WorkoutTimer timer = WorkoutTimer.get();
        if (timer.mode() == WorkoutTimer.Mode.REST && timer.restRemainingMs() <= 0) {
            String next = timer.restNext();
            alert("休息结束", next.isEmpty() ? "开始下一组" : "下一组：" + next);
            timer.restEnded(this);
            return; // restEnded 会触发 sync → update
        }
        if (timer.shouldAlertTarget()) {
            Models.SessionExercise ex = timer.exercise();
            String target = ex == null ? "" : Kinds.isTimed(ex) ? ex.targetReps : timer.targetSec() + " 秒";
            alert((ex == null ? "计时" : ex.name) + " 达到目标", "已经 " + target + "，可以点「完成」记录");
            NotificationManagerCompat.from(this).notify(ID_TIMER, buildNotification());
        }
        handler.postDelayed(tick, 1000);
    }

    private Notification buildNotification() {
        WorkoutTimer timer = WorkoutTimer.get();
        NotificationCompat.Builder nb = new NotificationCompat.Builder(this, CHANNEL_TIMER)
                .setSmallIcon(R.drawable.ic_fitness)
                .setOngoing(true)
                .setOnlyAlertOnce(true)
                .setSilent(true)
                .setCategory(NotificationCompat.CATEGORY_STOPWATCH)
                .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
                .setContentIntent(openApp());
        // Android 16 起支持的「实时活动」：状态栏显示计时胶囊，锁屏置顶（不支持的系统会忽略）
        Bundle extras = new Bundle();
        extras.putBoolean("android.requestPromotedOngoing", true);
        nb.addExtras(extras);
        long now = System.currentTimeMillis();

        if (timer.mode() == WorkoutTimer.Mode.REST) {
            String next = timer.restNext();
            nb.setContentTitle("组间休息")
                    .setContentText(next.isEmpty() ? "休息结束后会震动提醒" : "下一组：" + next)
                    .setUsesChronometer(true)
                    .setChronometerCountDown(true)
                    .setWhen(now + timer.restRemainingMs())
                    .setShowWhen(true)
                    .addAction(0, "+30 秒", action(ACTION_ADD))
                    .addAction(0, "跳过", action(ACTION_SKIP));
        } else {
            Models.SessionExercise ex = timer.exercise();
            String name = ex == null ? "计时" : ex.name;
            int target = timer.targetSec();
            String targetText = target <= 0 ? "" : target >= 60 && ex != null && Kinds.isTimed(ex)
                    ? "目标 " + target / 60 + " 分钟" : "目标 " + target + " 秒";
            nb.setContentTitle(name);
            if (timer.isRunning()) {
                nb.setContentText(targetText.isEmpty() ? "计时中" : "计时中 · " + targetText)
                        .setUsesChronometer(true)
                        .setWhen(now - timer.elapsedMs())
                        .setShowWhen(true)
                        .addAction(0, "暂停", action(ACTION_TOGGLE));
            } else {
                long s = timer.elapsedMs() / 1000;
                nb.setContentText(String.format(Locale.US, "已暂停 %d:%02d", s / 60, s % 60)
                                + (targetText.isEmpty() ? "" : " · " + targetText))
                        .setShowWhen(false)
                        .addAction(0, "继续", action(ACTION_TOGGLE));
            }
            nb.addAction(0, "完成", action(ACTION_FINISH));
        }
        return nb.build();
    }

    /** 休息结束 / 达到目标：轻微震动两下 + 弹出提醒 */
    private void alert(String title, String text) {
        vibrate(this);
        Notification n = new NotificationCompat.Builder(this, CHANNEL_ALERT)
                .setSmallIcon(R.drawable.ic_fitness)
                .setContentTitle(title)
                .setContentText(text)
                .setPriority(NotificationCompat.PRIORITY_HIGH)
                .setCategory(NotificationCompat.CATEGORY_REMINDER)
                .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
                .setAutoCancel(true)
                .setTimeoutAfter(60_000)
                .setContentIntent(openApp())
                .build();
        try {
            NotificationManagerCompat.from(this).notify(ID_ALERT, n);
        } catch (SecurityException ignored) {
            // 没有通知权限时只震动
        }
    }

    public static void vibrate(Context context) {
        Vibrator vibrator;
        if (Build.VERSION.SDK_INT >= 31) {
            VibratorManager vm = context.getSystemService(VibratorManager.class);
            vibrator = vm == null ? null : vm.getDefaultVibrator();
        } else {
            vibrator = context.getSystemService(Vibrator.class);
        }
        if (vibrator == null || !vibrator.hasVibrator()) return;
        vibrator.vibrate(VibrationEffect.createWaveform(new long[]{0, 180, 120, 180}, -1));
    }

    private PendingIntent action(String action) {
        Intent intent = new Intent(this, TimerService.class).setAction(action);
        return PendingIntent.getService(this, action.hashCode(), intent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    private PendingIntent openApp() {
        Intent intent = new Intent(this, MainActivity.class)
                .setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        return PendingIntent.getActivity(this, 0, intent, PendingIntent.FLAG_IMMUTABLE);
    }

    public static void createChannels(Context context) {
        NotificationManager nm = context.getSystemService(NotificationManager.class);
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
        running = false;
        super.onDestroy();
    }

    @Nullable
    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
