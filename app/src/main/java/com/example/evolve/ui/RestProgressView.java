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

/** A display-only arc; it never schedules time or changes a rest deadline. */
public final class RestProgressView extends View {
    private final Paint track = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint remaining = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final RectF bounds = new RectF();
    private float fraction;

    public RestProgressView(Context context, @Nullable AttributeSet attrs) {
        super(context, attrs);
        float stroke = 10 * getResources().getDisplayMetrics().density;
        for (Paint paint : new Paint[]{track, remaining}) {
            paint.setStyle(Paint.Style.STROKE);
            paint.setStrokeWidth(stroke);
            paint.setStrokeCap(Paint.Cap.ROUND);
        }
        track.setColor(ContextCompat.getColor(context, R.color.rest_track));
        remaining.setColor(ContextCompat.getColor(context, R.color.rest_accent));
    }

    public void setProgress(float value) {
        float clamped = Math.max(0, Math.min(1, value));
        if (fraction == clamped) return;
        fraction = clamped;
        invalidate();
    }

    @Override protected void onSizeChanged(int w, int h, int oldw, int oldh) {
        float inset = 12 * getResources().getDisplayMetrics().density + track.getStrokeWidth() / 2;
        float diameter = Math.max(0, Math.min(w, h) - 2 * inset);
        bounds.set((w - diameter) / 2, (h - diameter) / 2, (w + diameter) / 2, (h + diameter) / 2);
    }

    @Override protected void onDraw(Canvas canvas) {
        super.onDraw(canvas);
        canvas.drawOval(bounds, track);
        if (fraction > 0) canvas.drawArc(bounds, -90, 360 * fraction, false, remaining);
    }
}
