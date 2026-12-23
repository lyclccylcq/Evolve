package com.example.evolve.ui;

import android.content.Context;
import android.view.LayoutInflater;
import android.widget.Toast;

import com.example.evolve.R;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.SheetAddMealBinding;
import com.google.android.material.bottomsheet.BottomSheetBehavior;
import com.google.android.material.bottomsheet.BottomSheetDialog;
import com.google.android.material.chip.Chip;

import java.util.Calendar;

final class AddMealSheet {
    interface Callback {
        void onSave(Models.MealRequest meal);
    }

    private AddMealSheet() {}

    static void show(Context context, String date, Callback callback) {
        BottomSheetDialog dialog = new BottomSheetDialog(context);
        SheetAddMealBinding b = SheetAddMealBinding.inflate(LayoutInflater.from(context));
        dialog.setContentView(b.getRoot());
        dialog.getBehavior().setState(BottomSheetBehavior.STATE_EXPANDED);
        dialog.getBehavior().setSkipCollapsed(true);

        int hour = Calendar.getInstance().get(Calendar.HOUR_OF_DAY);
        b.mealTypeGroup.check(hour < 10 ? R.id.chip_breakfast
                : hour < 15 ? R.id.chip_lunch
                : hour < 21 ? R.id.chip_dinner
                : R.id.chip_snack);

        b.saveButton.setOnClickListener(v -> {
            String desc = text(b.descriptionInput.getText());
            if (desc.isEmpty()) {
                Toast.makeText(context, "写一下吃了什么", Toast.LENGTH_SHORT).show();
                return;
            }
            Chip chip = b.getRoot().findViewById(b.mealTypeGroup.getCheckedChipId());
            Models.MealRequest req = new Models.MealRequest();
            req.requestId = java.util.UUID.randomUUID().toString();
            req.date = date;
            req.meal = chip != null ? chip.getText().toString() : "加餐";
            req.description = desc;
            req.calories = num(b.caloriesInput.getText());
            req.proteinG = num(b.proteinInput.getText());
            req.carbsG = num(b.carbsInput.getText());
            req.fatG = num(b.fatInput.getText());
            callback.onSave(req);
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
