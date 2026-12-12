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
import androidx.appcompat.app.AlertDialog;
import androidx.lifecycle.Lifecycle;
import androidx.lifecycle.LifecycleOwner;
import androidx.lifecycle.LifecycleEventObserver;
import com.example.evolve.R;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Format;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.SheetGuideBinding;
import com.google.android.material.bottomsheet.BottomSheetBehavior;
import com.google.android.material.bottomsheet.BottomSheetDialog;
import com.google.android.material.dialog.MaterialAlertDialogBuilder;
import java.util.ArrayList;
import java.util.List;
import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;

/** Explicitly requested exercise guidance. Preview reads memory only; it never generates a guide. */
final class GuideSheet {
    private static final GuideCache CACHE = new GuideCache(24);
    private GuideSheet() {}

    static Handle show(Context context, String exerciseName) {
        return new Handle(context, exerciseName, false);
    }

    static Handle showRest(Context context, String exerciseName) {
        return new Handle(context, exerciseName, true);
    }

    static Bitmap cachedImage(Context context, String name) {
        Models.ExerciseGuide guide = CACHE.get(ApiClient.accountKey(context), name);
        if (guide == null || guide.images == null || guide.images.isEmpty()) return null;
        return ImageLoader.cached(context, guide.images.get(0));
    }

    static final class Handle {
        private final Context context;
        private final String account;
        private final String name;
        private final BottomSheetDialog dialog;
        private final SheetGuideBinding b;
        private final List<Call<?>> images = new ArrayList<>();
        private Call<Models.ExerciseGuide> request;
        private AlertDialog enlarged;
        private Runnable dismissed;
        private LifecycleOwner lifecycleOwner;
        private LifecycleEventObserver lifecycleObserver;

        Handle(Context owner, String exerciseName, boolean rest) {
            dialog = new BottomSheetDialog(owner);
            context = dialog.getContext();
            account = ApiClient.accountKey(owner);
            name = exerciseName;
            b = SheetGuideBinding.inflate(LayoutInflater.from(context));
            dialog.setContentView(b.getRoot());
            dialog.getBehavior().setState(BottomSheetBehavior.STATE_EXPANDED);
            dialog.getBehavior().setSkipCollapsed(true);
            b.title.setText(name);
            b.subtitle.setText("动作指导");
            b.restTime.setVisibility(rest ? View.VISIBLE : View.GONE);
            b.closeButton.setOnClickListener(v -> dismiss());
            b.retryButton.setOnClickListener(v -> load());
            if (owner instanceof LifecycleOwner) {
                lifecycleOwner = (LifecycleOwner) owner;
                lifecycleObserver = (source, event) -> {
                    if (event == Lifecycle.Event.ON_STOP || event == Lifecycle.Event.ON_DESTROY) dismiss();
                };
            }
            dialog.setOnDismissListener(d -> {
                if (lifecycleOwner != null) lifecycleOwner.getLifecycle().removeObserver(lifecycleObserver);
                if (request != null) request.cancel();
                for (Call<?> image : images) image.cancel();
                images.clear();
                b.imageStart.setTag(null);
                b.imageEnd.setTag(null);
                if (enlarged != null) { enlarged.dismiss(); enlarged = null; }
                if (dismissed != null) dismissed.run();
            });
            dialog.show();
            if (lifecycleOwner != null) lifecycleOwner.getLifecycle().addObserver(lifecycleObserver);
            Models.ExerciseGuide cached = CACHE.get(account, name);
            if (cached != null) render(cached); else load();
        }

        void onDismiss(Runnable callback) { dismissed = callback; }
        boolean isShowing() { return dialog.isShowing(); }
        void dismiss() { dialog.dismiss(); }
        void restTime(String remaining) {
            String text = context.getString(R.string.guide_rest_remaining, remaining);
            if (!text.contentEquals(b.restTime.getText())) b.restTime.setText(text);
        }

        private boolean active() {
            return dialog.isShowing() && ApiClient.isConfigured(context)
                    && account.equals(ApiClient.accountKey(context));
        }

        private void load() {
            if (request != null) request.cancel();
            showState(b, "loading");
            b.failedText.setText("暂时查不到这个动作");
            request = ApiClient.get(context).exerciseGuide(name, false);
            request.enqueue(new Callback<Models.ExerciseGuide>() {
                @Override public void onResponse(@NonNull Call<Models.ExerciseGuide> call,
                        @NonNull Response<Models.ExerciseGuide> response) {
                    if (call != request || call.isCanceled() || !active()) return;
                    Models.ExerciseGuide guide = response.body();
                    if (response.isSuccessful() && guide != null) {
                        CACHE.put(account, name, guide);
                        render(guide);
                    } else showState(b, "failed");
                }
                @Override public void onFailure(@NonNull Call<Models.ExerciseGuide> call, @NonNull Throwable error) {
                    if (call != request || call.isCanceled() || !active()) return;
                    b.failedText.setText("连接服务器失败，检查网络后重试");
                    showState(b, "failed");
                }
            });
        }

        private void render(Models.ExerciseGuide g) {
            showState(b, "content");
            if (!Format.isBlank(g.sourceName)) b.subtitle.setText("动作指导 · " + g.sourceName);
            boolean hasImages = g.images != null && g.images.size() >= 2;
            b.imagesRow.setVisibility(hasImages ? View.VISIBLE : View.GONE);
            b.noImageText.setVisibility(hasImages ? View.GONE : View.VISIBLE);
            if (hasImages) {
                bindImage(g.images.get(0), b.imageStart, name + " · 起始姿势");
                bindImage(g.images.get(1), b.imageEnd, name + " · 结束姿势");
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

        private void bindImage(String path, ImageView view, String title) {
            Call<?> image = ImageLoader.load(context, path, view);
            if (image != null) images.add(image);
            view.setOnClickListener(v -> {
                Bitmap bitmap = ImageLoader.cached(context, path);
                if (bitmap == null || !active()) return;
                if (enlarged != null) enlarged.dismiss();
                ImageView large = new ImageView(context);
                large.setAdjustViewBounds(true);
                large.setImageBitmap(bitmap);
                int pad = (int) (16 * context.getResources().getDisplayMetrics().density);
                large.setPadding(pad, pad / 2, pad, 0);
                enlarged = new MaterialAlertDialogBuilder(context).setTitle(title).setView(large)
                        .setPositiveButton(R.string.guide_close, null).show();
            });
        }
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
