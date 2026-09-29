package com.example.evolve.ui;

import android.content.Intent;
import android.os.Bundle;

import androidx.appcompat.app.AppCompatActivity;
import androidx.fragment.app.Fragment;
import androidx.fragment.app.FragmentManager;
import androidx.fragment.app.FragmentTransaction;

import com.example.evolve.R;
import com.example.evolve.data.Format;
import com.example.evolve.data.Prefs;
import com.example.evolve.databinding.ActivityMainBinding;

public class MainActivity extends AppCompatActivity {
    static final int TAB_TODAY = 0;
    static final int TAB_COACH = 2;

    static final int TAB_PROFILE = 4;

    private static final String[] TAGS = {"today", "diet", "coach", "stats", "profile"};
    private static final int[] NAV_IDS = {
            R.id.nav_today, R.id.nav_diet, R.id.nav_coach, R.id.nav_stats, R.id.nav_profile,
    };
    private static final String KEY_TAB = "tab";

    private final Fragment[] tabs = new Fragment[TAGS.length];
    private ActivityMainBinding b;
    private int current;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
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

        if (Format.isBlank(Prefs.serverUrl(this))) {
            startActivity(new Intent(this, SettingsActivity.class));
        } else {
            Updater.checkOnLaunch(this);
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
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
