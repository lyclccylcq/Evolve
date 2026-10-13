package com.example.evolve.ui;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.RectF;
import android.util.AttributeSet;
import android.util.Log;
import android.view.View;

import androidx.annotation.Nullable;
import androidx.core.content.ContextCompat;
import androidx.core.graphics.PathParser;

import com.example.evolve.R;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Iterator;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * 人体肌群图：正面和背面并排，每块肌肉按所属肌群这段时间的训练量上色（GitHub 同款绿色，0–4 档）。
 * 轮廓来自 MuscleMap（MIT），由 tools/gen_body_paths.py 转成 assets/body_paths.json。
 * 统计只分到 10 个肌群，所以一个肌群可能对应图上好几块（背 = 上背 + 下背 + 斜方肌）；
 * 前臂、小腿前侧不计入统计，画成中性色；头、手、脚等是轮廓。
 */
public class BodyMapView extends View {
    /** 统计用的肌群 → 图上的部位 */
    private static final Map<String, String[]> GROUP_PARTS = new HashMap<>();
    static {
        GROUP_PARTS.put("胸", new String[]{"chest"});
        // 肩袖嵌在上背的图形里，跟着上背上色
        GROUP_PARTS.put("背", new String[]{"upper-back", "lower-back", "trapezius", "rotator-cuff"});
        GROUP_PARTS.put("肩", new String[]{"deltoids"});
        GROUP_PARTS.put("二头", new String[]{"biceps"});
        GROUP_PARTS.put("三头", new String[]{"triceps"});
        // 统计里髋内收算股四头
        GROUP_PARTS.put("股四头", new String[]{"quadriceps", "adductors"});
        GROUP_PARTS.put("腿后侧", new String[]{"hamstring"});
        GROUP_PARTS.put("臀", new String[]{"gluteal"});
        GROUP_PARTS.put("小腿", new String[]{"calves"});
        GROUP_PARTS.put("核心", new String[]{"abs", "obliques"});
    }
    private static final Set<String> INERT =
            new HashSet<>(Arrays.asList("head", "hair", "neck", "hands", "feet", "knees", "ankles"));
    private static final int[] HEAT = {R.color.heat_0, R.color.heat_1, R.color.heat_2, R.color.heat_3, R.color.heat_4};

    private static final class Part {
        final String slug;
        final Path path;

        Part(String slug, Path path) {
            this.slug = slug;
            this.path = path;
        }
    }

    private static final class Side {
        final RectF viewBox;
        final List<Part> parts;

        Side(RectF viewBox, List<Part> parts) {
            this.viewBox = viewBox;
            this.parts = parts;
        }
    }

    /** 解析一次，所有图共用：{"male": [正面, 背面], "female": [...]} */
    @Nullable private static Map<String, Side[]> figures;

    private final Paint fill = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint stroke = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final int[] heat = new int[HEAT.length];
    private final int muscleColor;
    private final int inertColor;
    private final float gap;
    private final float maxHeight;

    private String body = "male";
    private Map<String, Integer> partLevels = Collections.emptyMap();

    public BodyMapView(Context context, @Nullable AttributeSet attrs) {
        super(context, attrs);
        for (int i = 0; i < HEAT.length; i++) heat[i] = ContextCompat.getColor(context, HEAT[i]);
        muscleColor = ContextCompat.getColor(context, R.color.body_muscle);
        inertColor = ContextCompat.getColor(context, R.color.body_inert);
        fill.setStyle(Paint.Style.FILL);
        // 肌肉之间用卡片底色描一圈细边隔开
        stroke.setStyle(Paint.Style.STROKE);
        stroke.setColor(ContextCompat.getColor(context, R.color.card));
        stroke.setStrokeJoin(Paint.Join.ROUND);
        float density = getResources().getDisplayMetrics().density;
        gap = 16 * density;
        maxHeight = 300 * density;
    }

    /**
     * @param body   "male" 或 "female"
     * @param levels 肌群 → 0–4 档
     */
    public void setData(String body, Map<String, Integer> levels) {
        this.body = "female".equals(body) ? "female" : "male";
        Map<String, Integer> parts = new HashMap<>();
        for (Map.Entry<String, Integer> e : levels.entrySet()) {
            String[] slugs = GROUP_PARTS.get(e.getKey());
            if (slugs == null) continue;
            for (String slug : slugs) parts.put(slug, e.getValue());
        }
        partLevels = parts;
        requestLayout();
        invalidate();
    }

