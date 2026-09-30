package com.example.evolve.ui;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Typeface;
import android.text.SpannableStringBuilder;
import android.text.Spanned;
import android.text.style.LeadingMarginSpan;
import android.text.style.RelativeSizeSpan;
import android.text.style.StyleSpan;
import android.view.LayoutInflater;
import android.view.View;
import android.widget.ImageView;

import androidx.annotation.NonNull;

import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Format;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.SheetGuideBinding;
import com.google.android.material.bottomsheet.BottomSheetBehavior;
import com.google.android.material.bottomsheet.BottomSheetDialog;
import com.google.android.material.dialog.MaterialAlertDialogBuilder;

import java.util.List;

import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;

/** 动作指导：真人示意图（起始 / 结束姿势）+ 中文做法。 */
final class GuideSheet {
    private GuideSheet() {}

    static void show(Context context, String exerciseName) {
        BottomSheetDialog dialog = new BottomSheetDialog(context);
        SheetGuideBinding b = SheetGuideBinding.inflate(LayoutInflater.from(context));
        dialog.setContentView(b.getRoot());
        dialog.getBehavior().setState(BottomSheetBehavior.STATE_EXPANDED);
        dialog.getBehavior().setSkipCollapsed(true);
        b.title.setText(exerciseName);
        b.subtitle.setText("动作指导");
        b.retryButton.setOnClickListener(v -> load(context, dialog, b, exerciseName));
        load(context, dialog, b, exerciseName);
        dialog.show();
    }

    private static void load(Context context, BottomSheetDialog dialog, SheetGuideBinding b, String name) {
        showState(b, "loading");
        ApiClient.get(context).exerciseGuide(name, false).enqueue(new Callback<Models.ExerciseGuide>() {
            @Override
            public void onResponse(@NonNull Call<Models.ExerciseGuide> call, @NonNull Response<Models.ExerciseGuide> resp) {
                if (!dialog.isShowing()) return;
                if (resp.isSuccessful() && resp.body() != null) {
                    render(context, b, resp.body());
                } else {
                    showState(b, "failed");
                }
            }

            @Override
            public void onFailure(@NonNull Call<Models.ExerciseGuide> call, @NonNull Throwable t) {
                if (!dialog.isShowing()) return;
                b.failedText.setText("连接服务器失败，检查网络后重试");
                showState(b, "failed");
            }
        });
    }

    private static void render(Context context, SheetGuideBinding b, Models.ExerciseGuide g) {
        showState(b, "content");
        if (!Format.isBlank(g.sourceName)) b.subtitle.setText("动作指导 · " + g.sourceName);

        boolean hasImages = g.images != null && g.images.size() >= 2;
        b.imagesRow.setVisibility(hasImages ? View.VISIBLE : View.GONE);
        b.noImageText.setVisibility(hasImages ? View.GONE : View.VISIBLE);
        if (hasImages) {
            bindImage(context, g.images.get(0), b.imageStart, g.name + " · 起始姿势");
            bindImage(context, g.images.get(1), b.imageEnd, g.name + " · 结束姿势");
        }
        b.sourceText.setText(Format.isBlank(g.imageNote) ? "" : g.imageNote);
        b.sourceText.setVisibility(Format.isBlank(g.imageNote) ? View.GONE : View.VISIBLE);

        int indent = (int) b.bodyText.getPaint().measureText("1.  ");
        SpannableStringBuilder sb = new SpannableStringBuilder();
        section(sb, "目标肌群", g.muscles);
        section(sb, "准备", g.setup);
        list(sb, "动作步骤", g.steps, true, indent);
        list(sb, "要点", g.keyPoints, false, indent);
        list(sb, "常见错误", g.mistakes, false, indent);
        section(sb, "呼吸", g.breathing);
        b.bodyText.setText(sb);
    }

    /** 点图片放大看 */
    private static void bindImage(Context context, String path, ImageView view, String title) {
        ImageLoader.load(context, path, view);
        view.setOnClickListener(v -> {
            Bitmap bitmap = ImageLoader.cached(path);
            if (bitmap == null) return;
            ImageView large = new ImageView(context);
            large.setAdjustViewBounds(true);
            large.setImageBitmap(bitmap);
            int pad = (int) (16 * context.getResources().getDisplayMetrics().density);
            large.setPadding(pad, pad / 2, pad, 0);
            new MaterialAlertDialogBuilder(context).setTitle(title).setView(large).setPositiveButton("关闭", null).show();
        });
    }

    private static void heading(SpannableStringBuilder sb, String title) {
        if (sb.length() > 0) sb.append("\n\n");
        int start = sb.length();
        sb.append(title);
        sb.setSpan(new StyleSpan(Typeface.BOLD), start, sb.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        sb.setSpan(new RelativeSizeSpan(0.95f), start, sb.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
    }

    private static void section(SpannableStringBuilder sb, String title, String text) {
        if (Format.isBlank(text)) return;
        heading(sb, title);
        sb.append('\n').append(text);
    }

    private static void list(SpannableStringBuilder sb, String title, List<String> items, boolean numbered, int indent) {
        if (items == null || items.isEmpty()) return;
        heading(sb, title);
        for (int i = 0; i < items.size(); i++) {
            sb.append('\n');
            int start = sb.length();
            sb.append(numbered ? (i + 1) + ".  " : "•  ").append(items.get(i));
            sb.setSpan(new LeadingMarginSpan.Standard(0, indent), start, sb.length(), Spanned.SPAN_INCLUSIVE_EXCLUSIVE);
        }
    }

    private static void showState(SheetGuideBinding b, String state) {
        b.loadingBlock.setVisibility("loading".equals(state) ? View.VISIBLE : View.GONE);
        b.content.setVisibility("content".equals(state) ? View.VISIBLE : View.GONE);
        b.failedBlock.setVisibility("failed".equals(state) ? View.VISIBLE : View.GONE);
    }
}
