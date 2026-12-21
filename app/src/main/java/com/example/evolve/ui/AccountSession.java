package com.example.evolve.ui;

import android.app.Activity;
import android.content.ClipData;
import android.content.ClipDescription;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.os.Build;
import android.os.PersistableBundle;
import android.widget.Toast;
import androidx.core.app.NotificationManagerCompat;

import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Prefs;
import com.example.evolve.timer.WorkoutTimer;

/** 本机账号边界；不调用删除数据或创建用户接口。 */
final class AccountSession {
    private AccountSession() {}

    static boolean accept(Context context, String server, String token, boolean showGuide) {
        String oldAccount = ApiClient.accountKey(context);
        if (!Prefs.saveAccount(context, server, token, showGuide)) return false;
        if (!oldAccount.equals(ApiClient.accountKey(context))) clearLocal(context);
        return true;
    }

    static boolean signOut(Context context) {
        if (!Prefs.signOut(context)) return false;
        clearLocal(context);
        return true;
    }

    private static void clearLocal(Context context) {
        ApiClient.clearSession();
        WorkoutTimer.get().clearForAccountSwitch(context);
        NotificationManagerCompat.from(context).cancelAll();
        ChatPhoto.clearDrafts(context);
    }

    static void openHome(Activity activity, int tab, boolean equipment) {
        openHome(activity, tab, equipment, false);
    }

    static void openHome(Activity activity, int tab, boolean equipment, boolean body) {
        activity.startActivity(new Intent(activity, MainActivity.class)
                .putExtra(MainActivity.EXTRA_BODY, body)
                .putExtra(MainActivity.EXTRA_TAB, tab)
                .putExtra(MainActivity.EXTRA_EQUIPMENT, equipment)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK));
        activity.finish();
    }

    static void openWelcome(Activity activity) {
        activity.startActivity(new Intent(activity, WelcomeActivity.class)
                .putExtra(WelcomeActivity.EXTRA_LOGIN, true)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK));
        activity.finish();
    }

    static void copyToken(Context context) {
        String token = Prefs.token(context);
        ClipboardManager clipboard = context.getSystemService(ClipboardManager.class);
        if (token.isEmpty() || clipboard == null) return;
        ClipData clip = ClipData.newPlainText("Evolve 访问口令", token);
        if (Build.VERSION.SDK_INT >= 33) {
            PersistableBundle extras = new PersistableBundle();
            extras.putBoolean(ClipDescription.EXTRA_IS_SENSITIVE, true);
            clip.getDescription().setExtras(extras);
        }
        clipboard.setPrimaryClip(clip);
        if (Build.VERSION.SDK_INT < 33) Toast.makeText(context, "访问口令已复制，请妥善保存", Toast.LENGTH_SHORT).show();
    }
}
