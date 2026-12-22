package com.example.evolve.ui;

import android.content.res.ColorStateList;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.ColorFilter;
import android.graphics.PixelFormat;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.BitmapDrawable;
import android.graphics.drawable.GradientDrawable;
import android.view.View;
import android.widget.ImageView;
import android.widget.TextView;

import androidx.core.content.ContextCompat;
import androidx.core.graphics.ColorUtils;

import com.example.evolve.R;
import com.google.android.material.button.MaterialButton;

/** 三个入口共用同一套徽章与等级色。名次只用于领奖台，和称号等级独立。 */
final class HonorArt {
    private HonorArt() {}

    static int dp(View view, int units) {
        return Math.round(units * view.getResources().getDisplayMetrics().density);
    }

    private static int color(View view, int res) {
        return ContextCompat.getColor(view.getContext(), res);
    }

    static int ink(View view, Honor honor) {
        switch (honor.grade) {
            case MINT: return color(view, R.color.honor_mint);
            case BLUE: return color(view, R.color.honor_blue);
            case VIOLET: return color(view, R.color.honor_violet);
            case GOLD: return color(view, R.color.honor_gold);
            case ROSE: return color(view, R.color.honor_rose);
            case JADE: return color(view, R.color.honor_jade);
            default: return color(view, R.color.honor_basic);
        }
    }

    static int medal(View v, int rank) {
        return color(v, rank == 1 ? R.color.honor_gold : rank == 2 ? R.color.honor_silver : R.color.honor_bronze);
    }

    private static BitmapDrawable pixel(View view, Honor.Mark mark, int ink, int size) {
        Bitmap bitmap = Bitmap.createBitmap(12, 12, Bitmap.Config.ARGB_8888);
        int glint = ColorUtils.blendARGB(ink, Color.WHITE, ColorUtils.calculateLuminance(ink) > .4 ? .48f : .2f);
        for (int y = 0; y < 12; y++) {
            for (int x = 0; x < 12; x++) {
                char dot = mark.pixels[y].charAt(x);
                if (dot != '.') bitmap.setPixel(x, y, dot == '+' ? glint : ink);
            }
        }
        BitmapDrawable icon = new BitmapDrawable(view.getResources(), bitmap);
        icon.setFilterBitmap(false);
        icon.setBounds(0, 0, dp(view, size), dp(view, size));
        return icon;
    }

    static GradientDrawable tile(View v, int tint, int radius, float strength, float outline) {
        int base = color(v, R.color.card);
        GradientDrawable bg = new GradientDrawable(GradientDrawable.Orientation.TL_BR,
                new int[]{ColorUtils.blendARGB(base, tint, strength), base});
        bg.setCornerRadius(dp(v, radius));
        if (outline > 0) bg.setStroke(Math.max(1, dp(v, 1)), ColorUtils.blendARGB(base, tint, outline));
        return bg;
    }

    static void emblem(ImageView view, Honor h, boolean available) {
        int shade = available ? ink(view, h) : color(view, R.color.ink3);
        view.setImageDrawable(pixel(view, h.mark, shade, 24));
        view.setBackground(tile(view, shade, 11, available ? .18f : .04f, available ? .34f : .11f));
        view.setAlpha(available ? 1 : .64f);
    }

    static void crown(ImageView view) {
        view.setImageDrawable(pixel(view, Honor.Mark.CROWN, medal(view, 1), 24));
    }

    // 单人领奖台的像素桂冠。按头像两侧的实际空间作对称绘制。
    static Drawable laurels(int shade) {
        return new Drawable() {
            private final Paint paint = new Paint();
            @Override public void draw(Canvas canvas) {
                float u = Math.min(getBounds().width() / 60f, getBounds().height() / 24f);
                int save = canvas.save();
                canvas.translate(getBounds().exactCenterX(), getBounds().exactCenterY() - u);
                canvas.scale(u, u);
                paint.setColor(shade);
                for (int side = 0; side < 2; side++) {
                    for (int i = 0; i < 5; i++) {
                        int x = 13 + i * 3 - i * i / 4;
                        int y = 7 - i * 3;
                        canvas.drawRect(x, y, x + 3, y + 1, paint);
                        canvas.drawRect(x + 1, y - 1, x + 4, y, paint);
                        canvas.drawRect(x - 1, y - 2, x + 1, y, paint);
                    }
                    canvas.drawRect(24, 0, 25, 5, paint);
                    canvas.drawRect(22, 2, 27, 3, paint);
                    canvas.drawRect(16, -9, 17, -8, paint);
                    canvas.scale(-1, 1);
                }
                canvas.restoreToCount(save);
            }
            @Override public void setAlpha(int alpha) { paint.setAlpha(alpha); }
            @Override public void setColorFilter(ColorFilter filter) { paint.setColorFilter(filter); }
            @Override public int getOpacity() { return PixelFormat.TRANSLUCENT; }
        };
    }

    static void label(TextView v, Honor h, String name) {
        int shade = ink(v, h);
        int base = color(v, R.color.card);
        int fill = ColorUtils.blendARGB(base, shade, .095f);
        int edge = ColorUtils.blendARGB(base, shade, .32f);
        v.setText(name);
        v.setTextColor(shade);
        v.setContentDescription(name + "，" + h.grade.label + "称号");
        if (v instanceof MaterialButton) {
            MaterialButton button = (MaterialButton) v;
            button.setIconTint(null);
            button.setIcon(pixel(v, h.mark, shade, 18));
            button.setIconSize(dp(v, 18));
            button.setBackgroundTintList(ColorStateList.valueOf(fill));
            button.setStrokeWidth(dp(v, 1));
            button.setStrokeColor(ColorStateList.valueOf(edge));
        } else {
            v.setBackground(tile(v, shade, 7, .11f, .30f));
            v.setCompoundDrawablesRelative(pixel(v, h.mark, shade, 12), null, null, null);
            v.setCompoundDrawablePadding(dp(v, 4));
        }
    }
}
