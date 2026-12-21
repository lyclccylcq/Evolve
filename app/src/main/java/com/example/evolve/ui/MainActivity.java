package com.example.evolve.ui;

import android.Manifest;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Bundle;
import android.widget.Toast;

import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;

import androidx.appcompat.app.AppCompatActivity;
import androidx.core.content.ContextCompat;
import androidx.fragment.app.Fragment;
import androidx.fragment.app.FragmentManager;
import androidx.fragment.app.FragmentTransaction;

import com.example.evolve.R;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Prefs;
import com.example.evolve.databinding.ActivityMainBinding;
import com.example.evolve.timer.WorkoutTimer;

public class MainActivity extends AppCompatActivity {
    static final int TAB_TODAY = 0;
    static final int TAB_COACH = 2;

    static final int TAB_PROFILE = 4;
    static final String EXTRA_TAB = "start_tab";
    static final String EXTRA_BODY = "start_body";
    static final String EXTRA_EQUIPMENT = "start_equipment";

    private static final String[] TAGS = {"today", "diet", "coach", "stats", "profile"};
    private static final int[] NAV_IDS = {
            R.id.nav_today, R.id.nav_diet, R.id.nav_coach, R.id.nav_stats, R.id.nav_profile,
    };
    private static final String KEY_TAB = "tab";

    private final Fragment[] tabs = new Fragment[TAGS.length];
    private ActivityMainBinding b;
    private int current;
    private String account;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        if (!ApiClient.isConfigured(this) || Prefs.token(this).trim().isEmpty()) {
            startActivity(new Intent(this, WelcomeActivity.class));
            finish();
            return;
        }
        if (Prefs.quickStartPending(this)) {
            startActivity(new Intent(this, QuickStartActivity.class));
            finish();
            return;
        }
        account = ApiClient.accountKey(this);
        b = ActivityMainBinding.inflate(getLayoutInflater());
        setContentView(b.getRoot());
        InsetsUtil.apply(b.root, b.bottomBar);

        FragmentManager fm = getSupportFragmentManager();
        if (savedInstanceState == null) {
            tabs[0] = new TodayFragment();
            tabs[1] = new DietFragment();
            tabs[2] = ChatFragment.newInstance(ChatFragment.THREAD_COACH, null);
            tabs[3] = new StatsFragment();
            tabs[4] = new ProfileFragment();
            boolean gear = getIntent().getBooleanExtra(EXTRA_EQUIPMENT, false);
            boolean body = getIntent().getBooleanExtra(EXTRA_BODY, false);
            if (gear || body) {
                Bundle args = new Bundle();
                args.putBoolean(EXTRA_EQUIPMENT, gear);
                args.putBoolean(EXTRA_BODY, body);
                tabs[4].setArguments(args);
            }
            current = getIntent().getIntExtra(EXTRA_TAB, TAB_TODAY);
            if (current < 0 || current >= tabs.length) current = TAB_TODAY;
            FragmentTransaction tx = fm.beginTransaction();
            for (int i = 0; i < tabs.length; i++) {
                tx.add(R.id.container, tabs[i], TAGS[i]);
                if (i != 0) tx.hide(tabs[i]);
            }
            tx.commitNow();
        } else {
            for (int i = 0; i < tabs.length; i++) tabs[i] = fm.findFragmentByTag(TAGS[i]);
            current = savedInstanceState.getInt(KEY_TAB);
        }
        showTab(current);

        b.bottomNav.setOnItemSelectedListener(item -> {
            for (int i = 0; i < NAV_IDS.length; i++) {
                if (NAV_IDS[i] == item.getItemId()) showTab(i);
            }
            return true;
        });
        b.bottomNav.setSelectedItemId(NAV_IDS[current]);

        // 还没填口令也检查更新（不需要口令），这样换了口令、重装的手机也能拿到新版本
        Updater.checkOnLaunch(this);
        requestNotificationPermission();
        WorkoutTimer.get().restore(this);
    }

    /** 休息倒计时常驻通知栏、休息结束提醒都需要通知权限（Android 13 起要单独申请） */
    private void requestNotificationPermission() {
        if (Build.VERSION.SDK_INT < 33) return;
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS)
                == PackageManager.PERMISSION_GRANTED) return;
        notificationPermission.launch(Manifest.permission.POST_NOTIFICATIONS);
    }

    private final ActivityResultLauncher<String> notificationPermission =
            registerForActivityResult(new ActivityResultContracts.RequestPermission(), granted -> {
                if (!granted) {
                    Toast.makeText(this, "没有通知权限：休息结束时只会震动，通知栏不会显示计时", Toast.LENGTH_LONG).show();
                }
            });

    @Override
    protected void onResume() {
        super.onResume();
        if (b == null || isFinishing()) return;
        if (!account.equals(ApiClient.accountKey(this))) {
            AccountSession.openHome(this, TAB_TODAY, false);
            return;
        }
        Updater.resumePendingInstall(this);
    }

    /** 供页面内按钮跳转到其他标签页。 */
    void selectTab(int index) {
        b.bottomNav.setSelectedItemId(NAV_IDS[index]);
    }

    private void showTab(int index) {
        current = index;
        FragmentTransaction tx = getSupportFragmentManager().beginTransaction();
        for (int i = 0; i < tabs.length; i++) {
            if (i == index) tx.show(tabs[i]);
            else tx.hide(tabs[i]);
        }
        tx.commit();
    }

    @Override
    protected void onSaveInstanceState(Bundle outState) {
        super.onSaveInstanceState(outState);
        outState.putInt(KEY_TAB, current);
    }
}
