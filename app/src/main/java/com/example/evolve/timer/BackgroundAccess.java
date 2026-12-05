package com.example.evolve.timer;

import android.app.AlarmManager;
import android.app.Notification;
import android.app.NotificationManager;
import android.content.ActivityNotFoundException;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.PowerManager;
import android.provider.Settings;

/**
 * 让计时在锁屏和其他 App 里也能看：
 * - 锁屏：系统不显示悬浮窗，看的是计时通知。小米等系统默认不在锁屏显示第三方 App 的通知，要在通知设置里打开
 * - 后台：系统冻结后台的 Evolve 时悬浮窗会停住不动，要允许 Evolve 不受限制地在后台运行
 * - 实时活动（Android 16 QPR1 起）：计时通知由系统显示在状态栏胶囊和锁屏顶部，系统自己走时，Evolve 被冻结也不停
 * 这几个开关 App 都改不了，只能带用户去对应的系统设置页。
 */
public final class BackgroundAccess {
    private BackgroundAccess() {}

    /** 系统能不能把通知升级成实时活动：请求升级的接口是 Android 16 QPR1 加的，编译用的 SDK 36 里还没有，只能按方法是否存在判断 */
    private static final boolean SUPPORTS_LIVE_UPDATES = Build.VERSION.SDK_INT >= 36 && hasMethod();

    private static boolean hasMethod() {
        try {
            Notification.Builder.class.getMethod("setRequestPromotedOngoing", boolean.class);
            return true;
        } catch (NoSuchMethodException e) {
            return false;
        }
    }

    public static boolean supportsLiveUpdates() {
        return SUPPORTS_LIVE_UPDATES;
    }

    /** 系统支持实时活动，用户也没在 Evolve 的通知设置里关掉 */
    public static boolean liveUpdatesAllowed(Context context) {
        if (!SUPPORTS_LIVE_UPDATES || Build.VERSION.SDK_INT < 36) return false;
        NotificationManager nm = context.getSystemService(NotificationManager.class);
        return nm != null && nm.canPostPromotedNotifications();
    }

    public static boolean isXiaomi() {
        String m = Build.MANUFACTURER.toLowerCase();
        return m.contains("xiaomi") || m.contains("redmi") || m.contains("poco");
    }

    /** Evolve 的通知设置页（小米在这里有「锁屏通知」开关）；实时活动被关掉了的，打开实时活动的开关页 */
    public static void openNotificationSettings(Context context) {
        if (SUPPORTS_LIVE_UPDATES && !liveUpdatesAllowed(context)) {
            Intent promotion = new Intent(Settings.ACTION_APP_NOTIFICATION_PROMOTION_SETTINGS)
                    .putExtra(Settings.EXTRA_APP_PACKAGE, context.getPackageName());
            if (start(context, promotion)) return;
        }
        Intent intent = new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                .putExtra(Settings.EXTRA_APP_PACKAGE, context.getPackageName());
        if (!start(context, intent)) openAppDetails(context);
    }

    /** 系统电池优化是否已经对 Evolve 关闭 */
    public static boolean isUnrestricted(Context context) {
        PowerManager pm = context.getSystemService(PowerManager.class);
        return pm != null && pm.isIgnoringBatteryOptimizations(context.getPackageName());
    }

    /**
     * 允许后台运行：先弹系统的「始终在后台运行」确认框；已经允许了的，小米再打开「省电策略」页（选「无限制」），
     * 其他系统打开应用信息页
     */
    @SuppressWarnings("BatteryLife") // 计时期间要一直显示，属于允许申请的场景；也不上架应用商店
    public static void openBatterySettings(Context context) {
        String pkg = context.getPackageName();
        if (!isUnrestricted(context)
                && start(context, new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:" + pkg)))) {
            return;
        }
        if (isXiaomi()) {
            Intent miui = new Intent()
                    .setComponent(new ComponentName("com.miui.powerkeeper", "com.miui.powerkeeper.ui.HiddenAppsConfigActivity"))
                    .putExtra("package_name", pkg)
                    .putExtra("package_label", "Evolve");
            if (start(context, miui)) return;
        }
        openAppDetails(context);
    }

    /** Android 12 起才有「闹钟和提醒」这个特殊权限 */
    public static boolean needsExactAlarmAccess() {
        return Build.VERSION.SDK_INT >= 31;
    }

    /** 能不能定精确闹钟：息屏时休息结束准时震动靠它 */
    public static boolean canScheduleExactAlarms(Context context) {
        if (Build.VERSION.SDK_INT < 31) return true;
        AlarmManager am = context.getSystemService(AlarmManager.class);
        return am != null && am.canScheduleExactAlarms();
    }

    /** 用户能不能在系统设置里改这个权限；不能的话设置页这一行只显示状态，点了不跳转 */
    public static boolean canChangeExactAlarmAccess(Context context) {
        return RestDeadline.exactAlarmUserControlled(Build.VERSION.SDK_INT, canScheduleExactAlarms(context));
    }

    /** 系统的「闹钟和提醒」授权页；打不开就去应用信息页 */
    public static void openExactAlarmSettings(Context context) {
        if (Build.VERSION.SDK_INT >= 31
                && start(context, new Intent(Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM,
                Uri.parse("package:" + context.getPackageName())))) {
            return;
        }
        openAppDetails(context);
    }

    private static void openAppDetails(Context context) {
        start(context, new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:" + context.getPackageName())));
    }

    private static boolean start(Context context, Intent intent) {
        try {
            context.startActivity(intent);
            return true;
        } catch (ActivityNotFoundException | SecurityException e) {
            return false;
        }
    }
}
