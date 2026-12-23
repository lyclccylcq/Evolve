package com.example.evolve.ui;

import android.app.Activity;
import android.graphics.Typeface;
import android.os.Bundle;
import android.text.SpannableStringBuilder;
import android.text.Spanned;
import android.text.style.ForegroundColorSpan;
import android.text.style.RelativeSizeSpan;
import android.text.style.StyleSpan;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;

import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import androidx.annotation.ColorRes;
import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.core.content.ContextCompat;
import androidx.fragment.app.Fragment;
import androidx.recyclerview.widget.LinearLayoutManager;

import com.example.evolve.R;
import com.example.evolve.data.Api;
import com.example.evolve.data.ApiCallback;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.LatestRequest;
import com.example.evolve.data.Format;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.FragmentDietBinding;
import com.example.evolve.databinding.ItemPlanMealBinding;
import com.example.evolve.databinding.ViewMacroBinding;
import com.google.android.material.dialog.MaterialAlertDialogBuilder;
import com.google.android.material.divider.MaterialDividerItemDecoration;

import java.util.Calendar;

public class DietFragment extends Fragment {
    private FragmentDietBinding b;
    private final LatestRequest dayRead = new LatestRequest();
    private MealAdapter adapter;
    private final Calendar day = Calendar.getInstance();
    private final ActivityResultLauncher<android.content.Intent> mealPhoto = registerForActivityResult(
            new ActivityResultContracts.StartActivityForResult(), result -> {
                if (result.getResultCode() != Activity.RESULT_OK || result.getData() == null) return;
                String savedDate = result.getData().getStringExtra(MealPhotoActivity.EXTRA_DATE);
                if (!MealEstimate.validDate(savedDate)) return;
                String[] parts = savedDate.split("-");
                day.set(Integer.parseInt(parts[0]), Integer.parseInt(parts[1]) - 1, Integer.parseInt(parts[2]));
                if (b != null && !isHidden()) refresh();
            });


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
        b.mealList.addItemDecoration(divider());

        b.protein.name.setText("蛋白质");
        b.carbs.name.setText("碳水");
        b.fat.name.setText("脂肪");
        tint(b.protein, R.color.accent);
        tint(b.carbs, R.color.carbs);
        tint(b.fat, R.color.fat);

