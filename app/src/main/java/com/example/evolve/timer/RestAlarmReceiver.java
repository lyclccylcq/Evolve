package com.example.evolve.timer;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.os.Handler;
import android.os.Looper;

/** 显式休息闹钟、系统改时和本应用升级。接收器不对其他应用开放。 */
public class RestAlarmReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        if (Intent.ACTION_TIME_CHANGED.equals(intent.getAction())
                || Intent.ACTION_MY_PACKAGE_REPLACED.equals(intent.getAction())) {
            RestAlarm.refresh(context);
            return;
        }
        if (!RestAlarm.ACTION_DUE.equals(intent.getAction())) return;
        long token = intent.getLongExtra(RestAlarm.EXTRA_GENERATION, Long.MIN_VALUE);
        if (token < 0) return; // 不带代号的不认，免得被当成 ANY
        // 两次震动共约 480 ms。让广播在短暂的异步震动期间保持活动，避免接收器返回后进程被回收。
        PendingResult result = goAsync();
        try {
            RestAlarm.deliver(context, token);
        } catch (RuntimeException | Error error) {
            result.finish();
            throw error;
        }
        new Handler(Looper.getMainLooper()).postDelayed(result::finish, 1000);
    }
}
