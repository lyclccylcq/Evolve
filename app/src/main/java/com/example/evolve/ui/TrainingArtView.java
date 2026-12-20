package com.example.evolve.ui;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.util.AttributeSet;
import android.view.View;

import androidx.core.content.ContextCompat;
import androidx.core.graphics.PathParser;

import com.example.evolve.R;

import java.util.ArrayList;
import java.util.List;

/** 原创分区示意，镜像绘制左右两侧。仅在部位变化时构建路径。 */
public final class TrainingArtView extends View {
    private static final float WIDTH = 196f;
    private static final float HEIGHT = 168f;
    private final List<Layer> layers = new ArrayList<>();
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final int ink;
    private final int orange;
    private TrainingFocus focus;

    public TrainingArtView(Context context, AttributeSet attrs) {
        super(context, attrs);
        ink = ContextCompat.getColor(context, R.color.ink);
        orange = ContextCompat.getColor(context, R.color.primary);
        paint.setStrokeWidth(1f);
        paint.setStrokeCap(Paint.Cap.ROUND);
        paint.setStrokeJoin(Paint.Join.ROUND);
    }

    void setFocus(TrainingFocus value) {
        if (focus == value) return;
        focus = value;
        layers.clear();
        if (value == TrainingFocus.LEGS || value == TrainingFocus.LOWER || value == TrainingFocus.GLUTES) {
            lowerBody();
        } else if (value != TrainingFocus.NONE) {
            upperBody();
        }
        invalidate();
    }

    private void upperBody() {
        boolean upper = focus == TrainingFocus.UPPER;
        boolean back = focus == TrainingFocus.BACK;
        boolean core = focus == TrainingFocus.CORE;
        region(false, 0, "M97 6H85Q85 20 78 24L54 32Q35 32 28 49L24 69L18 91Q17 102 10 115L3 144L21 148L35 123L40 107Q51 99 55 79L58 90Q65 103 64 119L60 139Q80 155 97 155Z");
        region(upper || focus == TrainingFocus.SHOULDERS, 245, "M28 64Q30 34 54 35L72 38Q47 47 45 65Q34 66 25 74Z");
        region(upper || focus == TrainingFocus.ARMS, 215, "M42 68Q46 93 28 108L21 97L26 78ZM21 106L30 114L11 143L6 142Z");
        region(false, 0, "M58 83L75 115L65 111ZM65 133L77 123L95 151Q83 151 65 138Z");
        if (back) {
            region(true, 225, "M96.5 18C88 23 78 30 58 34C71 37 79 40 83 49C87 57 91 65 96.5 68Z");
            region(true, 195, "M52 57C56 48 63 43 72 41C81 43 84 61 94 70L83 77C76 69 65 63 52 57Z");
            region(true, 250, "M49 60Q65 66 82 80L95 72L93 100Q85 106 76 123C76 113 69 103 64 94L57 72Z");
            region(true, 155, "M94 104Q84 113 79 126L96 145Z");
            line(55, "M93 28Q91 38 94 46M61 54Q72 57 79 64M68 75Q79 82 85 96M62 76L75 98M89 87L91 75");
        } else {
            region(false, 0, "M58 34L80 26Q83 25 89 12L97 29V39Q76 34 58 34Z");
            region(upper || focus == TrainingFocus.CHEST, 245, "M96 43Q84 38 72 40Q55 45 50 60L59 66Q65 76 81 76Q93 76 96 70Z");
            region(core, 235, "M96 78Q89 80 80 79L78 91L96 90ZM96 93L78 94L78 106L96 104ZM96 107L79 109L81 120L96 119ZM96 122L82 123Q86 139 96 146Z");
            region(core, 180, "M58 72L77 80L75 92L63 86ZM64 90L74 96L76 107L67 102ZM67 106L77 112L80 123L67 117Z");
            line(55, "M55 58Q74 53 89 57M56 60Q70 68 87 67M88 22L95 30M82 86L91 85M83 100L92 99M84 114L92 113");
        }
        line(95, "M85 6Q85 20 78 24L54 32Q35 32 28 49L24 69L18 91Q17 102 10 115L3 144M21 148L35 123L40 107Q51 99 55 79L58 90Q65 103 64 119L60 139M44 65Q48 44 69 39M57 73L51 64M47 70Q48 86 37 96M34 102Q37 110 31 119M16 117L8 137M63 138Q68 132 77 130M67 114L72 121");
    }

    private void lowerBody() {
        boolean glutes = focus == TrainingFocus.GLUTES;
        region(false, 0, "M50 9Q75 16 97 16L97 44L92 57L84 97Q85 110 81 128L76 156H58L56 136Q49 115 54 97L52 87Q37 48 50 9Z");
        if (glutes) {
            region(true, 245, "M51 17Q66 25 94 26L96 44Q89 59 71 56Q56 54 47 46Q47 31 51 17Z");
            region(false, 0, "M47 50Q58 58 68 59L63 91L54 80ZM71 60L88 57Q86 77 75 93L67 90Z");
        } else {
            region(focus == TrainingFocus.LOWER, 155, "M48 29Q70 43 94 45L97 18Q72 18 52 13Z");
            region(true, 245, "M48 31Q44 56 55 85L64 91L59 78Q52 51 48 31ZM51 29Q58 38 75 44Q78 66 68 87Q54 63 51 29ZM80 46L89 50Q84 78 75 93L70 91Q78 72 80 46Z");
        }
        region(!glutes, 185, "M56 100Q53 122 61 137L62 151H66L64 113ZM68 112L70 146Q78 135 81 105L77 101Z");
        line(95, "M50 9Q37 48 52 87L54 97Q49 115 56 136L58 156M76 156L81 128Q85 110 84 97L92 57L97 44M61 96Q66 103 72 96M61 111L59 121M74 133L77 117");
    }

    private void region(boolean highlight, int opacity, String data) {
        layers.add(new Layer(data, highlight ? orange : ink, highlight ? opacity : 36, Paint.Style.FILL));
    }

    private void line(int opacity, String data) {
        layers.add(new Layer(data, ink, opacity, Paint.Style.STROKE));
    }

    @Override protected void onDraw(Canvas canvas) {
        super.onDraw(canvas);
        float scale = Math.min(getWidth() / WIDTH, getHeight() / HEIGHT);
        canvas.save();
        canvas.translate((getWidth() - WIDTH * scale) / 2, (getHeight() - HEIGHT * scale) / 2);
        canvas.scale(scale, scale);
        drawHalf(canvas);
        canvas.translate(WIDTH, 0);
        canvas.scale(-1, 1);
        drawHalf(canvas);
        canvas.restore();
    }

    private void drawHalf(Canvas canvas) {
        for (int i = 0; i < layers.size(); i++) {
            Layer layer = layers.get(i);
            paint.setStyle(layer.style);
            paint.setColor(layer.color);
            paint.setAlpha(layer.alpha);
            canvas.drawPath(layer.path, paint);
        }
    }

    private static final class Layer {
        final Path path;
        final int color;
        final int alpha;
        final Paint.Style style;

        Layer(String data, int color, int alpha, Paint.Style style) {
            this.path = PathParser.createPathFromPathData(data);
            this.color = color;
            this.alpha = alpha;
            this.style = style;
        }
    }
}
