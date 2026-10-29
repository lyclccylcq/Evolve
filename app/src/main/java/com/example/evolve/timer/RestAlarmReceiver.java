package com.example.evolve.timer;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

/** 休息结束的闹钟（RestAlarm 定的，不对外开放）：核对代号后震动提醒 */
public class RestAlarmReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        if (!RestAlarm.ACTION_DUE.equals(intent.getAction())) return;
        long token = intent.getLongExtra(RestAlarm.EXTRA_GENERATION, Long.MIN_VALUE);
        if (token < 0) return; // 不带代号的不认，免得被当成 ANY
        RestAlarm.deliver(context, token);
    }
}
