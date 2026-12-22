package com.example.evolve.ui;

import android.content.Context;
import android.view.LayoutInflater;
import android.widget.EditText;

import com.example.evolve.R;
import com.example.evolve.databinding.SheetProfileBinding;
import com.google.android.material.bottomsheet.BottomSheetBehavior;
import com.google.android.material.bottomsheet.BottomSheetDialog;

import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.Map;

/** 编辑身体和健康数据、训练背景。字段名和 AI 的 update_profile 工具一致，双方改的是同一份资料。 */
final class ProfileSheet {
    interface Callback {
        void onSave(Map<String, String> patch);
    }

    private ProfileSheet() {}

    static void show(Context context, Map<String, String> profile, Callback callback) {
        BottomSheetDialog dialog = new BottomSheetDialog(context);
        SheetProfileBinding b = SheetProfileBinding.inflate(LayoutInflater.from(context));
        dialog.setContentView(b.getRoot());
        dialog.getBehavior().setState(BottomSheetBehavior.STATE_EXPANDED);
        dialog.getBehavior().setSkipCollapsed(true);

        Map<String, EditText> fields = new LinkedHashMap<>();
        fields.put("age", b.ageInput);
        fields.put("height_cm", b.heightInput);
        fields.put("weight_kg", b.weightInput);
        fields.put("body_fat_pct", b.bodyFatInput);
        fields.put("resting_hr", b.restingHrInput);
        fields.put("goal", b.goalInput);
        fields.put("experience", b.experienceInput);
        fields.put("days_per_week", b.daysInput);
        fields.put("session_minutes", b.minutesInput);
        fields.put("injuries", b.injuriesInput);
        fields.put("notes", b.notesInput);

        boolean numeric;
        for (Map.Entry<String, EditText> e : fields.entrySet()) {
            String value = profile.get(e.getKey());
            if (value == null) continue;
            numeric = e.getKey().equals("age") || e.getKey().endsWith("_cm") || e.getKey().endsWith("_kg")
                    || e.getKey().endsWith("_pct") || e.getKey().equals("resting_hr")
                    || e.getKey().equals("days_per_week") || e.getKey().equals("session_minutes");
            e.getValue().setText(numeric ? ProfileFragment.numberPart(value) : value);
        }
        String sex = profile.get("sex");
        if ("男".equals(sex)) b.sexGroup.check(R.id.chip_male);
        if ("女".equals(sex)) b.sexGroup.check(R.id.chip_female);

        b.saveButton.setOnClickListener(v -> {
            Map<String, String> patch = new HashMap<>();
            for (Map.Entry<String, EditText> e : fields.entrySet()) {
                // 空字符串表示删除这一项
                String input = e.getValue().getText() == null ? "" : e.getValue().getText().toString().trim();
                // 只编辑其他资料不能冒充一次体重复测。同重确认在计划模式里单独提交。
                if ("weight_kg".equals(e.getKey())
                        && input.equals(ProfileFragment.numberPart(profile.getOrDefault("weight_kg", "")))) continue;
                patch.put(e.getKey(), input);
            }
            int checked = b.sexGroup.getCheckedChipId();
            patch.put("sex", checked == R.id.chip_male ? "男" : checked == R.id.chip_female ? "女" : "");
            callback.onSave(patch);
            dialog.dismiss();
        });
        dialog.show();
    }
}
