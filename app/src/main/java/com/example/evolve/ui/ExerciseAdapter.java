package com.example.evolve.ui;

import android.content.Context;
import android.graphics.Color;
import android.text.SpannableStringBuilder;
import android.text.Spanned;
import android.text.style.RelativeSizeSpan;
import android.widget.LinearLayout;
import android.os.SystemClock;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.TextView;

import androidx.annotation.NonNull;
import androidx.core.content.ContextCompat;
import androidx.recyclerview.widget.RecyclerView;

import com.example.evolve.R;
import com.example.evolve.data.Format;
import com.example.evolve.data.Kinds;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.ItemEquipmentHeaderBinding;
import com.example.evolve.databinding.ItemExerciseBinding;
import com.example.evolve.timer.WorkoutTimer;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/** 今天的动作，按「热身 → 力量 → 核心 → 有氧」分组显示。 */
class ExerciseAdapter extends RecyclerView.Adapter<RecyclerView.ViewHolder> {
    interface Listener {
        void onLogSet(Models.SessionExercise exercise);

        void onDeleteSet(Models.SessionExercise exercise, Models.SetLog set);

        void onDeleteExercise(Models.SessionExercise exercise);
    }

    private static final int HEADER = 0;
    private static final int ITEM = 1;

    private final Listener listener;
    /** 分组标题（String）或动作 */
    private final List<Object> rows = new ArrayList<>();
    private boolean editable;
    /** 训练进行中才显示计时器；完成后只能手动补记 */
    private boolean live;
    private boolean focused;

    ExerciseAdapter(Listener listener) {
        this.listener = listener;
    }

    void submit(List<Models.SessionExercise> exercises, boolean editable, boolean live) {
        this.focused = false;
        this.editable = editable;
        this.live = live;
        rows.clear();
        List<List<Models.SessionExercise>> groups = new ArrayList<>();
        for (int i = 0; i < Kinds.ORDER.length; i++) groups.add(new ArrayList<>());
        if (exercises != null) {
            for (Models.SessionExercise ex : exercises) groups.get(Kinds.index(ex.kind)).add(ex);
        }
        int nonEmpty = 0;
        for (List<Models.SessionExercise> g : groups) if (!g.isEmpty()) nonEmpty++;
        for (int i = 0; i < groups.size(); i++) {
            if (groups.get(i).isEmpty()) continue;
            // 只有力量动作时（旧的训练记录）不需要分组标题
            if (nonEmpty > 1) rows.add(Kinds.LABELS[i]);
            rows.addAll(groups.get(i));
        }
        notifyDataSetChanged();
    }

    void submitFocused(Models.SessionExercise exercise) {
        focused = true;
        editable = true;
        live = true;
        rows.clear();
        rows.add(exercise);
        notifyDataSetChanged();
    }

    @Override
    public int getItemViewType(int position) {
        return rows.get(position) instanceof String ? HEADER : ITEM;
    }

    @NonNull
    @Override
    public RecyclerView.ViewHolder onCreateViewHolder(@NonNull ViewGroup parent, int viewType) {
        LayoutInflater inflater = LayoutInflater.from(parent.getContext());
        if (viewType == HEADER) {
            return new HeaderHolder(ItemEquipmentHeaderBinding.inflate(inflater, parent, false));
        }
        return new Holder(ItemExerciseBinding.inflate(inflater, parent, false));
    }

    @Override
    public void onBindViewHolder(@NonNull RecyclerView.ViewHolder holder, int position) {
        Object row = rows.get(position);
        if (holder instanceof HeaderHolder) {
            ((HeaderHolder) holder).b.title.setText((String) row);
            return;
        }
        Holder h = (Holder) holder;
        Models.SessionExercise ex = (Models.SessionExercise) row;
        Context ctx = h.itemView.getContext();
        int pad = dp(ctx, focused ? 0 : 18);
        h.b.content.setPadding(pad, pad, pad, pad);
        h.b.getRoot().setCardBackgroundColor(focused ? Color.TRANSPARENT : ContextCompat.getColor(ctx, R.color.card));
        h.b.getRoot().setRadius(dp(ctx, focused ? 0 : 20));
        h.b.index.setVisibility(focused ? View.GONE : View.VISIBLE);
        h.b.focusLabel.setVisibility(focused ? View.VISIBLE : View.GONE);
        h.b.focusTarget.setVisibility(focused ? View.VISIBLE : View.GONE);
        h.b.target.setVisibility(focused ? View.GONE : View.VISIBLE);
        h.b.name.setTextSize(TypedValue.COMPLEX_UNIT_SP, focused ? 24 : 17);
        h.b.historyLabel.setVisibility(ex.sets.isEmpty() ? View.GONE : View.VISIBLE);
        h.b.historyLabel.setText(ctx.getString(Kinds.isTimed(ex)
                ? R.string.training_records_done : R.string.training_sets_done, ex.sets.size()));
        if (focused) {
            targetValue(h.b.focusWeight, Kinds.isTimed(ex) ? "计时" : TrainingPresentation.weightValue(ex),
                    Kinds.isTimed(ex) ? "" : TrainingPresentation.weightUnit(ex));
            targetValue(h.b.focusReps, TrainingPresentation.repsValue(ex), TrainingPresentation.repsUnit(ex));
            h.b.focusWeightLabel.setText(Kinds.isTimed(ex) ? R.string.training_record_method
                    : ex.targetWeight > 0 ? R.string.training_target_weight : R.string.training_bodyweight_label);
            h.b.focusRepsLabel.setText(Kinds.isTimed(ex) || Kinds.isSeconds(ex)
                    ? R.string.training_target_duration : R.string.training_target_reps);
        }
        h.b.index.setText(String.format(Locale.US, "%02d", numberOf(position)));
        h.b.name.setText(ex.name);
        h.b.nameRow.setOnClickListener(v -> GuideSheet.show(v.getContext(), ex.name));
        h.b.notes.setVisibility(Format.isBlank(ex.notes) ? View.GONE : View.VISIBLE);
        h.b.notes.setText(ex.notes);
        if (Kinds.isTimed(ex)) {
            bindTimed(h, ctx, ex);
        } else {
            bindSets(h, ctx, ex);
        }
        h.itemView.setOnLongClickListener(editable ? v -> {
            listener.onDeleteExercise(ex);
            return true;
        } : null);
        h.itemView.setLongClickable(editable);
    }

