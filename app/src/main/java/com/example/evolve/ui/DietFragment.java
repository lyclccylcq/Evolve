package com.example.evolve.ui;

import android.os.Bundle;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.fragment.app.Fragment;
import androidx.recyclerview.widget.LinearLayoutManager;

import com.example.evolve.R;
import com.example.evolve.data.Api;
import com.example.evolve.data.ApiCallback;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Format;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.DialogAddMealBinding;
import com.example.evolve.databinding.FragmentDietBinding;
import com.google.android.material.chip.Chip;
import com.google.android.material.dialog.MaterialAlertDialogBuilder;

import java.util.Calendar;

public class DietFragment extends Fragment {
    private FragmentDietBinding b;
    private MealAdapter adapter;
    private final Calendar day = Calendar.getInstance();

    @Override
    public View onCreateView(@NonNull LayoutInflater inflater, ViewGroup container, Bundle savedInstanceState) {
        b = FragmentDietBinding.inflate(inflater, container, false);
        return b.getRoot();
    }

    @Override
    public void onViewCreated(@NonNull View view, @Nullable Bundle savedInstanceState) {
        adapter = new MealAdapter(this::confirmDelete);
        b.mealList.setLayoutManager(new LinearLayoutManager(requireContext()));
        b.mealList.setAdapter(adapter);
        b.swipe.setOnRefreshListener(this::refresh);
        b.prevDay.setOnClickListener(v -> shiftDay(-1));
        b.nextDay.setOnClickListener(v -> shiftDay(1));
        b.addMealButton.setOnClickListener(v -> showAddMealDialog());
    }

    @Override
    public void onResume() {
        super.onResume();
        if (!isHidden()) refresh();
    }

    @Override
    public void onHiddenChanged(boolean hidden) {
        if (!hidden && b != null) refresh();
    }

    @Override
    public void onDestroyView() {
        b = null;
        super.onDestroyView();
    }

    private Api api() {
        return ApiClient.get(requireContext());
    }

    private boolean isToday() {
        return Format.isoDate(day).equals(Format.isoDate(Calendar.getInstance()));
    }

    private void shiftDay(int delta) {
        day.add(Calendar.DAY_OF_MONTH, delta);
        refresh();
    }

    private void refresh() {
        String date = Format.isoDate(day);
        b.dateText.setText((isToday() ? "今天 · " : "") + Format.friendlyDate(date));
        b.nextDay.setEnabled(!isToday());
        b.swipe.setRefreshing(true);
        api().diet(date).enqueue(new ApiCallback<Models.Diet>(this) {
            @Override
            public void onFinally() {
                b.swipe.setRefreshing(false);
            }

            @Override
            public void onSuccess(Models.Diet diet) {
                render(diet);
            }
        });
    }

    private void render(Models.Diet diet) {
        Models.Totals t = diet.totals;
        Models.DietPlan plan = diet.plan;
        if (plan != null && plan.calories > 0) {
            b.caloriesText.setText(Format.num(t.calories) + " / " + Format.num(plan.calories) + " kcal");
            b.caloriesProgress.setProgress((int) Math.min(100, t.calories * 100 / plan.calories));
            b.macrosText.setText("蛋白质 " + Format.num(t.proteinG) + " / " + Format.num(plan.proteinG) + "g\n"
                    + "碳水 " + Format.num(t.carbsG) + " / " + Format.num(plan.carbsG) + "g\n"
                    + "脂肪 " + Format.num(t.fatG) + " / " + Format.num(plan.fatG) + "g");
        } else {
            b.caloriesText.setText(Format.num(t.calories) + " kcal");
            b.caloriesProgress.setProgress(0);
            b.macrosText.setText("蛋白质 " + Format.num(t.proteinG) + "g · 碳水 " + Format.num(t.carbsG)
                    + "g · 脂肪 " + Format.num(t.fatG) + "g");
        }

        if (plan == null) {
            b.planText.setText("还没有饮食计划。去「教练」页让 AI 根据你的目标制定。");
        } else {
            StringBuilder sb = new StringBuilder();
            sb.append("每日 ").append(Format.num(plan.calories)).append(" kcal · 蛋白质 ")
                    .append(Format.num(plan.proteinG)).append("g · 碳水 ").append(Format.num(plan.carbsG))
                    .append("g · 脂肪 ").append(Format.num(plan.fatG)).append("g\n");
            for (Models.PlannedMeal m : plan.meals) {
                sb.append("\n").append(m.name);
                if (!Format.isBlank(m.time)) sb.append("（").append(m.time).append("）");
                if (m.calories != null) sb.append(" · ").append(Format.num(m.calories)).append(" kcal");
                sb.append("\n").append(m.foods).append("\n");
            }
            if (!Format.isBlank(plan.notes)) sb.append("\n").append(plan.notes);
            b.planText.setText(sb.toString().trim());
        }
        adapter.submit(diet.meals);
    }

    private void showAddMealDialog() {
        DialogAddMealBinding d = DialogAddMealBinding.inflate(getLayoutInflater());
        int hour = Calendar.getInstance().get(Calendar.HOUR_OF_DAY);
        d.mealTypeGroup.check(hour < 10 ? R.id.chip_breakfast
                : hour < 15 ? R.id.chip_lunch
                : hour < 21 ? R.id.chip_dinner
                : R.id.chip_snack);

        new MaterialAlertDialogBuilder(requireContext())
                .setTitle("记录一餐")
                .setView(d.getRoot())
                .setNegativeButton("取消", null)
                .setPositiveButton("保存", (dialog, which) -> {
                    String desc = d.descriptionInput.getText() == null ? "" : d.descriptionInput.getText().toString().trim();
                    if (desc.isEmpty()) {
                        Toast.makeText(requireContext(), "请填写吃了什么", Toast.LENGTH_SHORT).show();
                        return;
                    }
                    Chip chip = d.getRoot().findViewById(d.mealTypeGroup.getCheckedChipId());
                    Models.MealRequest req = new Models.MealRequest();
                    req.date = Format.isoDate(day);
                    req.meal = chip != null ? chip.getText().toString() : "加餐";
                    req.description = desc;
                    req.calories = num(d.caloriesInput.getText());
                    req.proteinG = num(d.proteinInput.getText());
                    req.carbsG = num(d.carbsInput.getText());
                    req.fatG = num(d.fatInput.getText());
                    api().addMeal(req).enqueue(new ApiCallback<Models.Meal>(this) {
                        @Override
                        public void onSuccess(Models.Meal body) {
                            refresh();
                        }
                    });
                })
                .show();
    }

    private void confirmDelete(Models.Meal meal) {
        new MaterialAlertDialogBuilder(requireContext())
                .setMessage("删除这条记录？\n" + meal.meal + "：" + meal.description)
                .setNegativeButton("取消", null)
                .setPositiveButton("删除", (dialog, which) ->
                        api().deleteMeal(meal.id).enqueue(new ApiCallback<Models.Ok>(this) {
                            @Override
                            public void onSuccess(Models.Ok body) {
                                refresh();
                            }
                        }))
                .show();
    }

    private static double num(CharSequence text) {
        try {
            return Double.parseDouble(text.toString().trim());
        } catch (Exception e) {
            return 0;
        }
    }
}
