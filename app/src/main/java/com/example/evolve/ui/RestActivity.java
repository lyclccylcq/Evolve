package com.example.evolve.ui;

import android.content.Context;
import android.content.Intent;
import android.graphics.Bitmap;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.View;
import android.widget.TextView;
import androidx.appcompat.app.AppCompatActivity;
import androidx.core.view.WindowCompat;
import com.example.evolve.R;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Kinds;
import com.example.evolve.databinding.ActivityRestBinding;
import com.example.evolve.timer.RestProgress;
import com.example.evolve.timer.RestTarget;
import com.example.evolve.timer.TimerService;
import com.example.evolve.timer.WorkoutTimer;

/** In-app rest focus view. Guidance and navigation never change the authoritative rest. */
public final class RestActivity extends AppCompatActivity implements WorkoutTimer.Listener {
    private ActivityRestBinding b;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private boolean visible;
    private String account;
    private RestTarget shownTarget;
    private boolean targetRendered;
    private String shownLabel;
    private GuideSheet.Handle guide;
    private boolean reopenGuide;

    static Intent intent(Context context) { return new Intent(context, RestActivity.class); }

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
        reopenGuide = state != null && state.getBoolean("guide_open");
        b = ActivityRestBinding.inflate(getLayoutInflater());
        setContentView(b.getRoot());
        InsetsUtil.apply(b.root, null);
        WindowCompat.getInsetsController(getWindow(), b.root).setAppearanceLightStatusBars(false);
        WindowCompat.getInsetsController(getWindow(), b.root).setAppearanceLightNavigationBars(false);
        b.backButton.setOnClickListener(v -> finish());
        b.addButton.setOnClickListener(v -> WorkoutTimer.get().addRest(this, 30));
        b.skipButton.setOnClickListener(v -> WorkoutTimer.get().skipRest(this));
        b.guideButton.setOnClickListener(v -> openGuide());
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
        if (reopenGuide && !isFinishing()) {
            reopenGuide = false;
            openGuide();
        }
    }

    @Override protected void onPause() {
        visible = false;
        handler.removeCallbacks(tick);
        WorkoutTimer.get().removeListener(this);
        TimerService.setTrainingPageVisible(false);
        super.onPause();
    }

    @Override protected void onStop() {
        reopenGuide = !isFinishing() && guide != null && guide.isShowing();
        closeGuide();
        super.onStop();
    }

    @Override protected void onSaveInstanceState(Bundle state) {
        state.putBoolean("guide_open", reopenGuide || (guide != null && guide.isShowing()));
        super.onSaveInstanceState(state);
    }

    @Override protected void onDestroy() {
        handler.removeCallbacks(tick);
        closeGuide();
        b = null;
        super.onDestroy();
    }

    @Override public void onTimerChanged() {
        if (visible && b != null) render();
    }

    private static void setTextIfChanged(TextView view, String text) {
        if (!text.contentEquals(view.getText())) view.setText(text);
    }

    private void openGuide() {
        WorkoutTimer timer = WorkoutTimer.get();
        RestTarget target = timer.restTarget();
        if (!visible || isFinishing() || target == null || timer.restRemainingMs() <= 0
                || !account.equals(ApiClient.accountKey(this))) return;
        if (guide != null && guide.isShowing()) return;
        GuideSheet.Handle opened = GuideSheet.showRest(this, target.name);
        guide = opened;
        opened.restTime(RestProgress.time(timer.restRemainingMs()));
        opened.onDismiss(() -> {
            if (guide == opened) guide = null;
            if (b != null && !isFinishing()) renderPreviewImage();
        });
    }

    private void closeGuide() {
        GuideSheet.Handle opened = guide;
        guide = null;
        if (opened != null) opened.dismiss();
    }

    private void renderPreviewImage() {
        Bitmap bitmap = shownTarget == null ? null : GuideSheet.cachedImage(this, shownTarget.name);
        b.previewImage.setVisibility(bitmap == null ? View.GONE : View.VISIBLE);
        b.previewPlaceholder.setVisibility(bitmap == null ? View.VISIBLE : View.GONE);
        b.previewImage.setImageBitmap(bitmap);
    }

    private void renderTarget(WorkoutTimer timer) {
        RestTarget target = timer.restTarget();
        if (targetRendered && shownTarget == target && timer.restNext().equals(shownLabel)) return;
        shownLabel = timer.restNext();
        targetRendered = true;
        if (shownTarget != target) closeGuide();
        shownTarget = target;
        b.guideButton.setVisibility(target == null ? View.GONE : View.VISIBLE);
        if (target == null) {
            String next = timer.restNext();
            b.nextLabel.setText(next.isEmpty() ? getString(R.string.rest_no_next) : next);
            b.nextDetail.setVisibility(View.GONE);
        } else {
            b.nextLabel.setText(target.name);
            String detail = TrainingPresentation.targetSummary(target.asExercise());
            b.nextDetail.setText(Kinds.isTimed(target.asExercise()) ? detail
                    : getString(R.string.rest_next_target, target.nextSet, target.totalSets, detail));
            b.nextDetail.setVisibility(View.VISIBLE);
            b.guideButton.setContentDescription(getString(R.string.rest_guide_description, target.name));
        }
        renderPreviewImage();
    }

    private void render() {
        WorkoutTimer timer = WorkoutTimer.get();
        if (timer.mode() != WorkoutTimer.Mode.REST || timer.restRemainingMs() <= 0) {
            // Existing delivery path owns reminders; the UI never creates an alarm or vibration.
            timer.checkRestEnded(this);
            reopenGuide = false;
            closeGuide();
            finish();
            return;
        }
        long remaining = timer.restRemainingMs();
        long total = timer.restDurationMs();
        String text = RestProgress.time(remaining);
        setTextIfChanged(b.restTime, text);
        setTextIfChanged(b.restTotal, getString(R.string.rest_total, RestProgress.time(total)));
        b.restRing.setProgress(RestProgress.fraction(remaining, total));
        renderTarget(timer);
        if (guide != null) guide.restTime(text);
    }
}