    /** History contains completed records only; the target panel describes the current set. */
    private void bindSets(Holder h, Context ctx, Models.SessionExercise ex) {
        int done = ex.sets.size();
        boolean complete = TrainingPresentation.complete(ex);
        boolean seconds = Kinds.isSeconds(ex);
        h.b.target.setText(targetText(ex, seconds));
        setProgress(h, ctx, complete, done + " / " + ex.targetSets);
        if (focused) {
            h.b.progress.setText(ctx.getString(complete ? R.string.training_sets_done
                    : R.string.training_set_progress, complete ? done : done + 1, TrainingPresentation.targetSets(ex)));
            h.b.progress.setTextColor(ContextCompat.getColor(ctx, R.color.ink2));
        }
        bindHistory(h, ctx, ex);
        if (seconds) {
            h.b.logButton.setVisibility(View.GONE);
            bindTimer(h, ex, "目标 " + WorkoutTimer.targetSeconds(ex) + " 秒 · 第 " + (done + 1) + " 组");
        } else {
            hideTimer(h);
            h.b.logButton.setVisibility(editable ? View.VISIBLE : View.GONE);
            h.b.logButton.setText(focused ? ctx.getString(R.string.training_log_set)
                    : complete ? "再加一组" : "记录第 " + (done + 1) + " 组");
            h.b.logButton.setIcon(null);
            h.b.logButton.setOnClickListener(v -> listener.onLogSet(ex));
            h.b.manualButton.setVisibility(focused && editable ? View.VISIBLE : View.GONE);
            h.b.manualButton.setText(R.string.training_adjust);
            h.b.manualButton.setOnClickListener(v -> listener.onLogSet(ex));
        }
    }

    private void bindHistory(Holder h, Context ctx, Models.SessionExercise ex) {
        h.b.setsGroup.removeAllViews();
        for (int i = 0; i < ex.sets.size(); i++) {
            Models.SetLog set = ex.sets.get(i);
            String summary = TrainingPresentation.recordSummary(ex, set);
            TextView token = slot(ctx);
            token.setText((i + 1) + "   " + summary + "  ✓");
            token.setBackgroundResource(R.drawable.bg_training_record);
            token.setTextColor(ContextCompat.getColor(ctx, R.color.ink));
            if (editable) {
                token.setContentDescription(ctx.getString(R.string.training_history_description, i + 1, summary));
                token.setOnClickListener(v -> listener.onDeleteSet(ex, set));
            }
            h.b.setsGroup.addView(token);
        }
        h.b.setsGroup.setVisibility(ex.sets.isEmpty() ? View.GONE : View.VISIBLE);
    }

    /** 核心动作不负重时不显示「自重」，按次数或秒数显示；力量动作照常显示重量 */
    private static String targetText(Models.SessionExercise ex, boolean seconds) {
        String reps = ex.targetReps == null ? "" : ex.targetReps.replace("秒", "").trim();
        String text = ex.targetSets + " × " + reps + (seconds ? " 秒" : " 次");
        if (ex.targetWeight > 0) {
            text += " · " + Format.weight(ex.targetWeight);
        } else if (!"core".equals(ex.kind)) {
            text += " · 自重";
        }
        return text + (ex.restSec > 0 ? " · 休息 " + Format.rest(ex.restSec) : "");
    }

