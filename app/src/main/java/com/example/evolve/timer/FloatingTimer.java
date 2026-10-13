package com.example.evolve.timer;

import android.annotation.SuppressLint;
import android.content.ActivityNotFoundException;
import android.content.Context;
import android.content.Intent;
import android.graphics.PixelFormat;
import android.hardware.display.DisplayManager;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
import android.text.format.DateUtils;
import android.view.Display;
import android.view.Gravity;
import android.view.LayoutInflater;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewConfiguration;
import android.view.WindowManager;
import android.widget.TextView;

import androidx.annotation.Nullable;

import com.example.evolve.R;
import com.example.evolve.data.Prefs;

/**
 * 悬浮窗倒计时：切到其他 App 时，屏幕顶部挂一个小胶囊显示休息剩余时间（正向计时显示已计时长），
 * 不用切回来看还剩多久。可以拖动，位置会记住；点一下回到 Evolve。
 * 训练页自己就显示着计时，所以在训练页时收起来。由 TimerService 跟着计时状态显示 / 更新 / 移除。
 * 需要用户在系统设置里允许「显示在其他应用上层」。
 * 悬浮窗由 Evolve 自己的进程绘制：系统冻结了后台的 Evolve（小米等），它就停住不动，
 * 这时只能在系统设置里允许 Evolve 后台运行；通知栏的计时由系统绘制，不受影响。
 * 锁屏上系统不显示任何悬浮窗，锁屏看的是通知。
 */
public final class FloatingTimer {
    private final Context context;
    private final WindowManager wm;
    @Nullable private View view;
    private WindowManager.LayoutParams params;
    private TextView label;
    private TextView time;

    FloatingTimer(Context service) {
        int type = overlayType();
        Context ctx = service;
        if (Build.VERSION.SDK_INT >= 30) {
            // Service 不是界面 Context，悬浮窗要用对应窗口类型的 WindowContext
            Display display = service.getSystemService(DisplayManager.class).getDisplay(Display.DEFAULT_DISPLAY);
            ctx = service.createDisplayContext(display).createWindowContext(type, null);
        }
        context = ctx;
        wm = ctx.getSystemService(WindowManager.class);
    }

    public static boolean hasPermission(Context context) {
        return Settings.canDrawOverlays(context);
    }

