package com.example.evolve.ui;

import android.content.Context;
import android.view.LayoutInflater;
import android.widget.EditText;

import androidx.annotation.Nullable;

import com.example.evolve.R;
import com.example.evolve.data.Format;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.SheetLogSetBinding;
import com.google.android.material.bottomsheet.BottomSheetBehavior;
import com.google.android.material.bottomsheet.BottomSheetDialog;
import com.google.android.material.chip.Chip;

import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** 记录一组：用 − / + 调整重量和次数，训练中单手也好操作。 */
final class LogSetSheet {
    interface Callback {
        void onSave(double weight, int reps, @Nullable Double rpe);
    }

    private LogSetSheet() {}

    static void show(Context context, Models.SessionExercise ex, Callback callback) {
        BottomSheetDialog dialog = new BottomSheetDialog(context);
        SheetLogSetBinding b = SheetLogSetBinding.inflate(LayoutInflater.from(context));
        dialog.setContentView(b.getRoot());
        dialog.getBehavior().setState(BottomSheetBehavior.STATE_EXPANDED);
        dialog.getBehavior().setSkipCollapsed(true);

        b.title.setText(ex.name);
        b.subtitle.setText("第 " + (ex.sets.size() + 1) + " 组 · 目标 " + ex.targetReps + " 次 × "
                + Format.weight(ex.targetWeight));

        // 默认用上一组的数据，第一组用目标值
        double weight = ex.targetWeight;
        int reps = firstNumber(ex.targetReps);
        if (!ex.sets.isEmpty()) {
            Models.SetLog last = ex.sets.get(ex.sets.size() - 1);
            weight = last.weight;
            reps = last.reps;
        }
        b.weightInput.setText(Format.num(weight));
        b.repsInput.setText(String.valueOf(reps));

        b.weightMinus.setOnClickListener(v -> step(b.weightInput, -weightStep(read(b.weightInput))));
        b.weightPlus.setOnClickListener(v -> step(b.weightInput, weightStep(read(b.weightInput))));
        b.repsMinus.setOnClickListener(v -> step(b.repsInput, -1));
        b.repsPlus.setOnClickListener(v -> step(b.repsInput, 1));

        for (int rpe = 6; rpe <= 10; rpe++) {
            Chip chip = (Chip) LayoutInflater.from(context).inflate(R.layout.chip_choice, b.rpeGroup, false);
            chip.setId(rpe);
            chip.setText(String.valueOf(rpe));
            b.rpeGroup.addView(chip);
        }

        b.saveButton.setOnClickListener(v -> {
            int checked = b.rpeGroup.getCheckedChipId();
            callback.onSave(read(b.weightInput), (int) read(b.repsInput), checked == -1 ? null : (double) checked);
            dialog.dismiss();
        });
        dialog.show();
    }

    /** 大重量（杠铃）每次 2.5kg，小重量（哑铃、器械）每次 1kg */
    private static double weightStep(double current) {
        return current >= 20 ? 2.5 : 1;
    }

    private static void step(EditText input, double delta) {
        double value = Math.max(0, read(input) + delta);
        input.setText(Format.num(value));
    }

    private static double read(EditText input) {
        try {
            return Double.parseDouble(input.getText().toString().trim());
        } catch (Exception e) {
            return 0;
        }
    }

    private static int firstNumber(String text) {
        Matcher m = Pattern.compile("\\d+").matcher(text == null ? "" : text);
        return m.find() ? Integer.parseInt(m.group()) : 8;
    }
}
