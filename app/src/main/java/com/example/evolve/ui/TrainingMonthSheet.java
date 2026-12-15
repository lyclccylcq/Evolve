package com.example.evolve.ui;

import android.os.Bundle;
import android.view.Gravity;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.LinearLayout;
import android.widget.Space;
import android.widget.TextView;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import androidx.fragment.app.FragmentManager;

import com.example.evolve.R;
import com.example.evolve.data.ApiCallback;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Format;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.SheetTrainingMonthBinding;
import com.google.android.material.bottomsheet.BottomSheetBehavior;
import com.google.android.material.bottomsheet.BottomSheetDialog;
import com.google.android.material.bottomsheet.BottomSheetDialogFragment;

import java.util.Calendar;
import java.util.List;

import retrofit2.Call;

/** 选日打开对应的单日详情，返回后保留月份和选中位置。 */
public final class TrainingMonthSheet extends BottomSheetDialogFragment {
    private static final String TAG = "training_month";
    private SheetTrainingMonthBinding b;
    private String today;
    private String selected;
    private TrainingDayView selectedCell;
    private Call<Models.ProgramResponse> request;
    private final ActivityResultLauncher<android.content.Intent> detail = registerForActivityResult(
            new ActivityResultContracts.StartActivityForResult(), result -> {
                if (b != null && result.getResultCode() == android.app.Activity.RESULT_OK) load(selected);
            });

    static void open(FragmentManager manager, String today) {
        if (manager.isStateSaved() || manager.findFragmentByTag(TAG) != null) return;
        Bundle args = new Bundle();
        args.putString("today", today);
        TrainingMonthSheet sheet = new TrainingMonthSheet();
        sheet.setArguments(args);
        sheet.showNow(manager, TAG);
    }

    @Override
    public View onCreateView(@NonNull LayoutInflater inflater, ViewGroup parent, Bundle state) {
        b = SheetTrainingMonthBinding.inflate(inflater, parent, false);
        return b.getRoot();
    }

    @Override
    public void onViewCreated(@NonNull View view, @Nullable Bundle state) {
        today = requireArguments().getString("today");
        selected = state == null ? today : state.getString("selected", today);
        b.previous.setOnClickListener(v -> load(TrainingCalendar.shiftMonth(selected, -1)));
        b.next.setOnClickListener(v -> load(TrainingCalendar.shiftMonth(selected, 1)));
        b.today.setOnClickListener(v -> load(today));
        b.retry.setOnClickListener(v -> load(selected));
        load(selected);
    }

    @Override
    public void onStart() {
        super.onStart();
        BottomSheetDialog dialog = (BottomSheetDialog) requireDialog();
        dialog.getBehavior().setSkipCollapsed(true);
        dialog.getBehavior().setState(BottomSheetBehavior.STATE_EXPANDED);
    }

    @Override
    public void onSaveInstanceState(@NonNull Bundle state) {
        state.putString("selected", selected);
        super.onSaveInstanceState(state);
    }

    @Override
    public void onDestroyView() {
        if (request != null) request.cancel();
        request = null;
        selectedCell = null;
        b = null;
        super.onDestroyView();
    }

    private void load(String date) {
        if (request != null) request.cancel();
        selected = date;
        selectedCell = null;
        Calendar month = Format.parseDate(date);
        b.monthTitle.setText(getString(R.string.training_month_title,
                month.get(Calendar.YEAR), month.get(Calendar.MONTH) + 1));
        // 翻月时保留网格占位，等待响应期间顶部按钮不会随弹层高度跳动。
        b.content.setVisibility(View.INVISIBLE);
        b.messageBlock.setVisibility(View.GONE);
        b.loading.setVisibility(View.VISIBLE);

        // ApiCallback 丢弃已取消、账号已变更及视图销毁后的响应。
        request = ApiClient.get(requireContext()).programMonth(date.substring(0, 7));
        request.enqueue(new ApiCallback<Models.ProgramResponse>(this) {
            @Override public void onFinally() {
                request = null;
                b.loading.setVisibility(View.GONE);
            }

            @Override public void onSuccess(Models.ProgramResponse result) {
                if (result != null && result.program == null && !TrainingCalendar.hasWeek(result.week)) {
                    message(R.string.training_month_empty, false);
                } else if (result == null || !TrainingCalendar.hasWeek(result.week)) {
                    message(R.string.training_month_failed, true);
                } else {
                    b.key.setText(result.monthActivity == null ? R.string.training_month_preview : R.string.training_month_key);
                    render(TrainingCalendar.month(selected, result));
                }
            }

            @Override public void onError(String error) {
                message(R.string.training_month_failed, true);
            }
        });
    }

    private void message(int text, boolean retry) {
        b.message.setText(text);
        b.retry.setVisibility(retry ? View.VISIBLE : View.GONE);
        b.messageBlock.setVisibility(View.VISIBLE);
    }

    private LinearLayout addRow() {
        LinearLayout row = new LinearLayout(requireContext());
        row.setBaselineAligned(false);
        b.grid.addView(row, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        return row;
    }

    private void render(List<TrainingCalendar.Day> days) {
        b.grid.removeAllViews();
        LinearLayout header = addRow();
        for (String weekday : TrainingCalendar.WEEK) {
            TextView name = new TextView(requireContext());
            name.setTextAppearance(R.style.TextAppearance_Evolve_Caption);
            name.setText(weekday);
            name.setGravity(Gravity.CENTER);
            name.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
            header.addView(name, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        }
        int start = days.get(0).weekday;
        for (int week = 0; week < start + days.size(); week += 7) {
            LinearLayout row = addRow();
            for (int column = 0; column < 7; column++) {
                int index = week + column - start;
                if (index < 0 || index >= days.size()) {
                    row.addView(new Space(requireContext()), new LinearLayout.LayoutParams(0, 0, 1));
                    continue;
                }
                TrainingCalendar.Day day = days.get(index);
                TrainingDayView cell = new TrainingDayView(row, day, today.equals(day.date), false);
                cell.root().setFocusable(true);
                cell.root().setOnClickListener(v -> {
                    select(cell, day);
                    detail.launch(DayPlanActivity.forDate(requireContext(), day.date));
                });
                if (selected.equals(day.date)) select(cell, day);
            }
        }
        b.content.setVisibility(View.VISIBLE);
    }

    private void select(TrainingDayView cell, TrainingCalendar.Day day) {
        if (selectedCell != null) selectedCell.select(false);
        selectedCell = cell;
        selectedCell.select(true);
        selected = day.date;
        b.selectedDate.setText(day.friendlyDate + " · " + day.status);
        b.selectedName.setText(day.name);
    }
}