    @Override
    protected void onMeasure(int widthMeasureSpec, int heightMeasureSpec) {
        int width = MeasureSpec.getSize(widthMeasureSpec);
        Side[] sides = figures(getContext()).get(body);
        float ratio = sides == null ? 1.8f : sides[0].viewBox.height() / sides[0].viewBox.width();
        float figureWidth = (width - getPaddingLeft() - getPaddingRight() - gap) / 2f;
        int height = (int) Math.min(maxHeight, figureWidth * ratio) + getPaddingTop() + getPaddingBottom();
        setMeasuredDimension(width, resolveSize(height, heightMeasureSpec));
    }

    @Override
    protected void onDraw(Canvas canvas) {
        Side[] sides = figures(getContext()).get(body);
        if (sides == null) return;
        float h = getHeight() - getPaddingTop() - getPaddingBottom();
        float ratio = sides[0].viewBox.height() / sides[0].viewBox.width();
        float figureWidth = h / ratio;
        // 两个人并排居中
        float left = (getWidth() - figureWidth * 2 - gap) / 2f;
        for (int i = 0; i < sides.length; i++) {
            drawSide(canvas, sides[i], left + i * (figureWidth + gap), getPaddingTop(), figureWidth, h);
        }
    }

    private void drawSide(Canvas canvas, Side side, float x, float y, float w, float h) {
        RectF vb = side.viewBox;
        float scale = Math.min(w / vb.width(), h / vb.height());
        canvas.save();
        canvas.translate(x, y);
        canvas.scale(scale, scale);
        canvas.translate(-vb.left, -vb.top);
        stroke.setStrokeWidth(2.5f);
        for (Part part : side.parts) {
            fill.setColor(colorOf(part.slug));
            canvas.drawPath(part.path, fill);
            canvas.drawPath(part.path, stroke);
        }
        canvas.restore();
    }

    private int colorOf(String slug) {
        if (INERT.contains(slug)) return inertColor;
        Integer level = partLevels.get(slug);
        return level == null || level <= 0 ? muscleColor : heat[Math.min(4, level)];
    }

    // ---------- 路径数据 ----------

    private static synchronized Map<String, Side[]> figures(Context context) {
        if (figures != null) return figures;
        Map<String, Side[]> out = new HashMap<>();
        try (InputStream in = context.getAssets().open("body_paths.json")) {
            JSONObject root = new JSONObject(new String(readAll(in), StandardCharsets.UTF_8));
            for (String gender : new String[]{"male", "female"}) {
                JSONObject g = root.getJSONObject(gender);
                out.put(gender, new Side[]{side(g.getJSONObject("front")), side(g.getJSONObject("back"))});
            }
        } catch (Exception e) {
            // 数据坏了就不画，统计页其他部分照常显示
            Log.w("BodyMapView", "loading body_paths.json failed", e);
        }
        figures = out;
        return out;
    }

    private static Side side(JSONObject json) throws Exception {
        JSONArray vb = json.getJSONArray("vb");
        float x = (float) vb.getDouble(0), y = (float) vb.getDouble(1);
        RectF viewBox = new RectF(x, y, x + (float) vb.getDouble(2), y + (float) vb.getDouble(3));
        List<Part> parts = new ArrayList<>();
        JSONObject p = json.getJSONObject("parts");
        for (Iterator<String> it = p.keys(); it.hasNext(); ) {
            String slug = it.next();
            JSONArray paths = p.getJSONArray(slug);
            for (int i = 0; i < paths.length(); i++) {
                try {
                    Path path = PathParser.createPathFromPathData(paths.getString(i));
                    if (path != null) parts.add(new Part(slug, path));
                } catch (RuntimeException e) {
                    // 个别路径解析不了只少画这一块（gen_body_paths.py 已经把写法规范过）
                    Log.w("BodyMapView", "bad path for " + slug, e);
                }
            }
        }
        return new Side(viewBox, parts);
    }

    private static byte[] readAll(InputStream in) throws java.io.IOException {
        java.io.ByteArrayOutputStream out = new java.io.ByteArrayOutputStream();
        byte[] buf = new byte[16 * 1024];
        int n;
        while ((n = in.read(buf)) != -1) out.write(buf, 0, n);
        return out.toByteArray();
    }
}
