package com.example.evolve.ui;

import android.content.Context;
import android.content.res.ColorStateList;
import android.view.Gravity;
import android.view.LayoutInflater;
import android.view.ViewGroup;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

import androidx.core.content.ContextCompat;

import com.example.evolve.R;
import com.example.evolve.databinding.SheetPersonalBinding;
import com.google.android.material.bottomsheet.BottomSheetBehavior;
import com.google.android.material.bottomsheet.BottomSheetDialog;
import com.google.android.material.imageview.ShapeableImageView;

/** 只允许选择内置的像素头像。 */
final class PersonalSheet {
    interface Choice { void select(String id); }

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
                    cell.setOnClickListener(v -> {
                        dismiss();
                        choice.select(id);
                    });
                }
            }
        }
        dialog.show();
    }

    private int color(int id) { return ContextCompat.getColor(context, id); }
    private int dp(int value) { return Math.round(value * context.getResources().getDisplayMetrics().density); }
}
