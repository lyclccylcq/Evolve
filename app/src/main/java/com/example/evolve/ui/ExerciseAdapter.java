package com.example.evolve.ui;

import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;

import androidx.annotation.NonNull;
import androidx.recyclerview.widget.RecyclerView;

import com.example.evolve.data.Format;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.ItemExerciseBinding;
import com.google.android.material.chip.Chip;

import java.util.ArrayList;
import java.util.List;

class ExerciseAdapter extends RecyclerView.Adapter<ExerciseAdapter.Holder> {
    interface Listener {
        void onLogSet(Models.SessionExercise exercise);

        void onDeleteSet(Models.SessionExercise exercise, Models.SetLog set);
    }

    private final Listener listener;
    private List<Models.SessionExercise> items = new ArrayList<>();

    ExerciseAdapter(Listener listener) {
        this.listener = listener;
    }

    void submit(List<Models.SessionExercise> exercises) {
        items = exercises == null ? new ArrayList<>() : exercises;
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
        h.b.name.setText((position + 1) + ". " + ex.name);
        h.b.target.setText(ex.targetSets + " 组 × " + ex.targetReps + " 次 · "
                + Format.weight(ex.targetWeight) + " · 休息 " + ex.restSec + "s");
        h.b.progress.setText(ex.sets.size() + " / " + ex.targetSets);
        h.b.notes.setVisibility(Format.isBlank(ex.notes) ? View.GONE : View.VISIBLE);
        h.b.notes.setText(ex.notes);

        h.b.setsGroup.removeAllViews();
        for (Models.SetLog set : ex.sets) {
            Chip chip = new Chip(h.b.setsGroup.getContext());
            String label = Format.num(set.weight) + "kg × " + set.reps;
            if (set.rpe != null) label += " @" + Format.num(set.rpe);
            chip.setText(label);
            chip.setCloseIconVisible(true);
            chip.setOnCloseIconClickListener(v -> listener.onDeleteSet(ex, set));
            h.b.setsGroup.addView(chip);
        }
        h.b.setsGroup.setVisibility(ex.sets.isEmpty() ? View.GONE : View.VISIBLE);
        h.b.logButton.setOnClickListener(v -> listener.onLogSet(ex));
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
