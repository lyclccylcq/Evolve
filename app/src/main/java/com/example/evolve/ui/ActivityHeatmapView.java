package com.example.evolve.ui;

import android.annotation.SuppressLint;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.util.AttributeSet;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewConfiguration;

import androidx.annotation.Nullable;
import androidx.core.content.ContextCompat;

import com.example.evolve.R;
import com.example.evolve.data.Models;

import java.util.Calendar;
import java.util.HashMap;
import java.util.Locale;
import java.util.Map;

/**
 * GitHub 式训练打卡图：每列一周（周一到周日从上到下），近一年 53 列，练过的日子按时长深浅显示绿色。
 * 比屏幕宽，放在 HorizontalScrollView 里，默认滚到最右边（最近几周）。点有训练的格子回调那一天。
 * 左边的「一、三、五」用另一个 setWeekdayLabels(true) 的实例固定在滚动区域外面，不跟着滚走。
 */
public class ActivityHeatmapView extends View {
    public interface Listener {
        void onDay(Models.ActivityDay day);
    }

    private static final int[] HEAT = {R.color.heat_0, R.color.heat_1, R.color.heat_2, R.color.heat_3, R.color.heat_4};
    private static final String[] WEEKDAY_LABELS = {"一", "", "三", "", "五", "", ""};

    private final Paint cellPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint todayPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint textPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final int[] heat = new int[HEAT.length];
    private final float cell, gap, radius, labelHeight;
    private float labelWidth;
    /** true：只画星期标签（固定在左边的那一列）；false：只画格子 */
    private boolean weekdayLabels;
    private final int touchSlop;
    private final RectF rect = new RectF();

    @Nullable private Calendar start;
    @Nullable private String today;
    private int weeks;
    private final Map<String, Models.ActivityDay> days = new HashMap<>();
    @Nullable private Listener listener;
    private float downX, downY;

    public ActivityHeatmapView(Context context, @Nullable AttributeSet attrs) {
        super(context, attrs);
        float density = getResources().getDisplayMetrics().density;
        cell = 12 * density;
        gap = 3 * density;
        radius = 2.5f * density;
        labelWidth = 20 * density;
        labelHeight = 18 * density;
        for (int i = 0; i < HEAT.length; i++) heat[i] = ContextCompat.getColor(context, HEAT[i]);
        todayPaint.setStyle(Paint.Style.STROKE);
        todayPaint.setStrokeWidth(1.5f * density);
        todayPaint.setColor(ContextCompat.getColor(context, R.color.ink2));
        textPaint.setColor(ContextCompat.getColor(context, R.color.ink3));
        textPaint.setTextSize(10 * getResources().getDisplayMetrics().scaledDensity);
        touchSlop = ViewConfiguration.get(context).getScaledTouchSlop();
    }

    public void setWeekdayLabels(boolean labelsOnly) {
        weekdayLabels = labelsOnly;
        requestLayout();
        invalidate();
    }

    public void setListener(@Nullable Listener listener) {
        this.listener = listener;
    }

    public void setData(Models.Activity activity) {
        start = parse(activity.start);
        today = activity.end;
        Calendar end = parse(activity.end);
        weeks = (int) ((end.getTimeInMillis() - start.getTimeInMillis()) / (7L * 86_400_000)) + 1;
        days.clear();
        for (Models.ActivityDay d : activity.days) days.put(d.date, d);
        requestLayout();
        invalidate();
    }

    @Override
    protected void onMeasure(int widthMeasureSpec, int heightMeasureSpec) {
        int w = (int) (weekdayLabels ? labelWidth : weeks * (cell + gap));
        int h = (int) (labelHeight + 7 * (cell + gap));
        setMeasuredDimension(w, h);
    }

    @Override
    protected void onDraw(Canvas canvas) {
        Paint.FontMetrics fm = textPaint.getFontMetrics();
        if (weekdayLabels) {
            for (int row = 0; row < 7; row++) {
                if (WEEKDAY_LABELS[row].isEmpty()) continue;
                float cy = labelHeight + row * (cell + gap) + cell / 2f;
                canvas.drawText(WEEKDAY_LABELS[row], 0, cy - (fm.ascent + fm.descent) / 2f, textPaint);
            }
            return;
        }
        if (start == null || today == null) return;
        Calendar day = (Calendar) start.clone();
        int lastMonth = -1;
        for (int wk = 0; wk < weeks; wk++) {
            float x = wk * (cell + gap);
            // 月份标在这个月第一天所在的那一列上方
            int month = day.get(Calendar.MONTH);
            if (month != lastMonth && day.get(Calendar.DAY_OF_MONTH) <= 7) {
                canvas.drawText((month + 1) + "月", x, -fm.ascent, textPaint);
                lastMonth = month;
            } else if (lastMonth == -1) {
                lastMonth = month; // 第一列不是月初，不标，免得和下个月的标签挤在一起
            }
            for (int row = 0; row < 7; row++) {
                String key = key(day);
                if (key.compareTo(today) > 0) break;
                float y = labelHeight + row * (cell + gap);
                rect.set(x, y, x + cell, y + cell);
                Models.ActivityDay d = days.get(key);
                cellPaint.setColor(heat[d == null ? 0 : Math.max(1, Math.min(4, d.level))]);
                canvas.drawRoundRect(rect, radius, radius, cellPaint);
                if (key.equals(today)) canvas.drawRoundRect(rect, radius, radius, todayPaint);
                day.add(Calendar.DAY_OF_MONTH, 1);
            }
            // 一列画完 day 正好走到下一周的周一（最后一列可能提前 break，之后不再用）
        }
    }

    @SuppressLint("ClickableViewAccessibility")
    @Override
    public boolean onTouchEvent(MotionEvent e) {
        switch (e.getActionMasked()) {
            case MotionEvent.ACTION_DOWN:
                downX = e.getX();
                downY = e.getY();
                return true;
            case MotionEvent.ACTION_UP:
                if (Math.hypot(e.getX() - downX, e.getY() - downY) < touchSlop) {
                    Models.ActivityDay d = dayAt(e.getX(), e.getY());
                    if (d != null && listener != null) {
                        playSoundEffect(android.view.SoundEffectConstants.CLICK);
                        listener.onDay(d);
                    }
                }
                return true;
            default:
                return true;
        }
    }

    @Nullable
    private Models.ActivityDay dayAt(float x, float y) {
        if (start == null) return null;
        if (weekdayLabels || y < labelHeight) return null;
        int wk = (int) (x / (cell + gap));
        int row = (int) ((y - labelHeight) / (cell + gap));
        if (wk >= weeks || row > 6) return null;
        Calendar day = (Calendar) start.clone();
        day.add(Calendar.DAY_OF_MONTH, wk * 7 + row);
        return days.get(key(day));
    }

    private static Calendar parse(String iso) {
        String[] p = iso.split("-");
        Calendar c = Calendar.getInstance();
        c.clear();
        c.set(Integer.parseInt(p[0]), Integer.parseInt(p[1]) - 1, Integer.parseInt(p[2]), 12, 0);
        return c;
    }

    private static String key(Calendar c) {
        return String.format(Locale.US, "%04d-%02d-%02d",
                c.get(Calendar.YEAR), c.get(Calendar.MONTH) + 1, c.get(Calendar.DAY_OF_MONTH));
    }
}
