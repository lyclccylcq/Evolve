package com.example.evolve.ui;

import android.content.Intent;
import android.content.res.ColorStateList;
import android.net.Uri;
import android.os.Bundle;
import android.text.Editable;
import android.text.TextWatcher;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.appcompat.app.AlertDialog;
import androidx.core.content.ContextCompat;
import androidx.fragment.app.Fragment;
import androidx.recyclerview.widget.LinearLayoutManager;

import com.example.evolve.R;
import com.example.evolve.data.Api;
import com.example.evolve.data.ApiCallback;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Format;
import com.example.evolve.data.Models;
import com.example.evolve.data.Prefs;
import com.example.evolve.databinding.FragmentProfileBinding;
import com.example.evolve.databinding.ItemDetailRowBinding;
import com.example.evolve.databinding.ItemMenuRowBinding;
import com.example.evolve.databinding.ViewStatBinding;
import com.google.android.material.dialog.MaterialAlertDialogBuilder;
import com.google.android.material.divider.MaterialDividerItemDecoration;
import com.google.android.material.textfield.TextInputEditText;
import com.google.android.material.textfield.TextInputLayout;

import java.util.HashMap;
import java.util.List;
import java.util.Map;

/** 我的：身体数据、力量数据、服务器设置、数据管理。 */
public class ProfileFragment extends Fragment {
    /** 资料里显示的字段：key、名称、单位 */
    private static final String[][] DETAILS = {
            {"goal", "目标", ""},
            {"experience", "训练经验", ""},
            {"days_per_week", "每周训练", "天"},
            {"session_minutes", "每次时长", "分钟"},
            {"equipment", "可用器械", ""},
            {"injuries", "伤病 / 限制", ""},
            {"notes", "备注", ""},
    };

    /** 数据管理：标题、说明、删除范围 */
    private static final String[][] RESETS = {
            {"删除所有训练记录", "每一组的记录和训练中的对话", "sessions"},
            {"删除所有饮食记录", "所有已记录的餐食", "meals"},
            {"清空所有对话", "教练和训练中的聊天记录", "chat"},
            {"删除训练规划和饮食计划", "之后可以让教练重新制定", "plans"},
            {"删除手动录入的力量数据", "训练记录估算的部分会保留", "lifts"},
            {"删除身体资料", "身高、体重、目标等资料和体重记录", "profile"},
            {"全部重置", "删除以上所有数据，回到刚安装时的状态", "all"},
    };

    private FragmentProfileBinding b;
    private LiftAdapter liftAdapter;
    private Map<String, String> profile = new HashMap<>();

    @Override
    public View onCreateView(@NonNull LayoutInflater inflater, ViewGroup container, Bundle savedInstanceState) {
        b = FragmentProfileBinding.inflate(inflater, container, false);
        return b.getRoot();
    }

    @Override
    public void onViewCreated(@NonNull View view, @Nullable Bundle savedInstanceState) {
        b.statHeight.label.setText("身高");
        b.statWeight.label.setText("体重");
        b.statAge.label.setText("年龄");
        b.statSex.label.setText("性别");

        liftAdapter = new LiftAdapter(lift -> LiftSheet.show(requireContext(), lift, liftCallback()));
        b.liftList.setLayoutManager(new LinearLayoutManager(requireContext()));
        b.liftList.setAdapter(liftAdapter);
        b.liftList.addItemDecoration(divider());

        b.editProfileButton.setOnClickListener(v -> ProfileSheet.show(requireContext(), profile, this::saveProfile));
        b.addLiftButton.setOnClickListener(v -> LiftSheet.show(requireContext(), null, liftCallback()));
        b.swipe.setOnRefreshListener(this::refresh);
        buildDataRows();
    }

    @Override
    public void onResume() {
        super.onResume();
        buildSettingsRows();
        if (!isHidden()) refresh();
    }

    @Override
    public void onHiddenChanged(boolean hidden) {
        if (!hidden && b != null) refresh();
    }

    @Override
    public void onDestroyView() {
        b = null;
        super.onDestroyView();
    }

    private Api api() {
        return ApiClient.get(requireContext());
    }