    /** 热身和有氧：卡片上正向计时，点「完成」记录时长；做完一次就算完成 */
    private void bindTimed(Holder h, Context ctx, Models.SessionExercise ex) {
        boolean done = !ex.sets.isEmpty();
        h.b.target.setText(ex.targetReps);
        setProgress(h, ctx, done, "");

        bindHistory(h, ctx, ex);
        if (focused && !done) h.b.progress.setText("计时完成后记录");
        h.b.logButton.setVisibility(View.GONE);
        // 做完就收起计时；时长记错了点一下时长可以删除重记
        if (done && !WorkoutTimer.get().isTiming(ex.id)) {
            hideTimer(h);
        } else {
            bindTimer(h, ex, "目标 " + ex.targetReps);
        }
    }

    /** 卡片上的计时器：只有正在计时的那一项在走，其余显示 00:00 */
    private void bindTimer(Holder h, Models.SessionExercise ex, String hint) {
        WorkoutTimer timer = WorkoutTimer.get();
        boolean mine = timer.isTiming(ex.id);
        boolean other = timer.mode() == WorkoutTimer.Mode.STOPWATCH && !mine;
        h.b.timerRow.setVisibility(editable && live ? View.VISIBLE : View.GONE);
        // 计时中隐藏「手动填写」但保留位置，避免卡片变矮、列表跳动
        h.b.manualButton.setVisibility(!editable ? View.GONE : mine ? View.INVISIBLE : View.VISIBLE);
        h.b.manualButton.setText(live ? "手动填写" : "补记");
        h.b.manualButton.setOnClickListener(v -> listener.onLogSet(ex));
        if (!editable || !live) return;

        long elapsed = mine ? timer.elapsedMs() : 0;
        h.b.timerText.setBase(SystemClock.elapsedRealtime() - elapsed);
        if (mine && timer.isRunning()) {
            h.b.timerText.start();
        } else {
            h.b.timerText.stop();
        }
        h.b.timerHint.setText(other ? "先结束正在计时的项目" : mine && !timer.isRunning() ? "已暂停 · " + hint : hint);

        h.b.timerToggle.setIconResource(mine && timer.isRunning() ? R.drawable.ic_pause : R.drawable.ic_play);
        h.b.timerToggle.setEnabled(!other);
        h.b.timerToggle.setOnClickListener(v -> {
            if (mine) {
                timer.toggleStopwatch(v.getContext());
            } else {
                timer.startStopwatch(v.getContext(), ex);
            }
        });
        h.b.timerFinish.setEnabled(mine);
        h.b.timerFinish.setOnClickListener(v -> timer.finishStopwatch(v.getContext()));
    }

    private static void hideTimer(Holder h) {
        h.b.timerText.stop();
        h.b.timerRow.setVisibility(View.GONE);
        h.b.manualButton.setVisibility(View.GONE);
    }

    private static void setProgress(Holder h, Context ctx, boolean complete, String text) {
        if (complete) {
            h.b.progress.setText("✓ 完成");
            h.b.progress.setTextColor(ContextCompat.getColor(ctx, R.color.accent));
        } else {
            h.b.progress.setText(text);
            h.b.progress.setTextColor(ContextCompat.getColor(ctx, R.color.ink3));
        }
    }

    /** 动作编号跳过分组标题 */
    private int numberOf(int position) {
        int n = 0;
        for (int i = 0; i <= position; i++) if (!(rows.get(i) instanceof String)) n++;
        return n;
    }

    private static int dp(Context context, int value) {
        return Math.round(value * context.getResources().getDisplayMetrics().density);
    }

    private static void targetValue(TextView view, String value, String unit) {
        SpannableStringBuilder text = new SpannableStringBuilder(value);
        if (!unit.isEmpty()) {
            int start = text.length();
            text.append(" ").append(unit);
            text.setSpan(new RelativeSizeSpan(.45f), start, text.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        }
        view.setText(text);
    }

    private static TextView slot(Context ctx) {
        TextView tv = new TextView(ctx);
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        params.setMarginEnd(dp(ctx, 8));
        tv.setLayoutParams(params);
        tv.setMinHeight(dp(ctx, 48));
        tv.setPadding(dp(ctx, 12), dp(ctx, 8), dp(ctx, 12), dp(ctx, 8));
        tv.setGravity(Gravity.CENTER);
        tv.setTextSize(TypedValue.COMPLEX_UNIT_SP, 14);
        tv.setFontFeatureSettings("tnum");
        tv.setSingleLine(true);
        return tv;
    }

    @Override public void onViewRecycled(@NonNull RecyclerView.ViewHolder holder) {
        if (holder instanceof Holder) ((Holder) holder).b.timerText.stop();
        super.onViewRecycled(holder);
    }

    @Override
    public int getItemCount() {
        return rows.size();
    }

    static class HeaderHolder extends RecyclerView.ViewHolder {
        final ItemEquipmentHeaderBinding b;

        HeaderHolder(ItemEquipmentHeaderBinding b) {
            super(b.getRoot());
            this.b = b;
        }
    }

    static class Holder extends RecyclerView.ViewHolder {
        final ItemExerciseBinding b;

        Holder(ItemExerciseBinding b) {
            super(b.getRoot());
            this.b = b;
        }
    }
}
