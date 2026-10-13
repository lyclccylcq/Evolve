package com.example.evolve.timer;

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
 * 这两个开关 App 都改不了，只能带用户去对应的系统设置页。
 */
public final class BackgroundAccess {
    private BackgroundAccess() {}

    public static boolean isXiaomi() {
        String m = Build.MANUFACTURER.toLowerCase();
        return m.contains("xiaomi") || m.contains("redmi") || m.contains("poco");
    }

    /** Evolve 的通知设置页（小米在这里有「锁屏通知」开关） */
    public static void openNotificationSettings(Context context) {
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
