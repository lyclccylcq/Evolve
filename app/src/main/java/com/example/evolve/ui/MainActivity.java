package com.example.evolve.ui;

import android.content.Intent;
import android.os.Bundle;
import android.view.Menu;
import android.view.MenuItem;

import androidx.appcompat.app.AppCompatActivity;
import androidx.fragment.app.Fragment;
import androidx.fragment.app.FragmentManager;
import androidx.fragment.app.FragmentTransaction;

import com.example.evolve.R;
import com.example.evolve.data.Format;
import com.example.evolve.data.Prefs;
import com.example.evolve.databinding.ActivityMainBinding;

public class MainActivity extends AppCompatActivity {
    private static final String[] TAGS = {"today", "diet", "coach", "history"};
    private static final String[] TITLES = {"今日训练", "饮食", "AI 教练", "训练历史"};
    private static final int[] NAV_IDS = {R.id.nav_today, R.id.nav_diet, R.id.nav_coach, R.id.nav_history};
    private static final int COACH = 2;
    private static final String KEY_TAB = "tab";

    private final Fragment[] tabs = new Fragment[TAGS.length];
    private int current;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        ActivityMainBinding b = ActivityMainBinding.inflate(getLayoutInflater());
        setContentView(b.getRoot());
        setSupportActionBar(b.toolbar);
        InsetsUtil.apply(b.root, b.bottomNav);

        FragmentManager fm = getSupportFragmentManager();
        if (savedInstanceState == null) {
            tabs[0] = new TodayFragment();
            tabs[1] = new DietFragment();
            tabs[2] = ChatFragment.newInstance(ChatFragment.THREAD_COACH);
            tabs[3] = new HistoryFragment();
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
        }
    }

    private void showTab(int index) {
        current = index;
        FragmentTransaction tx = getSupportFragmentManager().beginTransaction();
        for (int i = 0; i < tabs.length; i++) {
            if (i == index) tx.show(tabs[i]);
            else tx.hide(tabs[i]);
        }
        tx.commit();
        setTitle(TITLES[index]);
        invalidateOptionsMenu();
    }

    @Override
    protected void onSaveInstanceState(Bundle outState) {
        super.onSaveInstanceState(outState);
        outState.putInt(KEY_TAB, current);
    }

    @Override
    public boolean onCreateOptionsMenu(Menu menu) {
        getMenuInflater().inflate(R.menu.main_menu, menu);
        return true;
    }

    @Override
    public boolean onPrepareOptionsMenu(Menu menu) {
        menu.findItem(R.id.action_clear_chat).setVisible(current == COACH);
        return super.onPrepareOptionsMenu(menu);
    }

    @Override
    public boolean onOptionsItemSelected(MenuItem item) {
        if (item.getItemId() == R.id.action_settings) {
            startActivity(new Intent(this, SettingsActivity.class));
            return true;
        }
        if (item.getItemId() == R.id.action_clear_chat) {
            ((ChatFragment) tabs[COACH]).confirmClear();
            return true;
        }
        return super.onOptionsItemSelected(item);
    }
}
