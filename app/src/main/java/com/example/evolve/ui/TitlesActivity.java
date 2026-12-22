package com.example.evolve.ui;

import android.app.Application;
import android.content.res.ColorStateList;
import android.os.Bundle;
import android.view.View;
import android.widget.Toast;

import androidx.appcompat.app.AppCompatActivity;
import androidx.core.content.ContextCompat;
import androidx.lifecycle.AndroidViewModel;
import androidx.lifecycle.MutableLiveData;
import androidx.lifecycle.ViewModelProvider;

import com.example.evolve.R;
import com.example.evolve.data.ApiCallback;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.LatestRequest;
import com.example.evolve.data.Models.Personal;
import com.example.evolve.data.Models.PersonalTitle;
import com.example.evolve.databinding.ActivityTitlesBinding;
import com.example.evolve.databinding.ItemPersonalTitleBinding;

import java.util.Collections;

import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;

/** 两个系列共用一个佩戴位。始终以服务器确认的称号为准。 */
public final class TitlesActivity extends AppCompatActivity {
    static final String SHOW_WEIGHT = "show_weight";
    private ActivityTitlesBinding b;
    private TitleState model;
    private boolean weight;

    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        if (!ApiClient.isConfigured(this)) {
            AccountSession.openWelcome(this);
            return;
        }
        weight = saved == null ? getIntent().getBooleanExtra(SHOW_WEIGHT, false) : saved.getBoolean(SHOW_WEIGHT);
        model = new ViewModelProvider(this).get(TitleState.class);
        b = ActivityTitlesBinding.inflate(getLayoutInflater());
        setContentView(b.getRoot());
        InsetsUtil.apply(b.root, null);
        b.backButton.setOnClickListener(v -> finish());
        b.retry.setOnClickListener(v -> model.load());
        b.swipe.setOnRefreshListener(model::load);
        b.categories.check(weight ? R.id.weights : R.id.sign_ins);
        b.categories.setOnCheckedStateChangeListener((group, ids) -> {
            if (ids.isEmpty()) return;
            weight = ids.get(0) == R.id.weights;
            render();
        });
        b.followWeight.setOnCheckedChangeListener((button, checked) -> {
            Personal data = model.data;
            if (data == null || data.autoWeight == checked || data.weightTitles.isEmpty()) return;
            model.equip(checked ? "auto_weight" : data.currentTitle().id);
        });
        model.updates.observe(this, ignored -> render());
    }

    @Override protected void onStart() {
        super.onStart();
        if (model == null) return;
        if (!model.sameAccount()) {
            finish();
            return;
        }
        model.load();
    }

    @Override protected void onStop() {
        if (model != null) model.read.cancel();
        super.onStop();
    }

    @Override protected void onSaveInstanceState(Bundle out) {
        out.putBoolean(SHOW_WEIGHT, weight);
        super.onSaveInstanceState(out);
    }

    private void render() {
        if (!model.sameAccount()) {
            finish();
            return;
        }
        Personal data = model.data;
        b.swipe.setEnabled(!model.saving);
        b.swipe.setRefreshing(model.loading);
        b.contentBlock.setVisibility(data == null ? View.GONE : View.VISIBLE);
        b.failed.setVisibility(model.error == null ? View.GONE : View.VISIBLE);
        b.errorText.setText(model.error);
        if (data == null) return;
        boolean hasWeights = !data.weightTitles.isEmpty();
        b.weightOptions.setVisibility(hasWeights ? View.VISIBLE : View.GONE);
        b.followWeight.setChecked(data.autoWeight);
        b.followWeight.setEnabled(!model.saving);
        b.modeHint.setText(TitleCatalog.modeHint(data));
        PersonalTitle active = data.currentTitle();
        if (model.confirmed) {
            model.confirmed = false;
            String message = data.autoWeight ? "已开启自动升级" : "已固定佩戴「" + active.name + "」";
            Toast.makeText(this, message, Toast.LENGTH_SHORT).show();
        }
        b.activeIcon.setImageResource(icon(active));
        b.activeTitle.setText(active.name);
        b.mode.setText(model.saving ? "正在保存…" : active.isWeight()
                ? "当前佩戴  ·  重量称号" : "当前佩戴  ·  签到称号");

        boolean showWeight = weight && hasWeights;
        TitleCatalog catalog = new TitleCatalog(data, showWeight);
        b.metric.setText(catalog.metric);
        b.count.setText(catalog.count);
        b.progress.setProgress(catalog.progress);
        b.goal.setText(catalog.goal);
        b.rule.setText(showWeight ? "累计每组重量 × 次数，跳过拉伸和已取消的训练。"
                : "按累计签到天数解锁，断签不影响进度。");
        b.choices.removeAllViews();
        for (PersonalTitle title : catalog.titles) {
            ItemPersonalTitleBinding item = ItemPersonalTitleBinding.inflate(getLayoutInflater(), b.choices, true);
            boolean current = title == active;
            boolean unlocked = data.unlocked(title);
            boolean fallback = current && data.pinnedTitleId != null && !title.id.equals(data.pinnedTitleId);
            String action = fallback ? "固定" : current ? "佩戴中" : unlocked ? "佩戴" : "未解锁";
            item.name.setText(title.name);
            item.condition.setText(TitleCatalog.condition(title));
            item.status.setText(action);
            item.icon.setImageResource(icon(title));
            int tint = color(unlocked ? R.color.accent : R.color.ink3);
            item.icon.setColorFilter(tint);
            item.status.setTextColor(tint);
            item.name.setTextColor(color(unlocked ? R.color.ink : R.color.ink3));
            View row = item.getRoot();
            row.setSelected(current);
            row.setBackgroundTintList(ColorStateList.valueOf(color(current ? R.color.accent_soft : R.color.card)));
            row.setContentDescription(title.name + "，" + item.condition.getText() + "，" + action);
            if (unlocked && (!current || fallback) && !model.saving) {
                row.setForeground(getDrawable(android.R.drawable.list_selector_background));
                row.setOnClickListener(v -> model.equip(title.id));
            }
        }
    }

    private int icon(PersonalTitle title) {
        return title.isWeight() ? R.drawable.ic_pixel_barbell : R.drawable.ic_pixel_crown;
    }

    private int color(int id) { return ContextCompat.getColor(this, id); }

    /** 旋转时保留进行中的保存。刷新可以取消，写入既不重发也不被之前的读取覆盖。 */
    public static final class TitleState extends AndroidViewModel {
        private final MutableLiveData<Void> updates = new MutableLiveData<>();
        private final LatestRequest read = new LatestRequest();
        private final String account;
        private boolean cleared;
        private boolean loading;
        private boolean saving;
        private boolean confirmed;
        private String error;
        private Personal data;

        public TitleState(Application app) {
            super(app);
            account = ApiClient.accountKey(app);
        }

        private boolean sameAccount() {
            return !cleared && ApiClient.isConfigured(getApplication())
                    && account.equals(ApiClient.accountKey(getApplication()));
        }

        private void load() {
            if (!sameAccount() || saving) return;
            error = null;
            loading = true;
            updates.setValue(null);
            read.enqueue(ApiClient.get(getApplication()).personal(), callback());
        }

        private void equip(String id) {
            if (!sameAccount() || saving || data == null) return;
            read.cancel();
            loading = false;
            saving = true;
            updates.setValue(null);
            ApiClient.get(getApplication()).equip(Collections.singletonMap("title_id", id)).enqueue(callback());
        }

        private Callback<Personal> callback() {
            return new Callback<Personal>() {
                @Override public void onResponse(Call<Personal> call, Response<Personal> response) {
                    if (!response.isSuccessful()) {
                        complete(null, ApiCallback.errorMessage(response));
                    } else if (response.body() == null || !response.body().isComplete()) {
                        complete(null, "未收到完整的称号资料，请重新加载");
                    } else {
                        complete(response.body(), null);
                    }
                }

                @Override public void onFailure(Call<Personal> call, Throwable cause) {
                    complete(null, saving ? "保存结果待确认，请重新加载查看" : "连接服务器失败，请稍后重试");
                }
            };
        }

        private void complete(Personal result, String message) {
            if (!sameAccount()) return;
            confirmed = saving && result != null;
            data = result;
            error = message;
            loading = saving = false;
            updates.setValue(null);
        }

        @Override protected void onCleared() {
            cleared = true;
            read.cancel();
        }
    }
}