    private void refresh() {
        if (!ApiClient.isConfigured(requireContext())) return;
        b.swipe.setRefreshing(true);
        api().profile().enqueue(new ApiCallback<Map<String, String>>(this) {
            @Override
            public void onFinally() {
                b.swipe.setRefreshing(false);
            }

            @Override
            public void onSuccess(Map<String, String> body) {
                profile = body == null ? new HashMap<>() : body;
                renderProfile();
            }
        });
        api().lifts().enqueue(new ApiCallback<List<Models.Lift>>(this) {
            @Override
            public void onSuccess(List<Models.Lift> lifts) {
                renderLifts(lifts);
            }
        });
    }

    // ---------- 身体数据 ----------

    /** AI 记下的资料可能带单位（"72kg"），显示和编辑时只取数字 */
    static String numberPart(String value) {
        String digits = value.replaceAll("[^0-9.]", "");
        return digits.isEmpty() ? value : digits;
    }

    private void stat(ViewStatBinding stat, String key, String unit) {
        String value = profile.get(key);
        stat.value.setText(Format.isBlank(value) ? "—" : Spans.withUnit(numberPart(value), unit));
    }

    private void renderProfile() {
        stat(b.statHeight, "height_cm", "cm");
        stat(b.statWeight, "weight_kg", "kg");
        stat(b.statAge, "age", "岁");
        String sex = profile.get("sex");
        b.statSex.value.setText(Format.isBlank(sex) ? "—" : sex);

        b.detailContainer.removeAllViews();
        LayoutInflater inflater = getLayoutInflater();
        boolean any = false;
        for (String[] d : DETAILS) {
            String value = profile.get(d[0]);
            if (Format.isBlank(value)) continue;
            any = true;
            ItemDetailRowBinding row = ItemDetailRowBinding.inflate(inflater, b.detailContainer, true);
            row.label.setText(d[1]);
            row.value.setText(d[2].isEmpty() ? value : numberPart(value) + " " + d[2]);
        }
        if (!any) {
            ItemDetailRowBinding row = ItemDetailRowBinding.inflate(inflater, b.detailContainer, true);
            row.label.setVisibility(View.GONE);
            row.value.setGravity(android.view.Gravity.START);
            row.value.setTextColor(ContextCompat.getColor(requireContext(), R.color.ink2));
            row.value.setText("还没有填写训练目标和背景。点「编辑资料」填写，或者直接告诉教练。");
        }
    }

    private void saveProfile(Map<String, String> patch) {
        api().updateProfile(patch).enqueue(new ApiCallback<Map<String, String>>(this) {
            @Override
            public void onSuccess(Map<String, String> body) {
                profile = body == null ? new HashMap<>() : body;
                renderProfile();
                Toast.makeText(requireContext(), "已保存", Toast.LENGTH_SHORT).show();
            }
        });
    }

    // ---------- 力量数据 ----------

    private void renderLifts(List<Models.Lift> lifts) {
        liftAdapter.submit(lifts);
        b.liftsEmpty.setVisibility(lifts.isEmpty() ? View.VISIBLE : View.GONE);
    }

    private LiftSheet.Callback liftCallback() {
        return new LiftSheet.Callback() {
            @Override
            public void onSave(String exercise, double oneRm) {
                api().setLift(new Models.LiftRequest(exercise, oneRm, "")).enqueue(liftsCallback());
            }

            @Override
            public void onDelete(String exercise) {
                api().deleteLift(exercise).enqueue(liftsCallback());
            }
        };
    }

    private ApiCallback<List<Models.Lift>> liftsCallback() {
        return new ApiCallback<List<Models.Lift>>(this) {
            @Override
            public void onSuccess(List<Models.Lift> lifts) {
                renderLifts(lifts);
            }
        };
    }

    private MaterialDividerItemDecoration divider() {
        MaterialDividerItemDecoration d = new MaterialDividerItemDecoration(requireContext(), LinearLayoutManager.VERTICAL);
        int inset = (int) (18 * getResources().getDisplayMetrics().density);
        d.setDividerColor(ContextCompat.getColor(requireContext(), R.color.line));
        d.setDividerInsetStart(inset);
        d.setDividerInsetEnd(inset);
        d.setLastItemDecorated(false);
        return d;
    }

    // ---------- 设置 ----------

