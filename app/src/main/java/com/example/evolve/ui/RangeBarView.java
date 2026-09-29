package com.example.evolve.ui;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.util.AttributeSet;
import android.view.View;

import androidx.annotation.Nullable;
import androidx.core.content.ContextCompat;

import com.example.evolve.R;

/**
 * 横条：底色轨道上标出建议区间（例如每周 10–20 组），再画出当前值。
 * 低于区间用浅色，区间内用主色，超出区间用强调色。
 */
public class RangeBarView extends View {
    private float value;
    private float low = 10;
    private float high = 20;
    private float max = 25;

    private final Paint trackPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint bandPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint barPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final RectF rect = new RectF();
    private final int belowColor;
    private final int inRangeColor;
    private final int aboveColor;

    public RangeBarView(Context context, @Nullable AttributeSet attrs) {
        super(context, attrs);
        trackPaint.setColor(ContextCompat.getColor(context, R.color.fill));
        // 建议区间：主色的 20% 透明度，日间是浅灰，夜间是淡紫
        bandPaint.setColor((ContextCompat.getColor(context, R.color.primary) & 0x00FFFFFF) | 0x33000000);
        belowColor = ContextCompat.getColor(context, R.color.ink3);
        inRangeColor = ContextCompat.getColor(context, R.color.primary);
        aboveColor = ContextCompat.getColor(context, R.color.accent);
    }

    public void setRange(float low, float high, float max) {
        this.low = low;
        this.high = high;
        this.max = max;
        invalidate();
    }

    public void setValue(float value) {
        this.value = value;
        invalidate();
    }

    @Override
    protected void onDraw(Canvas canvas) {
        float w = getWidth();
        float h = getHeight();
        float r = h / 2;

        rect.set(0, 0, w, h);
        canvas.drawRoundRect(rect, r, r, trackPaint);

        // 建议区间
        rect.set(w * low / max, 0, w * high / max, h);
        canvas.drawRect(rect, bandPaint);

        if (value <= 0) return;
        barPaint.setColor(value < low ? belowColor : value <= high ? inRangeColor : aboveColor);
        rect.set(0, 0, Math.max(h, w * Math.min(value, max) / max), h);
        canvas.drawRoundRect(rect, r, r, barPaint);
    }
}
