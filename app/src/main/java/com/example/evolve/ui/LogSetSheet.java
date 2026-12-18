package com.example.evolve.ui;

import android.content.Context;
import android.view.LayoutInflater;
import android.view.View;
import android.widget.EditText;

import androidx.annotation.Nullable;

import com.example.evolve.R;
import com.example.evolve.data.Format;
import com.example.evolve.data.Kinds;
import com.example.evolve.data.Models;
import com.example.evolve.data.Prefs;
import com.example.evolve.databinding.SheetLogSetBinding;
import com.google.android.material.bottomsheet.BottomSheetBehavior;
import com.google.android.material.bottomsheet.BottomSheetDialog;
import com.google.android.material.chip.Chip;

import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * 记录一组：用 − / + 调整重量和次数，训练中单手也好操作。
 * 热身和有氧只记时长；平板支撑这类动作记秒数。
 */
final class LogSetSheet {
    interface Callback {
        void onSave(double weight, int reps, @Nullable Double rpe);
    }

    /** 可选的重量步长：器械档位不同，最小 0.25kg */
    private static final double[] STEPS = {0.25, 0.5, 1, 2.5};

    private LogSetSheet() {}

    static void show(Context context, Models.SessionExercise ex, Callback callback) {
        BottomSheetDialog dialog = new BottomSheetDialog(context);
        SheetLogSetBinding b = SheetLogSetBinding.inflate(LayoutInflater.from(context));
        dialog.setContentView(b.getRoot());
        dialog.getBehavior().setState(BottomSheetBehavior.STATE_EXPANDED);
        dialog.getBehavior().setSkipCollapsed(true);

        boolean timed = Kinds.isTimed(ex);
        b.title.setText(ex.name);
        if (timed) {
            b.subtitle.setText("计划 " + ex.targetReps + (Format.isBlank(ex.notes) ? "" : " · " + ex.notes));
            b.weightBlock.setVisibility(View.GONE);
            b.rpeBlock.setVisibility(View.GONE);
            b.repsLabel.setText("时长");
            b.repsUnit.setText("分钟");
            b.repsInput.setText(String.valueOf(firstNumber(ex.targetReps, 10)));
            b.saveButton.setText("记录完成");
        } else {
            // 默认用上一组的数据，第一组用目标值
            double weight = ex.targetWeight;
            int reps = firstNumber(ex.targetReps, 8);
            if (!ex.sets.isEmpty()) {
                Models.SetLog last = ex.sets.get(ex.sets.size() - 1);
                weight = last.weight;
                reps = last.reps;
            }
            // 核心动作不负重时不显示重量（不是「自重 0kg」），做负重卷腹这类才显示
            boolean bodyweightCore = "core".equals(ex.kind) && weight <= 0;
            b.subtitle.setText("第 " + (ex.sets.size() + 1) + " 组 · 目标 " + ex.targetReps
                    + (bodyweightCore ? "" : " × " + Format.weight(ex.targetWeight))
                    + (ex.isAdoptedTarget() ? "（按上两次的记录加重）" : ""));
            if (bodyweightCore) b.weightBlock.setVisibility(View.GONE);
            if (Kinds.isSeconds(ex)) {
                b.repsLabel.setText("时长");
                b.repsUnit.setText("秒");
            }
            b.weightInput.setText(Format.num(weight));
            b.repsInput.setText(String.valueOf(reps));
            setupSteps(context, b, ex, weight);
            for (int rpe = 6; rpe <= 10; rpe++) {
                Chip chip = (Chip) LayoutInflater.from(context).inflate(R.layout.chip_choice, b.rpeGroup, false);
                chip.setId(rpe);
                chip.setText(String.valueOf(rpe));
                b.rpeGroup.addView(chip);
            }
        }

        int repsStep = (timed && !"stretch".equals(ex.kind)) || Kinds.isSeconds(ex) ? 5 : 1;
        b.repsMinus.setOnClickListener(v -> step(b.repsInput, -repsStep, false));
        b.repsPlus.setOnClickListener(v -> step(b.repsInput, repsStep, false));

        b.saveButton.setOnClickListener(v -> {
            int checked = b.rpeGroup.getCheckedChipId();
            double weight = timed ? 0 : read(b.weightInput);
            callback.onSave(weight, (int) read(b.repsInput), checked == -1 ? null : (double) checked);
            dialog.dismiss();
        });
        dialog.show();
    }

    /** 步长选择：记住每个动作上次用的步长；没用过时大重量默认 2.5，小重量默认 1 */
    private static void setupSteps(Context context, SheetLogSetBinding b, Models.SessionExercise ex, double weight) {
        float saved = Prefs.weightStep(context, ex.name);
        double initial = saved > 0 ? saved : weight >= 20 ? 2.5 : 1;
        double[] current = {initial};
        for (double stepValue : STEPS) {
            Chip chip = (Chip) LayoutInflater.from(context).inflate(R.layout.chip_step, b.stepGroup, false);
            chip.setId(View.generateViewId());
            chip.setText(Format.num(stepValue));
            chip.setChecked(stepValue == initial);
            chip.setOnClickListener(v -> {
                current[0] = stepValue;
                Prefs.setWeightStep(context, ex.name, (float) stepValue);
            });
            b.stepGroup.addView(chip);
        }
        b.weightMinus.setOnClickListener(v -> step(b.weightInput, -current[0], true));
        b.weightPlus.setOnClickListener(v -> step(b.weightInput, current[0], true));
    }

    private static void step(EditText input, double delta, boolean decimal) {
        double value = Math.max(0, read(input) + delta);
        input.setText(decimal ? Format.num(value) : String.valueOf((int) value));
    }

    private static double read(EditText input) {
        try {
            return Double.parseDouble(input.getText().toString().trim());
        } catch (Exception e) {
            return 0;
        }
    }

    private static int firstNumber(String text, int fallback) {
        Matcher m = Pattern.compile("\\d+").matcher(text == null ? "" : text);
        return m.find() ? Integer.parseInt(m.group()) : fallback;
    }
}
