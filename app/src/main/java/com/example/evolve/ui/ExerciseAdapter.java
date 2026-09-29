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
import com.example.evolve.data.Models;
import com.example.evolve.databinding.ItemExerciseBinding;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

class ExerciseAdapter extends RecyclerView.Adapter<ExerciseAdapter.Holder> {
    interface Listener {
        void onLogSet(Models.SessionExercise exercise);

        void onDeleteSet(Models.SessionExercise exercise, Models.SetLog set);

        void onDeleteExercise(Models.SessionExercise exercise);
    }

    private final Listener listener;
    private List<Models.SessionExercise> items = new ArrayList<>();
    private boolean editable;

    ExerciseAdapter(Listener listener) {
        this.listener = listener;
    }

    void submit(List<Models.SessionExercise> exercises, boolean editable) {
        this.items = exercises == null ? new ArrayList<>() : exercises;
        this.editable = editable;
        notifyDataSetChanged();
    }

    @NonNull
    @Override
    public Holder onCreateViewHolder(@NonNull ViewGroup parent, int viewType) {
        return new Holder(ItemExerciseBinding.inflate(LayoutInflater.from(parent.getContext()), parent, false));
    }

    @Override
    public void onBindViewHolder(@NonNull Holder h, int position) {
        Models.SessionExercise ex = items.get(position);
        Context ctx = h.itemView.getContext();
        int done = ex.sets.size();
        boolean complete = done >= ex.targetSets;

        h.b.index.setText(String.format(Locale.US, "%02d", position + 1));
        h.b.name.setText(ex.name);
        h.b.target.setText(ex.targetSets + " × " + ex.targetReps + " 次 · " + Format.weight(ex.targetWeight)
                + " · 休息 " + Format.rest(ex.restSec));
        h.b.notes.setVisibility(Format.isBlank(ex.notes) ? View.GONE : View.VISIBLE);
        h.b.notes.setText(ex.notes);

        if (complete) {
            h.b.progress.setText("✓ 完成");
            h.b.progress.setTextColor(ContextCompat.getColor(ctx, R.color.accent));
        } else {
            h.b.progress.setText(done + " / " + ex.targetSets);
            h.b.progress.setTextColor(ContextCompat.getColor(ctx, R.color.ink3));
        }

        // 每组一个格子：做完的显示重量×次数，没做的是虚线空格
        h.b.setsGroup.removeAllViews();
        int slots = Math.max(ex.targetSets, done);
        for (int i = 0; i < slots; i++) {
            TextView slot = slot(ctx);
            if (i < done) {
                Models.SetLog set = ex.sets.get(i);
                slot.setText(Format.num(set.weight) + " × " + set.reps);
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

        h.b.logButton.setVisibility(editable ? View.VISIBLE : View.GONE);
        h.b.logButton.setText(complete ? "再加一组" : "记录第 " + (done + 1) + " 组");
        h.b.logButton.setOnClickListener(v -> listener.onLogSet(ex));
        h.itemView.setOnLongClickListener(editable ? v -> {
            listener.onDeleteExercise(ex);
            return true;
        } : null);
        h.itemView.setLongClickable(editable);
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
        return items.size();
    }

    static class Holder extends RecyclerView.ViewHolder {
        final ItemExerciseBinding b;

        Holder(ItemExerciseBinding b) {
            super(b.getRoot());
            this.b = b;
        }
    }
}
