package com.example.evolve.ui;

import android.app.Application;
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

import com.google.android.material.dialog.MaterialAlertDialogBuilder;
import com.example.evolve.data.Models.TitleSeries;

import java.util.Collections;

import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;

/** 所有系列共用一个佩戴位。始终以服务器确认的称号为准。 */
public final class TitlesActivity extends AppCompatActivity {
    static final String SERIES = "title_series";
    private ActivityTitlesBinding b;
    private TitleState model;
    private final PixelAvatars avatars = new PixelAvatars();
    private String series;
    private String region;

    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        if (!ApiClient.isConfigured(this)) {
            AccountSession.openWelcome(this);
            return;
        }
        series = saved == null ? getIntent().getStringExtra(SERIES) : saved.getString(SERIES);
        if (series == null) series = "days";
        region = saved == null ? "back" : saved.getString("region", "back");
        model = new ViewModelProvider(this).get(TitleState.class);
        b = ActivityTitlesBinding.inflate(getLayoutInflater());
        setContentView(b.getRoot());
        InsetsUtil.apply(b.root, null);
        b.backButton.setOnClickListener(v -> finish());
        b.retry.setOnClickListener(v -> model.load());
        b.swipe.setOnRefreshListener(model::load);
        boolean byRegion = !("days".equals(series) || "weight".equals(series) || "bmi".equals(series));
        if (byRegion) region = series;
        b.categories.check(byRegion ? R.id.region_titles : "bmi".equals(series) ? R.id.bmi_titles
                : "weight".equals(series) ? R.id.weights : R.id.sign_ins);
        b.regions.check("core".equals(region) ? R.id.core_titles : "upper".equals(region) ? R.id.upper_titles
                : "lower".equals(region) ? R.id.lower_titles : R.id.back_titles);
        b.categories.setOnCheckedStateChangeListener((group, ids) -> {
            if (ids.isEmpty()) return;
            int id = ids.get(0);
            series = id == R.id.weights ? "weight" : id == R.id.bmi_titles ? "bmi"
                    : id == R.id.region_titles ? region : "days";
            render();
        });
        b.regions.setOnCheckedStateChangeListener((group, ids) -> {
            if (ids.isEmpty()) return;
            int id = ids.get(0);
            region = id == R.id.upper_titles ? "upper" : id == R.id.core_titles ? "core"
                    : id == R.id.lower_titles ? "lower" : "back";
            series = region;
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
        out.putString(SERIES, series);
        out.putString("region", region);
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
        Honor equipped = Honor.of(active.id);
        int ink = HonorArt.ink(b.activeTitle, equipped);
        b.equippedPanel.setBackground(HonorArt.tile(b.equippedPanel, ink, 18, .16f, .34f));
        b.activeTitle.setTextColor(ink);
        HonorArt.emblem(b.activeIcon, equipped, true);
        avatars.bind(b.equippedAvatar, PixelAvatars.index(data.avatarId));
        b.activeTitle.setText(active.name);
        TitleSeries activeGroup = data.series(data.activeSeries());
        String activeLabel = activeGroup != null ? activeGroup.name : active.isWeight() ? "重量" : "签到";
        b.mode.setText(model.saving ? "正在保存…" : "已佩戴  ·  " + activeLabel + "  ·  " + equipped.grade.label);

        boolean showWeight = "weight".equals(series) && hasWeights;
        TitleSeries extra = data.series(series);
        boolean bmi = extra != null && "bmi".equals(series);
        b.bmiTitles.setVisibility(data.series("bmi") == null ? View.GONE : View.VISIBLE);
        b.regionTitles.setVisibility(data.series("back") == null ? View.GONE : View.VISIBLE);
        b.regions.setVisibility(extra != null && !bmi ? View.VISIBLE : View.GONE);
        b.progress.setVisibility(bmi ? View.GONE : View.VISIBLE);
        TitleCatalog catalog = extra == null ? new TitleCatalog(data, showWeight) : new TitleCatalog(extra);
        b.metric.setText(catalog.metric);
        b.count.setText(catalog.count);
        b.progress.setProgress(catalog.progress);
        b.goal.setText(catalog.goal);
        b.rule.setText(extra != null ? extra.rule : showWeight ? "累计每组重量 × 次数，跳过拉伸和已取消的训练。"
                : "按累计签到天数解锁，断签不影响进度。");
        b.choices.removeAllViews();
        for (PersonalTitle title : catalog.titles) {
            ItemPersonalTitleBinding item = ItemPersonalTitleBinding.inflate(getLayoutInflater(), b.choices, true);
            boolean current = title == active;
            boolean unlocked = data.unlocked(title);
            boolean fallback = current && data.pinnedTitleId != null && !title.id.equals(data.pinnedTitleId);
            String action = fallback ? "固定" : current ? "佩戴中" : unlocked ? "佩戴" : bmi ? "不适用" : "未解锁";
            Honor honor = Honor.of(title.id);
            item.name.setText(title.name);
            item.condition.setText(honor.grade.label + " · " + TitleCatalog.condition(title));
            item.status.setText(action);
            HonorArt.emblem(item.icon, honor, unlocked);
            int tint = HonorArt.ink(item.name, honor);
            item.name.setTextColor(unlocked ? tint : color(R.color.ink3));
            item.status.setTextColor(color(unlocked ? R.color.ink : R.color.ink3));
            if (unlocked) item.status.setBackground(HonorArt.tile(item.status, tint, 9, .16f, .35f));
            View row = item.getRoot();
            row.setSelected(current);
            row.setBackground(HonorArt.tile(row, tint, 14, current ? .12f : 0, current ? .7f : 0));
            row.setContentDescription(title.name + "，" + item.condition.getText() + "，" + action);
            if (unlocked && (!current || fallback) && !model.saving) {
                row.setForeground(getDrawable(android.R.drawable.list_selector_background));
                row.setOnClickListener(v -> {
                    if (!bmi) {
                        model.equip(title.id);
                        return;
                    }
                    new MaterialAlertDialogBuilder(this)
                            .setTitle("佩戴「" + title.name + "」？")
                            .setMessage("其他人会在榜单看到这个称号，可能据此推测你的 BMI 区间。身高和体重不会公开。区间变化后不再适用的称号会自动摘下。")
                            .setNegativeButton("取消", null)
                            .setPositiveButton("确认佩戴", (dialog, which) -> model.equip(title.id)).show();
                });
            }
        }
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