    private void buildSettingsRows() {
        b.settingsContainer.removeAllViews();
        String url = Prefs.serverUrl(requireContext());
        String host = Format.isBlank(url) ? "未设置" : Uri.parse(url).getHost();
        ItemMenuRowBinding server = menuRow(b.settingsContainer, "服务器", host == null ? url : host);
        server.getRoot().setOnClickListener(v -> startActivity(new Intent(requireContext(), SettingsActivity.class)));
        addRowDivider(b.settingsContainer);
        ItemMenuRowBinding version = menuRow(b.settingsContainer, "版本", appVersion());
        version.chevron.setVisibility(View.GONE);
        version.getRoot().setClickable(false);
        version.getRoot().setBackground(null);
    }

    private String appVersion() {
        try {
            return requireContext().getPackageManager()
                    .getPackageInfo(requireContext().getPackageName(), 0).versionName;
        } catch (Exception e) {
            return "";
        }
    }

    // ---------- 数据管理 ----------

    private void buildDataRows() {
        for (int i = 0; i < RESETS.length; i++) {
            String[] r = RESETS[i];
            if (i > 0) addRowDivider(b.dataContainer);
            ItemMenuRowBinding row = menuRow(b.dataContainer, r[0], r[1]);
            if (r[2].equals("all")) row.title.setTextColor(ContextCompat.getColor(requireContext(), R.color.accent));
            row.getRoot().setOnClickListener(v -> confirmReset(r[0], r[1], r[2]));
        }
    }

    private void confirmReset(String title, String detail, String scope) {
        boolean all = scope.equals("all");
        MaterialAlertDialogBuilder builder = new MaterialAlertDialogBuilder(requireContext())
                .setTitle(title + "？")
                .setMessage(detail + "。删除后无法恢复。" + (all ? "\n\n请输入「删除」确认。" : ""))
                .setNegativeButton("取消", null)
                .setPositiveButton("删除", (d, which) -> reset(title, scope));

        TextInputEditText confirm = null;
        if (all) {
            TextInputLayout layout = new TextInputLayout(requireContext());
            confirm = new TextInputEditText(layout.getContext());
            layout.addView(confirm);
            int pad = (int) (24 * getResources().getDisplayMetrics().density);
            FrameLayout wrap = new FrameLayout(requireContext());
            wrap.setPadding(pad, 0, pad, 0);
            wrap.addView(layout);
            builder.setView(wrap);
        }
        AlertDialog dialog = builder.show();
        Button positive = dialog.getButton(AlertDialog.BUTTON_POSITIVE);
        int accent = ContextCompat.getColor(requireContext(), R.color.accent);
        positive.setTextColor(new ColorStateList(
                new int[][]{{-android.R.attr.state_enabled}, {}},
                new int[]{(accent & 0x00FFFFFF) | 0x59000000, accent}));
        if (confirm != null) {
            positive.setEnabled(false);
            confirm.addTextChangedListener(new TextWatcher() {
                @Override
                public void beforeTextChanged(CharSequence s, int start, int count, int after) {}

                @Override
                public void onTextChanged(CharSequence s, int start, int before, int count) {}

                @Override
                public void afterTextChanged(Editable s) {
                    positive.setEnabled("删除".contentEquals(s.toString().trim()));
                }
            });
        }
    }

    private void reset(String title, String scope) {
        api().resetData(scope).enqueue(new ApiCallback<Models.Ok>(this) {
            @Override
            public void onSuccess(Models.Ok body) {
                Toast.makeText(requireContext(), "已" + title.replace("全部重置", "全部重置完成"), Toast.LENGTH_SHORT).show();
                refresh();
            }
        });
    }

    // ---------- 通用 ----------

    private ItemMenuRowBinding menuRow(ViewGroup parent, String title, String subtitle) {
        ItemMenuRowBinding row = ItemMenuRowBinding.inflate(getLayoutInflater(), parent, true);
        row.title.setText(title);
        row.subtitle.setText(subtitle);
        row.subtitle.setVisibility(Format.isBlank(subtitle) ? View.GONE : View.VISIBLE);
        return row;
    }

    private void addRowDivider(ViewGroup parent) {
        View line = new View(requireContext());
        int inset = (int) (18 * getResources().getDisplayMetrics().density);
        ViewGroup.MarginLayoutParams lp = new ViewGroup.MarginLayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 1);
        lp.setMarginStart(inset);
        lp.setMarginEnd(inset);
        line.setLayoutParams(lp);
        line.setBackgroundColor(ContextCompat.getColor(requireContext(), R.color.line));
        parent.addView(line);
    }
}
