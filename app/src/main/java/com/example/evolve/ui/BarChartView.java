package com.example.evolve.ui;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.RectF;
import android.graphics.Typeface;
import android.util.AttributeSet;
import android.view.MotionEvent;
import android.view.View;

import androidx.annotation.ColorInt;
import androidx.annotation.Nullable;
import androidx.core.content.ContextCompat;

import com.example.evolve.R;

import java.util.Arrays;

/**
 * 简洁的柱状图：当前时间段（今天 / 本月）的柱子用实色，其余用浅色。
 * 点一根柱子会在上方显示数值；默认显示最高的那根。
 * 有负数时（例如热量盈余）画一条零线，负数的柱子往下画，可以用另一种颜色。
 */
public class BarChartView extends View {
    public interface Formatter {
        String format(float value);
    }

    private String[] labels = new String[0];
    private float[] values = new float[0];
    private int highlight = -1;
    private int selected = -1;
    private Formatter formatter = v -> String.valueOf(Math.round(v));

    private final Paint barPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint labelPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint valuePaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint linePaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final RectF rect = new RectF();
    private final Path path = new Path();
    private final float[] radii = new float[8];
    private final float dp;
    private int barColor;
    private Integer negativeColor;
    private final int inkColor;
    private final int mutedColor;

    public BarChartView(Context context, @Nullable AttributeSet attrs) {
        super(context, attrs);
        dp = getResources().getDisplayMetrics().density;
        float sp = getResources().getDisplayMetrics().scaledDensity;
        inkColor = ContextCompat.getColor(context, R.color.ink);
        mutedColor = ContextCompat.getColor(context, R.color.ink3);
        barColor = ContextCompat.getColor(context, R.color.primary);

        labelPaint.setTextSize(11 * sp);
        labelPaint.setTextAlign(Paint.Align.CENTER);
        valuePaint.setTextSize(12 * sp);
        valuePaint.setTextAlign(Paint.Align.CENTER);
        valuePaint.setTypeface(Typeface.DEFAULT_BOLD);
        valuePaint.setColor(inkColor);
        linePaint.setColor(ContextCompat.getColor(context, R.color.line));
        linePaint.setStrokeWidth(dp);
        setClickable(true);
    }

    public void setBarColor(@ColorInt int color) {
        barColor = color;
        invalidate();
    }

    public void setNegativeColor(@ColorInt int color) {
        negativeColor = color;
        invalidate();
    }

    public void setFormatter(Formatter formatter) {
        this.formatter = formatter;
        invalidate();
    }

    public void setData(String[] labels, float[] values, int highlight) {
        this.labels = labels;
        this.values = values;
        this.highlight = highlight;
        this.selected = -1;
        invalidate();
    }

    @Override
    protected void onDraw(Canvas canvas) {
        int n = values.length;
        float width = getWidth();
        float top = 22 * dp;
        float bottom = getHeight() - 22 * dp;
        canvas.drawLine(0, bottom, width, bottom, linePaint);
        if (n == 0) return;

        float max = 0;
        float min = 0;
        int maxIndex = -1;
        for (int i = 0; i < n; i++) {
            max = Math.max(max, values[i]);
            min = Math.min(min, values[i]);
            if (values[i] != 0 && (maxIndex < 0 || Math.abs(values[i]) > Math.abs(values[maxIndex]))) maxIndex = i;
        }
        if (maxIndex < 0) {
            labelPaint.setColor(mutedColor);
            canvas.drawText("暂无数据", width / 2, (top + bottom) / 2, labelPaint);
            drawLabels(canvas, n, width, bottom);
            return;
        }

        float span = max - min;
        float zero = top + max / span * (bottom - top);
        if (min < 0) canvas.drawLine(0, zero, width, zero, linePaint);
        float slot = width / n;
        float barWidth = Math.min(slot * 0.56f, 22 * dp);
        float radius = Math.min(barWidth / 2, 6 * dp);
        // 默认显示当前这一天 / 这个月；那里没数据就显示绝对值最大的
        int shown = selected >= 0 ? selected
                : highlight >= 0 && highlight < n && values[highlight] != 0 ? highlight : maxIndex;

        for (int i = 0; i < n; i++) {
            if (values[i] == 0) continue;
            float cx = slot * (i + 0.5f);
            float h = Math.max(Math.abs(values[i]) / span * (bottom - top), 3 * dp);
            boolean negative = values[i] < 0;
            if (negative) rect.set(cx - barWidth / 2, zero, cx + barWidth / 2, zero + h);
            else rect.set(cx - barWidth / 2, zero - h, cx + barWidth / 2, zero);
            int color = negative && negativeColor != null ? negativeColor : barColor;
            int muted = (color & 0x00FFFFFF) | 0x4D000000; // 30% 不透明度
            barPaint.setColor(i == shown ? color : muted);
            // 远离零线的一端圆角、靠零线的一端方角，用一个路径画，避免半透明颜色叠加出深色条
            float r = Math.min(radius, h);
            Arrays.fill(radii, 0);
            int from = negative ? 4 : 0;
            for (int k = from; k < from + 4; k++) radii[k] = r;
            path.reset();
            path.addRoundRect(rect, radii, Path.Direction.CW);
            canvas.drawPath(path, barPaint);
        }

        float cx = slot * (shown + 0.5f);
        // 正数写在柱顶上方，负数写在零线上方，不会和底部的标签挤在一起
        float textY = values[shown] > 0
                ? zero - Math.max(values[shown] / span * (bottom - top), 3 * dp) - 6 * dp
                : zero - 6 * dp;
        String text = formatter.format(values[shown]);
        float half = valuePaint.measureText(text) / 2;
        cx = Math.max(half, Math.min(width - half, cx));
        canvas.drawText(text, cx, textY, valuePaint);

        drawLabels(canvas, n, width, bottom);
    }

    private void drawLabels(Canvas canvas, int n, float width, float bottom) {
        float slot = width / n;
        // 柱子多（按天看一个月）时只标 1、5、10…，避免挤在一起
        boolean sparse = n > 12;
        for (int i = 0; i < n; i++) {
            if (sparse && i != 0 && (i + 1) % 5 != 0) continue;
            labelPaint.setColor(i == highlight ? inkColor : mutedColor);
            labelPaint.setFakeBoldText(i == highlight);
            canvas.drawText(labels[i], slot * (i + 0.5f), bottom + 16 * dp, labelPaint);
        }
    }

    @Override
    public boolean onTouchEvent(MotionEvent event) {
        if (values.length == 0) return super.onTouchEvent(event);
        if (event.getAction() == MotionEvent.ACTION_DOWN) {
            int index = (int) (event.getX() / (getWidth() / (float) values.length));
            index = Math.max(0, Math.min(values.length - 1, index));
            if (values[index] != 0 && index != selected) {
                selected = index;
                invalidate();
            }
        }
        if (event.getAction() == MotionEvent.ACTION_UP) performClick();
        return true;
    }

    @Override
    public boolean performClick() {
        return super.performClick();
    }
}
