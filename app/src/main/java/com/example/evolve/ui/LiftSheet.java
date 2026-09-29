package com.example.evolve.ui;

import android.content.Context;
import android.text.Editable;
import android.text.TextWatcher;
import android.view.LayoutInflater;
import android.view.View;
import android.widget.Toast;

import androidx.annotation.Nullable;

import com.example.evolve.data.Format;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.SheetLiftBinding;
import com.google.android.material.bottomsheet.BottomSheetBehavior;
import com.google.android.material.bottomsheet.BottomSheetDialog;

/** 添加 / 修改某个动作的 1RM。填重量和次数，自动用 Epley 公式换算。 */
final class LiftSheet {
    interface Callback {
        void onSave(String exercise, double oneRm);

        void onDelete(String exercise);
    }

    private LiftSheet() {}

    static void show(Context context, @Nullable Models.Lift lift, Callback callback) {
        BottomSheetDialog dialog = new BottomSheetDialog(context);
        SheetLiftBinding b = SheetLiftBinding.inflate(LayoutInflater.from(context));
        dialog.setContentView(b.getRoot());
        dialog.getBehavior().setState(BottomSheetBehavior.STATE_EXPANDED);
        dialog.getBehavior().setSkipCollapsed(true);

        if (lift == null) {
            b.title.setText("添加力量数据");
            b.subtitle.setText("填你已知的最大重量，或者能做到的重量和次数。");
            b.repsInput.setText("1");
        } else {
            b.title.setText(lift.exercise);
            b.nameRow.setVisibility(View.GONE);
            b.subtitle.setText("当前 1RM " + Format.num(lift.oneRm) + " kg"
                    + (lift.bestDate != null ? "（训练记录估算 " + Format.num(lift.estimated1rm) + " kg）" : ""));
            if (lift.manual1rm != null) {
                b.weightInput.setText(Format.num(lift.manual1rm));
                b.deleteButton.setVisibility(View.VISIBLE);
            }
            b.repsInput.setText("1");
        }

        TextWatcher watcher = new TextWatcher() {
            @Override
            public void beforeTextChanged(CharSequence s, int start, int count, int after) {}

            @Override
            public void onTextChanged(CharSequence s, int start, int before, int count) {}

            @Override
            public void afterTextChanged(Editable s) {
                double oneRm = oneRm(b);
                b.resultText.setText(oneRm > 0 ? "1RM ≈ " + Format.num(Math.round(oneRm * 2) / 2.0) + " kg" : "");
            }
        };
        b.weightInput.addTextChangedListener(watcher);
        b.repsInput.addTextChangedListener(watcher);
        watcher.afterTextChanged(null);

        b.saveButton.setOnClickListener(v -> {
            String name = lift != null ? lift.exercise : text(b.nameInput.getText());
            double oneRm = oneRm(b);
            if (name.isEmpty() || oneRm <= 0) {
                Toast.makeText(context, "填好动作、重量和次数（12 次以内）", Toast.LENGTH_SHORT).show();
                return;
            }
            callback.onSave(name, Math.round(oneRm * 2) / 2.0);
            dialog.dismiss();
        });
        b.deleteButton.setOnClickListener(v -> {
            if (lift != null) callback.onDelete(lift.exercise);
            dialog.dismiss();
        });
        dialog.show();
    }

    /** 和后端一致的 Epley 公式；超过 12 次不换算 */
    private static double oneRm(SheetLiftBinding b) {
        double weight = num(b.weightInput.getText());
        int reps = (int) num(b.repsInput.getText());
        if (weight <= 0 || reps <= 0 || reps > 12) return 0;
        return reps == 1 ? weight : weight * (1 + reps / 30.0);
    }

    private static String text(CharSequence s) {
        return s == null ? "" : s.toString().trim();
    }

    private static double num(CharSequence s) {
        try {
            return Double.parseDouble(text(s));
        } catch (Exception e) {
            return 0;
        }
    }
}
