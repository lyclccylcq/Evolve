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
import com.example.evolve.databinding.SheetStrengthBinding;
import com.google.android.material.bottomsheet.BottomSheetBehavior;
import com.google.android.material.bottomsheet.BottomSheetDialog;

/** 添加 / 修改某个动作或器械的当前工作重量。 */
final class StrengthSheet {
    interface Callback {
        void onSave(String exercise, double weight, int reps);

        void onDelete(String exercise);
    }

    private StrengthSheet() {}

    static void show(Context context, @Nullable Models.Strength item, Callback callback) {
        BottomSheetDialog dialog = new BottomSheetDialog(context);
        SheetStrengthBinding b = SheetStrengthBinding.inflate(LayoutInflater.from(context));
        dialog.setContentView(b.getRoot());
        dialog.getBehavior().setState(BottomSheetBehavior.STATE_EXPANDED);
        dialog.getBehavior().setSkipCollapsed(true);

        if (item == null) {
            b.title.setText("添加力量数据");
            b.subtitle.setText("填你现在用这个动作 / 器械的重量和能做的次数。");
        } else {
            b.title.setText(item.exercise);
            b.nameLayout.setVisibility(View.GONE);
            b.subtitle.setText(("manual".equals(item.source) ? "手动录入于 " : "训练更新于 ")
                    + Format.friendlyDate(item.date));
            b.weightInput.setText(Format.num(item.weight));
            b.repsInput.setText(String.valueOf(item.reps));
            b.deleteButton.setVisibility(View.VISIBLE);
        }

        TextWatcher watcher = new TextWatcher() {
            @Override
            public void beforeTextChanged(CharSequence s, int start, int count, int after) {}

            @Override
            public void onTextChanged(CharSequence s, int start, int before, int count) {}

            @Override
            public void afterTextChanged(Editable s) {
                double weight = num(b.weightInput.getText());
                int reps = (int) num(b.repsInput.getText());
                // 和后端一致的 Epley 公式，超过 12 次不换算
                b.resultText.setText(weight > 0 && reps > 0 && reps <= 12
                        ? "估算 1RM ≈ " + Format.num(Math.round((reps == 1 ? weight : weight * (1 + reps / 30.0)) * 2) / 2.0) + " kg"
                        : "");
            }
        };
        b.weightInput.addTextChangedListener(watcher);
        b.repsInput.addTextChangedListener(watcher);
        watcher.afterTextChanged(null);

        b.saveButton.setOnClickListener(v -> {
            String name = item != null ? item.exercise : text(b.nameInput.getText());
            double weight = num(b.weightInput.getText());
            int reps = (int) num(b.repsInput.getText());
            if (name.isEmpty() || weight < 0 || reps <= 0) {
                Toast.makeText(context, "填好名称、重量和次数", Toast.LENGTH_SHORT).show();
                return;
            }
            callback.onSave(name, weight, reps);
            dialog.dismiss();
        });
        b.deleteButton.setOnClickListener(v -> {
            if (item != null) callback.onDelete(item.exercise);
            dialog.dismiss();
        });
        dialog.show();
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
