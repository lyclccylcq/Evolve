package com.example.evolve.ui;

import android.content.Context;
import android.view.LayoutInflater;
import android.view.View;

import com.example.evolve.data.Format;
import com.example.evolve.data.Models;
import com.example.evolve.data.Stats;
import com.example.evolve.databinding.ItemSessionExerciseBinding;
import com.example.evolve.databinding.SheetSessionBinding;
import com.google.android.material.bottomsheet.BottomSheetDialog;

/** 一次训练的详情。 */
final class SessionSheet {
    interface Listener {
        void onReview(Models.Session session);

        void onDelete(Models.Session session);
    }

    private SessionSheet() {}

    static void show(Context context, Models.Session s, Listener listener) {
        BottomSheetDialog dialog = new BottomSheetDialog(context);
        LayoutInflater inflater = LayoutInflater.from(context);
        SheetSessionBinding b = SheetSessionBinding.inflate(inflater);
        dialog.setContentView(b.getRoot());

        StringBuilder caption = new StringBuilder(Format.friendlyDate(s.date));
        if (s.minutes > 0) caption.append(" · ").append(s.minutes).append(" 分钟");
        caption.append(" · 容量 ").append(Format.volume(Stats.volume(s)));
        if (s.calories != null) caption.append(" · 约 ").append(Math.round(s.calories)).append(" kcal");
        b.caption.setText(caption);
        b.title.setText(s.title);
        b.notes.setText(s.notes);
        b.notes.setVisibility(Format.isBlank(s.notes) ? View.GONE : View.VISIBLE);

        for (Models.SessionExercise ex : s.exercises) {
            ItemSessionExerciseBinding row = ItemSessionExerciseBinding.inflate(inflater, b.exerciseContainer, true);
            row.name.setText(ex.name);
            row.getRoot().setOnClickListener(v -> GuideSheet.show(context, ex.name));
            row.target.setText("目标 " + ex.targetSets + " × " + ex.targetReps + " · " + Format.weight(ex.targetWeight));
            if (ex.sets.isEmpty()) {
                row.sets.setText("未做");
            } else {
                StringBuilder sb = new StringBuilder();
                for (Models.SetLog set : ex.sets) {
                    if (sb.length() > 0) sb.append("   ");
                    sb.append(Format.num(set.weight)).append(" × ").append(set.reps);
                }
                row.sets.setText(sb);
            }
        }

        b.reviewButton.setOnClickListener(v -> {
            dialog.dismiss();
            listener.onReview(s);
        });
        b.deleteButton.setOnClickListener(v -> {
            dialog.dismiss();
            listener.onDelete(s);
        });
        dialog.show();
    }
}