    /** 打开系统的「显示在其他应用上层」设置；部分系统不认带包名的跳转，就打开总列表 */
    public static void openPermissionSettings(Context context) {
        Intent intent = new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                Uri.parse("package:" + context.getPackageName()));
        try {
            context.startActivity(intent);
        } catch (ActivityNotFoundException e) {
            try {
                context.startActivity(new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION));
            } catch (ActivityNotFoundException ignored) {
                // 极少数系统没有这个页面，只能让用户自己去系统设置里找
            }
        }
    }

    /** 按计时状态显示或收起；pageVisible 表示训练页正在前台 */
    void update(boolean pageVisible) {
        WorkoutTimer timer = WorkoutTimer.get();
        if (pageVisible || timer.mode() == WorkoutTimer.Mode.IDLE
                || !Prefs.floatingTimer(context) || !hasPermission(context)) {
            hide();
            return;
        }
        if (view == null && !show()) return;
        label.setText(timer.mode() == WorkoutTimer.Mode.REST ? "休息" : timer.isRunning() ? "计时" : "已暂停");
        refreshTime();
    }

    /** TimerService 每到整秒调用；和训练页、通知栏一样按整秒向下取整显示 */
    void refreshTime() {
        if (view == null) return;
        WorkoutTimer timer = WorkoutTimer.get();
        long ms = timer.mode() == WorkoutTimer.Mode.REST ? timer.restRemainingMs() : timer.elapsedMs();
        String text = DateUtils.formatElapsedTime(ms / 1000);
        if (!text.contentEquals(time.getText())) time.setText(text);
    }

    void hide() {
        if (view == null) return;
        try {
            wm.removeViewImmediate(view);
        } catch (RuntimeException ignored) {
            // 已经被系统移除了
        }
        view = null;
    }

    private boolean show() {
        View v = LayoutInflater.from(context).inflate(R.layout.view_floating_timer, null);
        label = v.findViewById(R.id.floating_label);
        time = v.findViewById(R.id.floating_time);

        int[] pos = Prefs.floatingPosition(context, dp(6));
        params = new WindowManager.LayoutParams(
                WindowManager.LayoutParams.WRAP_CONTENT, WindowManager.LayoutParams.WRAP_CONTENT,
                overlayType(),
                // 不抢焦点、不拦截胶囊以外的触摸，下面的 App 照常使用
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL,
                PixelFormat.TRANSLUCENT);
        params.gravity = Gravity.TOP | Gravity.CENTER_HORIZONTAL;
        params.x = pos[0];
        params.y = pos[1];
        enableDrag(v);
        v.setOnClickListener(x -> openApp());
        try {
            wm.addView(v, params);
        } catch (RuntimeException e) {
            return false; // 权限刚被收回等情况
        }
        view = v;
        return true;
    }

    /** 拖动换位置（松手后记住），没拖动就当作点击 */
    @SuppressLint("ClickableViewAccessibility")
    private void enableDrag(View v) {
        int slop = ViewConfiguration.get(context).getScaledTouchSlop();
        v.setOnTouchListener(new View.OnTouchListener() {
            private float downX, downY;
            private int startX, startY;
            private boolean dragging;

            @Override
            public boolean onTouch(View view, MotionEvent e) {
                switch (e.getActionMasked()) {
                    case MotionEvent.ACTION_DOWN:
                        downX = e.getRawX();
                        downY = e.getRawY();
                        startX = params.x;
                        startY = params.y;
                        dragging = false;
                        return true;
                    case MotionEvent.ACTION_MOVE:
                        float dx = e.getRawX() - downX;
                        float dy = e.getRawY() - downY;
                        if (!dragging && Math.hypot(dx, dy) < slop) return true;
                        dragging = true;
                        // 居中对齐时 x 是相对屏幕中线的偏移，左右各最多移到贴边
                        int maxX = Math.max(0, (screenWidth() - view.getWidth()) / 2);
                        // y 从状态栏下方算起，往下留出状态栏和导航栏的高度
                        int maxY = Math.max(0, screenHeight() - view.getHeight() - dp(96));
                        params.x = clamp(startX + Math.round(dx), -maxX, maxX);
                        params.y = clamp(startY + Math.round(dy), 0, maxY);
                        wm.updateViewLayout(view, params);
                        return true;
                    case MotionEvent.ACTION_UP:
                        if (dragging) Prefs.setFloatingPosition(context, params.x, params.y);
                        else view.performClick();
                        return true;
                    case MotionEvent.ACTION_CANCEL:
                        return true;
                    default:
                        return false;
                }
            }
        });
    }

    /** 回到 Evolve，停在离开时的页面（和点桌面图标一样） */
    private void openApp() {
        Intent intent = context.getPackageManager().getLaunchIntentForPackage(context.getPackageName());
        if (intent == null) return;
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_RESET_TASK_IF_NEEDED);
        try {
            context.startActivity(intent);
        } catch (RuntimeException ignored) {
            // 系统不允许从后台打开时什么也不做，通知栏仍然可以点
        }
    }

    @SuppressWarnings("deprecation") // TYPE_PHONE 只给 Android 7 用
    private static int overlayType() {
        return Build.VERSION.SDK_INT >= 26
                ? WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY
                : WindowManager.LayoutParams.TYPE_PHONE;
    }

    private int screenWidth() {
        return context.getResources().getDisplayMetrics().widthPixels;
    }

    private int screenHeight() {
        return context.getResources().getDisplayMetrics().heightPixels;
    }

    private int dp(int value) {
        return Math.round(value * context.getResources().getDisplayMetrics().density);
    }

    private static int clamp(int value, int min, int max) {
        return Math.max(min, Math.min(max, value));
    }
}
