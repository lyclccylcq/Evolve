package com.example.evolve.ui;

import android.content.Context;
import android.content.res.ColorStateList;
import android.view.LayoutInflater;
import android.view.View;
import android.widget.LinearLayout;

import androidx.core.content.ContextCompat;

import com.example.evolve.R;
import com.example.evolve.databinding.ItemWeekDayBinding;

/** 两种视图共用日期、部位标签、完成标记和读屏信息。 */
final class TrainingDayView {
    private final ItemWeekDayBinding b;
    private final TrainingCalendar.Day day;
    private final boolean today;

    TrainingDayView(LinearLayout parent, TrainingCalendar.Day day, boolean today, boolean showWeekday) {
        this.day = day;
        this.today = today;
        b = ItemWeekDayBinding.inflate(LayoutInflater.from(parent.getContext()), parent, true);
        b.weekday.setVisibility(showWeekday ? View.VISIBLE : View.GONE);
        b.weekday.setText(TrainingCalendar.WEEK[day.weekday]);
        b.dayNumber.setText(String.valueOf(day.number));
        b.label.setText(day.label);
        b.done.setVisibility(day.completed ? View.VISIBLE : View.GONE);
        b.getRoot().setContentDescription((today ? "今天，" : "") + day.friendlyDate
                + "，" + day.name + "，" + day.status);
        select(false);
    }

    View root() {
        return b.getRoot();
    }

    void select(boolean selected) {
        Context context = root().getContext();
        root().setSelected(selected);
        root().setBackgroundResource(selected ? R.drawable.bg_calendar_selected : 0);
        b.dayNumber.setBackgroundResource(today ? R.drawable.bg_week_today : 0);
        int ink = ContextCompat.getColor(context, R.color.ink);
        int muted = ContextCompat.getColor(context, R.color.ink3);
        int accent = ContextCompat.getColor(context, R.color.accent);
        b.weekday.setTextColor(today ? ink : muted);
        b.dayNumber.setTextColor(today ? ContextCompat.getColor(context, R.color.bg)
                : day.muted && !selected ? muted : ink);
        b.label.setTextColor(today || selected ? ink : ContextCompat.getColor(context,
                day.muted ? R.color.ink3 : R.color.ink2));
        b.done.setImageTintList(ColorStateList.valueOf(accent));
    }
}
