package com.example.evolve.ui;

import android.content.Intent;
import android.os.Bundle;
import android.widget.Toast;

import androidx.appcompat.app.AppCompatActivity;

import com.example.evolve.data.Prefs;
import com.example.evolve.databinding.ActivityQuickStartBinding;

/** 可随时回看的入门步骤，按钮直达真正操作页面。 */
public class QuickStartActivity extends AppCompatActivity {
    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        if (Prefs.token(this).trim().isEmpty()) {
            startActivity(new Intent(this, WelcomeActivity.class));
            finish();
            return;
        }
        ActivityQuickStartBinding b = ActivityQuickStartBinding.inflate(getLayoutInflater());
        setContentView(b.getRoot());
        InsetsUtil.apply(b.root, null);
        b.aiSettingsButton.setOnClickListener(v -> startActivity(new Intent(this, AiSettingsActivity.class)));
        b.copyToken.setOnClickListener(v -> AccountSession.copyToken(this));
        b.profileButton.setOnClickListener(v -> go(MainActivity.TAB_PROFILE, false));
        b.equipmentButton.setOnClickListener(v -> go(MainActivity.TAB_PROFILE, true));
        b.coachButton.setOnClickListener(v -> go(MainActivity.TAB_COACH, false));
        b.startButton.setOnClickListener(v -> go(MainActivity.TAB_TODAY, false));
    }

    private void go(int tab, boolean equipment) {
        if (!Prefs.finishQuickStart(this)) {
            Toast.makeText(this, "无法保存引导进度，请稍后重试", Toast.LENGTH_LONG).show();
            return;
        }
        AccountSession.openHome(this, tab, equipment, tab == MainActivity.TAB_PROFILE && !equipment);
    }
}
