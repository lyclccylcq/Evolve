package com.example.evolve.ui;

import android.content.Context;
import android.content.Intent;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.View;
import android.widget.TextView;
import androidx.appcompat.app.AppCompatActivity;
import androidx.core.view.WindowCompat;
import com.example.evolve.R;
import com.example.evolve.data.ApiClient;
import com.example.evolve.databinding.ActivityRestBinding;
import com.example.evolve.timer.RestProgress;
import com.example.evolve.timer.TimerService;
import com.example.evolve.timer.WorkoutTimer;

/** In-app rest focus view. Leaving the page does not stop the rest or its alarm. */
public final class RestActivity extends AppCompatActivity implements WorkoutTimer.Listener {
    private ActivityRestBinding b;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private boolean visible;
    private String account;

    static Intent intent(Context context, String next, String detail) {
        return new Intent(context, RestActivity.class)
                .putExtra("expected_next", next).putExtra("next_detail", detail);
    }

    private final Runnable tick = new Runnable() {
        @Override public void run() {
            if (!visible || b == null) return;
            render();
            if (visible && !isFinishing()) handler.postDelayed(this, 33);
        }
    };

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        if (!ApiClient.isConfigured(this)) { finish(); return; }
        account = ApiClient.accountKey(this);
        b = ActivityRestBinding.inflate(getLayoutInflater());
        setContentView(b.getRoot());
        InsetsUtil.apply(b.root, null);
        WindowCompat.getInsetsController(getWindow(), b.root).setAppearanceLightStatusBars(false);
        WindowCompat.getInsetsController(getWindow(), b.root).setAppearanceLightNavigationBars(false);
        b.backButton.setOnClickListener(v -> finish());
        b.addButton.setOnClickListener(v -> WorkoutTimer.get().addRest(this, 30));
        b.skipButton.setOnClickListener(v -> WorkoutTimer.get().skipRest(this));
        WorkoutTimer.get().restore(this);
    }

    @Override protected void onResume() {
        super.onResume();
        if (b == null || !ApiClient.isConfigured(this)
                || !account.equals(ApiClient.accountKey(this))) { finish(); return; }
        visible = true;
        WorkoutTimer.get().addListener(this);
        TimerService.setTrainingPageVisible(true);
        handler.removeCallbacks(tick);
        tick.run();
    }

    @Override protected void onPause() {
        visible = false;
        handler.removeCallbacks(tick);
        WorkoutTimer.get().removeListener(this);
        TimerService.setTrainingPageVisible(false);
        super.onPause();
    }

    @Override protected void onDestroy() {
        handler.removeCallbacks(tick);
        b = null;
        super.onDestroy();
    }

    @Override public void onTimerChanged() {
        if (visible && b != null) render();
    }

    private static void setTextIfChanged(TextView view, String text) {
        if (!text.contentEquals(view.getText())) view.setText(text);
    }

    private void render() {
        WorkoutTimer timer = WorkoutTimer.get();
        if (timer.mode() != WorkoutTimer.Mode.REST) { finish(); return; }
        long remaining = timer.restRemainingMs();
        long total = timer.restDurationMs();
        String text = RestProgress.time(remaining);
        setTextIfChanged(b.restTime, text);
        setTextIfChanged(b.restTotal, getString(R.string.rest_total, RestProgress.time(total)));
        b.restRing.setProgress(RestProgress.fraction(remaining, total));
        String next = timer.restNext();
        setTextIfChanged(b.nextLabel, next.isEmpty() ? getString(R.string.rest_no_next) : next);
        String detail = getIntent().getStringExtra("next_detail");
        boolean validDetail = next.equals(getIntent().getStringExtra("expected_next"))
                && detail != null && !detail.isEmpty();
        b.nextDetail.setVisibility(validDetail ? View.VISIBLE : View.GONE);
        if (validDetail) setTextIfChanged(b.nextDetail, detail);
        // Same delivery path as the training bar; never schedules a second alarm or vibration.
        timer.checkRestEnded(this);
    }
}
