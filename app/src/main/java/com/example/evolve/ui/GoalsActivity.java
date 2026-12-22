package com.example.evolve.ui;

import android.app.Application;
import android.content.Context;
import android.content.Intent;
import android.os.Bundle;
import android.view.View;
import android.widget.EditText;
import android.widget.Toast;

import androidx.appcompat.app.AppCompatActivity;
import androidx.lifecycle.AndroidViewModel;
import androidx.lifecycle.MutableLiveData;
import androidx.lifecycle.ViewModelProvider;

import com.example.evolve.R;
import com.example.evolve.data.AccountScope;
import com.example.evolve.data.ApiCallback;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Models.GoalPlan;
import com.example.evolve.data.Models.Personal;
import com.example.evolve.databinding.ActivityGoalsBinding;
import com.google.android.material.dialog.MaterialAlertDialogBuilder;

import java.util.Collections;
import java.util.Map;

import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;

/** 目标和测量分开提交。仅在明确选择首次制订时进入教练对话。 */
public final class GoalsActivity extends AppCompatActivity {
    private enum Action { CREATE, REVIEW, SAVE, WEIGH, STOP }
    private ActivityGoalsBinding b;
    private State model;
    private boolean bound;
    private boolean resumed;

    static Intent intent(Context context) {
        return new Intent(context, GoalsActivity.class).putExtra("account_scope", AccountScope.forIntent(context));
    }

    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        if (!valid()) { finish(); return; }
        model = new ViewModelProvider(this).get(State.class);
        b = ActivityGoalsBinding.inflate(getLayoutInflater());
        setContentView(b.getRoot());
        InsetsUtil.apply(b.root, null);
        b.back.setOnClickListener(v -> finish());
        b.retry.setOnClickListener(v -> model.load());
        b.modes.setOnCheckedStateChangeListener((group, ids) -> showMode());
        b.weighIn.setOnClickListener(v -> submit(Action.WEIGH));
        b.save.setOnClickListener(v -> submit(!model.plan.hasProgram ? Action.CREATE
                : model.plan.reviewEnabled ? Action.REVIEW : Action.SAVE));
        b.secondary.setOnClickListener(v -> {
            if (model.plan.hasProgram) startActivity(PlanReviewActivity.intent(this, 0));
            else submit(Action.SAVE);
        });
        b.stop.setOnClickListener(v -> new MaterialAlertDialogBuilder(this)
                .setTitle("结束当前目标？")
                .setMessage("移除目标和截止日，保留训练和体重记录。已有周计划仍按复核设置处理。")
                .setNegativeButton("取消", null)
                .setPositiveButton("结束目标", (dialog, which) -> submit(Action.STOP)).show());
        model.updates.observe(this, ignored -> render());
        if (model.plan == null && !model.pending && model.error == null) model.load();
    }

    private boolean valid() {
        return ApiClient.isConfigured(this)
                && AccountScope.forIntent(this).equals(getIntent().getStringExtra("account_scope"));
    }

    @Override protected void onResume() {
        super.onResume();
        resumed = true;
        if (!valid() || model == null) { finish(); return; }
        render();
    }

    @Override protected void onPause() {
        resumed = false;
        super.onPause();
    }

    private void showMode() {
        boolean strength = b.strength.isChecked();
        b.lossTargetBox.setVisibility(strength ? View.GONE : View.VISIBLE);
        b.exerciseBox.setVisibility(strength ? View.VISIBLE : View.GONE);
        b.liftRow.setVisibility(strength ? View.VISIBLE : View.GONE);
        b.hint.setText(strength ? "请沿用力量记录里的动作名。自重填 0 kg，目标负重用于规划，不会直接用作训练重量。"
                : "目标体重适用于 18–64 岁一般成人。孕期等特殊情况请先咨询专业人员。");
    }

    private void bind(GoalPlan p) {
        bound = true;
        boolean started = p.mode != null;
        b.period.setText(started ? "截至 " + p.deadline + "  ·  " + p.note : "目标与周期");
        b.summary.setText(started ? p.summary : "想在这段时间练到什么程度？");
        b.progress.setText(started ? p.progress : "教练会结合身体资料、可用时间、器材和训练记录制定周计划。");
        b.age.setText(GoalForm.display(p.age));
        b.height.setText(GoalForm.display(p.heightCm));
        b.current.setText(p.updateDue ? "" : GoalForm.display(p.currentKg));
        b.weightNote.setText(p.updateDue ? "该复测了。请核对基本信息并输入今天的体重，体重未变也可登记。"
                : p.lastWeight == null ? "每 30 天提醒复测，单独登记体重不会重置周期。"
                : "上次登记 " + p.lastWeight + "  ·  下次提醒 " + p.nextUpdate);
        b.weighIn.setVisibility(p.currentKg > 0 || started ? View.VISIBLE : View.GONE);
        boolean strength = "strength".equals(p.mode);
        b.modes.check(strength ? R.id.strength : R.id.fat_loss);
        b.weeks.setText(p.weeks);
        if (strength) {
            b.exercise.setText(p.exercise);
            b.liftTarget.setText(p.targetKg);
            b.reps.setText(p.reps);
        } else {
            b.lossTarget.setText(p.targetKg);
        }
        showMode();
        b.save.setText(!p.hasProgram ? "保存并请教练制定周计划"
                : p.reviewEnabled ? "保存并查看计划复核" : "保存目标");
        b.secondary.setText(p.hasProgram ? "查看计划复核与设置" : "仅保存目标");
        b.stop.setVisibility(started ? View.VISIBLE : View.GONE);
        b.coachNote.setText((started ? "更改目标或周期会从今天重新计时。" : "")
                + (!p.hasProgram ? "制定周计划会向 AI 教练发送一次请求，使用个人 AI 额度。"
                : p.reviewEnabled ? "保存后教练会复核现有周计划，是否自动采用取决于你的复核设置。"
                : "已关闭自动复核。保存后可在复核页面手动请教练评估。"));
    }

    private void render() {
        if (!valid()) { finish(); return; }
        b.loading.setVisibility(model.pending ? View.VISIBLE : View.GONE);
        b.retry.setVisibility(model.plan == null && !model.pending ? View.VISIBLE : View.GONE);
        b.content.setVisibility(model.plan == null ? View.GONE : View.VISIBLE);
        b.error.setVisibility(model.error == null ? View.GONE : View.VISIBLE);
        b.error.setText(model.error);
        if (model.plan == null) return;
        if (!bound) bind(model.plan);
        for (View v : new View[]{b.save, b.secondary, b.stop, b.weighIn, b.age, b.height, b.current, b.weeks,
                b.exercise, b.reps, b.liftTarget, b.lossTarget, b.strength, b.fatLoss}) {
            v.setEnabled(!model.pending);
        }
        if (model.done == null || !resumed || isFinishing()) return;
        Action done = model.done;
        model.done = null;
        Toast.makeText(this, done == Action.WEIGH ? "已登记今天的体重" :
                done == Action.STOP ? "已结束本阶段目标" : "计划目标已保存", Toast.LENGTH_SHORT).show();
        if (done == Action.CREATE) startActivity(ChatActivity.firstPlan(this));
        else if (done == Action.REVIEW || (done == Action.WEIGH && model.plan.hasProgram && model.plan.reviewEnabled))
            startActivity(PlanReviewActivity.intent(this, 0));
        finish();
    }

    private String input(EditText text) { return text.getText().toString().trim(); }

    private void submit(Action action) {
        if (model.pending || !valid() || model.plan == null) return;
        if (action == Action.STOP) {
            model.save(Collections.singletonMap("plan_mode", ""), action);
            return;
        }
        GoalForm form = new GoalForm();
        form.strength = b.strength.isChecked();
        form.age = input(b.age);
        form.height = input(b.height);
        form.current = input(b.current);
        form.target = input(form.strength ? b.liftTarget : b.lossTarget);
        form.exercise = input(b.exercise);
        form.reps = input(b.reps);
        form.weeks = input(b.weeks);
        try {
            model.save(form.patch(model.plan, action == Action.WEIGH), action);
        } catch (IllegalArgumentException error) {
            model.error = error.getMessage();
            render();
        }
    }

    /** 保留进行中的请求，旋转和恢复不重发写入。 */
    public static final class State extends AndroidViewModel {
        private final MutableLiveData<Void> updates = new MutableLiveData<>();
        private final String account;
        private GoalPlan plan;
        private boolean pending;
        private boolean cleared;
        private String error;
        private Action done;

        public State(Application app) {
            super(app);
            account = ApiClient.accountKey(app);
        }

        private void load() {
            send(ApiClient.get(getApplication()).personal(), null);
        }

        private void save(Map<String, String> patch, Action action) {
            send(ApiClient.get(getApplication()).updateProfile(patch), action);
        }

        private boolean valid() {
            return !cleared && ApiClient.isConfigured(getApplication())
                    && account.equals(ApiClient.accountKey(getApplication()));
        }

        private <T> void send(Call<T> call, Action action) {
            if (pending || !valid()) return;
            pending = true;
            error = null;
            updates.setValue(null);
            call.enqueue(new Callback<T>() {
                @Override public void onResponse(Call<T> call, Response<T> response) {
                    if (!valid()) return;
                    if (!response.isSuccessful()) {
                        error = ApiCallback.errorMessage(response);
                    } else if (action == null) {
                        Personal body = (Personal) response.body();
                        plan = body == null ? null : body.goalPlan;
                        if (plan == null) error = "没有收到计划资料，请确认服务器已更新";
                    } else if (response.body() == null) {
                        error = "保存结果待确认，请重新打开计划模式核对";
                    } else {
                        done = action;
                    }
                    pending = false;
                    updates.setValue(null);
                }

                @Override public void onFailure(Call<T> call, Throwable cause) {
                    if (!valid()) return;
                    pending = false;
                    error = action == null ? "连接服务器失败，请重试" : "保存结果待确认，请重新打开计划模式核对";
                    updates.setValue(null);
                }
            });
        }

        @Override protected void onCleared() { cleared = true; }
    }
}
