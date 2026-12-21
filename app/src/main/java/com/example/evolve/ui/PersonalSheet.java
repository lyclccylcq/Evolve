package com.example.evolve.ui;

import android.content.Context;
import android.content.res.ColorStateList;
import android.view.Gravity;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

import androidx.core.content.ContextCompat;

import com.example.evolve.R;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.ItemPersonalTitleBinding;
import com.example.evolve.databinding.SheetPersonalBinding;
import com.google.android.material.bottomsheet.BottomSheetBehavior;
import com.google.android.material.bottomsheet.BottomSheetDialog;
import com.google.android.material.imageview.ShapeableImageView;

/** 头像与称号均从有限选项中单选。只向外传递被点击的那一项。 */
final class PersonalSheet {
    interface Choice { void select(String key, String id); }

    private final Context context;
    private final Choice choice;
    private final BottomSheetDialog dialog;
    private final SheetPersonalBinding b;

    PersonalSheet(Context context, Choice choice) {
        this.context = context;
        this.choice = choice;
        dialog = new BottomSheetDialog(context);
        b = SheetPersonalBinding.inflate(LayoutInflater.from(context));
        dialog.setContentView(b.getRoot());
        dialog.getBehavior().setSkipCollapsed(true);
        dialog.getBehavior().setState(BottomSheetBehavior.STATE_EXPANDED);
        b.close.setOnClickListener(v -> dismiss());
    }

    void dismiss() { dialog.dismiss(); }

    void avatars(PixelAvatars avatars, String current) {
        b.headline.setText("选择像素头像");
        b.description.setText("点选头像即可更换");
        for (int start = 0; start < PixelAvatars.count(); start += PixelAvatars.COLUMNS) {
            LinearLayout row = new LinearLayout(context);
            row.setOrientation(LinearLayout.HORIZONTAL);
            row.setBaselineAligned(false);
            b.choices.addView(row, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            for (int i = start; i < start + PixelAvatars.COLUMNS; i++) {
                boolean selected = i == PixelAvatars.index(current);
                LinearLayout cell = new LinearLayout(context);
                cell.setOrientation(LinearLayout.VERTICAL);
                cell.setGravity(Gravity.CENTER);
                cell.setPadding(dp(4), dp(4), dp(4), dp(12));
                row.addView(cell, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
                ShapeableImageView face = new ShapeableImageView(context);
                face.setShapeAppearanceModel(face.getShapeAppearanceModel().toBuilder().setAllCornerSizes(dp(15)).build());
                face.setScaleType(ImageView.ScaleType.CENTER_CROP);
                face.setAdjustViewBounds(true);
                face.setMaxWidth(dp(112));
                face.setMaxHeight(dp(112));
                face.setPadding(dp(3), dp(3), dp(3), dp(3));
                avatars.bind(face, i);
                cell.addView(face, ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
                TextView label = new TextView(context);
                label.setTextAppearance(R.style.TextAppearance_Evolve_Caption);
                label.setText(selected ? PixelAvatars.name(i) + " · 当前" : PixelAvatars.name(i));
                label.setGravity(Gravity.CENTER);
                label.setPadding(0, dp(4), 0, 0);
                cell.addView(label);
                cell.setSelected(selected);
                cell.setContentDescription(PixelAvatars.name(i) + (selected ? "，当前头像" : "，设为头像"));
                if (selected) {
                    face.setStrokeColor(ColorStateList.valueOf(color(R.color.primary)));
                    face.setStrokeWidth(dp(3));
                    label.setTextColor(color(R.color.accent));
                } else {
                    String id = PixelAvatars.id(i);
                    cell.setOnClickListener(v -> apply("avatar_id", id));
                }
            }
        }
        dialog.show();
    }

    void titles(Models.Personal state) {
        b.headline.setText("称号馆");
        b.description.setText("累计签到 " + state.totalDays + " 天 · 断签也会保留已解锁的称号");
        for (Models.PersonalTitle title : state.titles) {
            ItemPersonalTitleBinding item = ItemPersonalTitleBinding.inflate(LayoutInflater.from(context), b.choices, true);
            boolean current = title.id.equals(state.titleId);
            boolean locked = title.days > state.totalDays;
            item.name.setText(title.name);
            item.condition.setText(title.days == 0 ? "初始称号" : "累计签到 " + title.days + " 天");
            item.status.setText(current ? "佩戴中" : locked ? "还差 " + (title.days - state.totalDays) + " 天" : "佩戴");
            int tint = color(locked ? R.color.ink3 : R.color.accent);
            item.icon.setColorFilter(tint);
            item.status.setTextColor(tint);
            View row = item.getRoot();
            row.setBackgroundTintList(ColorStateList.valueOf(color(current ? R.color.accent_soft : R.color.bg)));
            if (!current && !locked) row.setOnClickListener(v -> apply("title_id", title.id));
        }
        dialog.show();
    }

    private void apply(String key, String id) {
        dismiss();
        choice.select(key, id);
    }

    private int color(int id) { return ContextCompat.getColor(context, id); }
    private int dp(int value) { return Math.round(value * context.getResources().getDisplayMetrics().density); }
}
