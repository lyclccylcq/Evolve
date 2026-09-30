package com.example.evolve.ui;

import android.content.Context;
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

    ExerciseAdapter(Listener listener) {
        this.listener = listener;
    }

    void submit(List<Models.SessionExercise> exercises, boolean editable) {
        this.editable = editable;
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
        h.b.target.setText(ex.targetSets + " × " + ex.targetReps + (seconds ? "" : " 次") + " · "
                + Format.weight(ex.targetWeight) + (ex.restSec > 0 ? " · 休息 " + Format.rest(ex.restSec) : ""));
        setProgress(h, ctx, complete, done + " / " + ex.targetSets);

        h.b.setsGroup.removeAllViews();
        int slots = Math.max(ex.targetSets, done);
        for (int i = 0; i < slots; i++) {
            TextView slot = slot(ctx);
            if (i < done) {
                Models.SetLog set = ex.sets.get(i);
                String reps = seconds ? set.reps + "秒" : String.valueOf(set.reps);
                slot.setText(set.weight > 0 ? Format.num(set.weight) + " × " + reps : reps + (seconds ? "" : " 次"));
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
        h.b.logButton.setVisibility(editable ? View.VISIBLE : View.GONE);
        h.b.logButton.setText(complete ? "再加一组" : "记录第 " + (done + 1) + " 组");
        h.b.logButton.setIconResource(R.drawable.ic_add);
        h.b.logButton.setOnClickListener(v -> listener.onLogSet(ex));
    }

    /** 热身和有氧：按时长记录一次就算完成 */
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
        // 做完就不再显示按钮；时长记错了点一下时长可以删除重记
        h.b.logButton.setVisibility(editable && !done ? View.VISIBLE : View.GONE);
        h.b.logButton.setText("完成");
        h.b.logButton.setIconResource(R.drawable.ic_check);
        h.b.logButton.setOnClickListener(v -> listener.onLogSet(ex));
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
