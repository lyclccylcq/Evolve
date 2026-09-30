package com.example.evolve.ui;

import android.content.Context;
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

    ExerciseAdapter(Listener listener) {
        this.listener = listener;
    }

    void submit(List<Models.SessionExercise> exercises, boolean editable, boolean live) {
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

    /** 力量和核心：每组一个格子，做完的显示重量×次数，没做的是虚线空格 */
    private void bindSets(Holder h, Context ctx, Models.SessionExercise ex) {
        int done = ex.sets.size();
        boolean complete = done >= ex.targetSets;
        boolean seconds = Kinds.isSeconds(ex);
        h.b.target.setText(targetText(ex, seconds));
        setProgress(h, ctx, complete, done + " / " + ex.targetSets);

        h.b.setsGroup.removeAllViews();
        int slots = Math.max(ex.targetSets, done);
        for (int i = 0; i < slots; i++) {
            TextView slot = slot(ctx);
            if (i < done) {
                Models.SetLog set = ex.sets.get(i);
                String reps = seconds ? set.reps + " 秒" : set.reps + " 次";
                slot.setText(set.weight > 0 ? Format.num(set.weight) + " × " + set.reps + (seconds ? " 秒" : "") : reps);
                slot.setBackgroundResource(R.drawable.bg_slot_done);
                slot.setTextColor(ContextCompat.getColor(ctx, R.color.ink));
                if (editable) slot.setOnClickListener(v -> listener.onDeleteSet(ex, set));
            } else {
                slot.setText(String.valueOf(i + 1));
                slot.setBackgroundResource(R.drawable.bg_slot_empty);
                slot.setTextColor(ContextCompat.getColor(ctx, R.color.ink3));
            }
            h.b.setsGroup.addView(slot);
        }
        h.b.setsGroup.setVisibility(View.VISIBLE);

        if (seconds) {
            // 平板支撑这类：卡片上直接计时，计完一组自动记录并开始组间休息
            h.b.logButton.setVisibility(View.GONE);
            bindTimer(h, ex, "目标 " + WorkoutTimer.targetSeconds(ex) + " 秒 · 第 " + (done + 1) + " 组");
        } else {
            hideTimer(h);
            h.b.logButton.setVisibility(editable ? View.VISIBLE : View.GONE);
            h.b.logButton.setText(complete ? "再加一组" : "记录第 " + (done + 1) + " 组");
            h.b.logButton.setIconResource(R.drawable.ic_add);
            h.b.logButton.setOnClickListener(v -> listener.onLogSet(ex));
        }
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

        h.b.setsGroup.removeAllViews();
        for (Models.SetLog set : ex.sets) {
            TextView slot = slot(ctx);
            slot.setText(set.reps + " 分钟");
            slot.setBackgroundResource(R.drawable.bg_slot_done);
            slot.setTextColor(ContextCompat.getColor(ctx, R.color.ink));
            if (editable) slot.setOnClickListener(v -> listener.onDeleteSet(ex, set));
            h.b.setsGroup.addView(slot);
        }
        h.b.setsGroup.setVisibility(done ? View.VISIBLE : View.GONE);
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

    private static TextView slot(Context ctx) {
        float density = ctx.getResources().getDisplayMetrics().density;
        TextView tv = new TextView(ctx);
        tv.setLayoutParams(new ViewGroup.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, (int) (36 * density)));
        tv.setMinWidth((int) (64 * density));
        tv.setPadding((int) (12 * density), 0, (int) (12 * density), 0);
        tv.setGravity(Gravity.CENTER);
        tv.setTextSize(TypedValue.COMPLEX_UNIT_SP, 14);
        return tv;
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