        b.swipe.setOnRefreshListener(this::refresh);
        b.prevDay.setOnClickListener(v -> shiftDay(-1));
        b.nextDay.setOnClickListener(v -> shiftDay(1));
        b.photoMealButton.setOnClickListener(v -> mealPhoto.launch(MealPhotoActivity.intent(requireContext(), Format.isoDate(day))));
        b.addMealButton.setOnClickListener(v -> AddMealSheet.show(requireContext(), Format.isoDate(day), this::addMeal));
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
        dayRead.cancel();
        b = null;
        super.onDestroyView();
    }

    private Api api() {
        return ApiClient.get(requireContext());
    }

    private MaterialDividerItemDecoration divider() {
        MaterialDividerItemDecoration d = new MaterialDividerItemDecoration(requireContext(), LinearLayoutManager.VERTICAL);
        d.setDividerColor(ContextCompat.getColor(requireContext(), R.color.line));
        d.setDividerInsetStart((int) (18 * getResources().getDisplayMetrics().density));
        d.setDividerInsetEnd((int) (18 * getResources().getDisplayMetrics().density));
        d.setLastItemDecorated(false);
        return d;
    }

    private void tint(ViewMacroBinding macro, @ColorRes int color) {
        macro.bar.setIndicatorColor(ContextCompat.getColor(requireContext(), color));
    }

    private boolean isToday() {
        return Format.isoDate(day).equals(Format.isoDate(Calendar.getInstance()));
    }

    private void shiftDay(int delta) {
        day.add(Calendar.DAY_OF_MONTH, delta);
        refresh();
    }

    private void refresh() {
        if (!ApiClient.isConfigured(requireContext())) return;
        b.dateCaption.setText(isToday() ? "饮食 · " + Format.monthDay(day) : "饮食 · " + Format.weekday(day));
        b.dateTitle.setText(isToday() ? "今天" : Format.monthDay(day));
        b.nextDay.setEnabled(!isToday());
        b.nextDay.setAlpha(isToday() ? 0.3f : 1f);
        b.swipe.setRefreshing(true);
        String requestedDate = Format.isoDate(day);
        dayRead.enqueue(api().diet(requestedDate), new ApiCallback<Models.Diet>(this) {
            @Override
            public void onFinally() {
                if (requestedDate.equals(Format.isoDate(day))) b.swipe.setRefreshing(false);
            }

            @Override
            public void onSuccess(Models.Diet diet) {
                if (requestedDate.equals(Format.isoDate(day))) render(diet);
            }
        });
    }

    private void render(Models.Diet diet) {
        Models.Totals t = diet.totals;
        Models.DietPlan plan = diet.plan;

        b.caloriesValue.setText(Format.num(Math.round(t.calories)) + " kcal");
        boolean hasGoal = plan != null && plan.calories > 0;
        b.caloriesGoal.setText(hasGoal ? "摄入目标  " + Format.num(plan.calories) + " kcal" : "已摄入");
        b.caloriesProgress.setVisibility(hasGoal ? View.VISIBLE : View.GONE);
        if (hasGoal) b.caloriesProgress.setProgressCompat(percent(t.calories, plan.calories), true);
        macro(b.protein, t.proteinG, plan == null ? 0 : plan.proteinG);
        macro(b.carbs, t.carbsG, plan == null ? 0 : plan.carbsG);
        macro(b.fat, t.fatG, plan == null ? 0 : plan.fatG);

        renderPlan(plan);
        adapter.submit(diet.meals);
        b.mealsEmpty.setVisibility(diet.meals.isEmpty() ? View.VISIBLE : View.GONE);
    }

    private void macro(ViewMacroBinding m, double value, double goal) {
        m.value.setText(goal > 0 ? Format.num(Math.round(value)) + " / " + Format.num(goal) + " g"
                : Format.num(Math.round(value)) + " g");
        m.bar.setProgressCompat(goal > 0 ? percent(value, goal) : 0, true);
    }

    private static int percent(double value, double goal) {
        return (int) Math.min(100, Math.round(value * 100 / goal));
    }

    private void renderPlan(@Nullable Models.DietPlan plan) {
        b.planContainer.removeAllViews();
        LayoutInflater inflater = getLayoutInflater();
        if (plan == null) {
            ItemPlanMealBinding row = ItemPlanMealBinding.inflate(inflater, b.planContainer, true);
            row.name.setVisibility(View.GONE);
            row.foods.setText("还没有计划，可以请教练安排。");
            return;
        }
        for (int i = 0; i < plan.meals.size(); i++) {
            Models.PlannedMeal m = plan.meals.get(i);
            if (i > 0) addDivider();
            ItemPlanMealBinding row = ItemPlanMealBinding.inflate(inflater, b.planContainer, true);
            row.name.setText(nameWithTime(m.name, m.time));
            row.foods.setText(m.foods);
            row.calories.setText(m.calories == null ? "" : Format.num(m.calories) + " kcal");
        }
        if (!Format.isBlank(plan.notes)) {
            addDivider();
            ItemPlanMealBinding row = ItemPlanMealBinding.inflate(inflater, b.planContainer, true);
            row.name.setText(nameWithTime("提示", null));
            row.foods.setText(plan.notes);
        }
    }

    /** 餐名加粗，时间用浅色小字跟在后面 */
    private CharSequence nameWithTime(String name, @Nullable String time) {
        SpannableStringBuilder sb = new SpannableStringBuilder(name);
        sb.setSpan(new StyleSpan(Typeface.BOLD), 0, sb.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        if (!Format.isBlank(time)) {
            int start = sb.length();
            sb.append("   ").append(time);
            sb.setSpan(new ForegroundColorSpan(ContextCompat.getColor(requireContext(), R.color.ink3)),
                    start, sb.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
            sb.setSpan(new RelativeSizeSpan(0.85f), start, sb.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        }
        return sb;
    }

    private void addDivider() {
        View line = new View(requireContext());
        int inset = (int) (18 * getResources().getDisplayMetrics().density);
        ViewGroup.MarginLayoutParams lp = new ViewGroup.MarginLayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 1);
        lp.setMarginStart(inset);
        lp.setMarginEnd(inset);
        line.setLayoutParams(lp);
        line.setBackgroundColor(ContextCompat.getColor(requireContext(), R.color.line));
        b.planContainer.addView(line);
    }

    private void addMeal(Models.MealRequest req) {
        api().addMeal(req).enqueue(new ApiCallback<Models.Meal>(this) {
            @Override public void onError(String message) {
                new com.google.android.material.dialog.MaterialAlertDialogBuilder(requireContext())
                        .setTitle("这顿还没确认保存")
                        .setMessage(message + "\n重试会核对同一条记录。")
                        .setNegativeButton("刷新核对", (d, w) -> refresh())
                        .setPositiveButton("重试", (d, w) -> addMeal(req)).show();
            }

            @Override
            public void onSuccess(Models.Meal body) {
                refresh();
            }
        });
    }

    private void confirmDelete(Models.Meal meal) {
        new MaterialAlertDialogBuilder(requireContext())
                .setTitle("删除这条记录？")
                .setMessage(meal.meal + "：" + meal.description)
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
}
