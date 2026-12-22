package com.example.evolve.ui;

import android.content.Intent;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.Gravity;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Toast;

import androidx.activity.OnBackPressedCallback;
import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.core.content.ContextCompat;
import androidx.fragment.app.Fragment;
import androidx.recyclerview.widget.GridLayoutManager;
import androidx.recyclerview.widget.LinearLayoutManager;

import com.example.evolve.R;
import com.example.evolve.data.Api;
import com.example.evolve.data.ApiCallback;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.LatestRequest;
import com.example.evolve.data.Format;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.FragmentProfileBinding;
import com.example.evolve.databinding.ItemDetailRowBinding;
import com.example.evolve.databinding.ViewStatBinding;
import com.google.android.material.chip.Chip;
import com.google.android.material.dialog.MaterialAlertDialogBuilder;
import com.google.android.material.divider.MaterialDividerItemDecoration;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** 个人主页与训练资料二级页面。引导可直接打开身体或器材。 */
public class ProfileFragment extends Fragment {
    /** 身体页里显示的文字资料：key、名称、单位 */
    private static final String[][] DETAILS = {
            {"goal", "补充目标", ""},
            {"experience", "训练经验", ""},
            {"days_per_week", "每周训练", "天"},
            {"session_minutes", "每次时长", "分钟"},
            {"injuries", "伤病 / 健康", ""},
            {"notes", "备注", ""},
    };
    private static final String KEY_SECTION = "section";

    private FragmentProfileBinding b;
    private PersonalHome home;
    private final OnBackPressedCallback back = new OnBackPressedCallback(false) {
        @Override public void handleOnBackPressed() { openPage(View.NO_ID); }
    };
    private final LatestRequest profileRead = new LatestRequest();
    private final LatestRequest strengthRead = new LatestRequest();
    private final LatestRequest equipmentRead = new LatestRequest();
    private StrengthAdapter strengthAdapter;
    private EquipmentAdapter equipmentAdapter;
    private Map<String, String> profile = new HashMap<>();
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable saveEquipment = this::saveEquipment;
    private boolean equipmentDirty;
    private boolean savingEquipment;
    private boolean savingNote;
    private boolean reviewing;
    private boolean reviewAfterSave;
    private boolean profileLoaded;
    private String account;

    @Override
    public View onCreateView(@NonNull LayoutInflater inflater, ViewGroup container, Bundle savedInstanceState) {
        b = FragmentProfileBinding.inflate(inflater, container, false);
        return b.getRoot();
    }

    @Override
    public void onViewCreated(@NonNull View view, @Nullable Bundle savedInstanceState) {
        account = ApiClient.accountKey(requireContext());
        home = new PersonalHome(this, b.home, b.swipe);
        b.home.settingsButton.setOnClickListener(v -> startActivity(new Intent(requireContext(), SettingsActivity.class)));
        b.home.planReviewButton.setOnClickListener(v -> startActivity(PlanReviewActivity.intent(requireContext(), 0)));
        b.home.bodyButton.setOnClickListener(v -> openPage(R.id.chip_body));
        b.home.strengthButton.setOnClickListener(v -> openPage(R.id.chip_strength));
        b.home.gearButton.setOnClickListener(v -> openPage(R.id.chip_gear));
        b.backButton.setOnClickListener(v -> openPage(View.NO_ID));
        requireActivity().getOnBackPressedDispatcher().addCallback(getViewLifecycleOwner(), back);
        b.swipe.setOnRefreshListener(this::refresh);
        b.sectionGroup.setOnCheckedStateChangeListener((group, ids) -> {
            if (!ids.isEmpty()) showSection(ids.get(0));
        });
        int initial = View.NO_ID;
        if (savedInstanceState != null) initial = savedInstanceState.getInt(KEY_SECTION, View.NO_ID);
        else if (getArguments() != null) {
            if (getArguments().getBoolean(MainActivity.EXTRA_EQUIPMENT)) initial = R.id.chip_gear;
            else if (getArguments().getBoolean(MainActivity.EXTRA_BODY)) initial = R.id.chip_body;
        }
        showPage(initial);

        // 身体
        b.statHeight.value.setTextSize(28);
        b.statWeight.value.setTextSize(28);
        label(b.statHeight, "身高");
        label(b.statWeight, "体重");
        label(b.statAge, "年龄");
        label(b.statSex, "性别");
        label(b.statBmi, "BMI");
        label(b.statBodyFat, "体脂率");
        label(b.statRestingHr, "静息心率");
        b.editProfileButton.setOnClickListener(v -> ProfileSheet.show(requireContext(), profile, this::saveProfile));
        b.goalButton.setOnClickListener(v -> startActivity(GoalsActivity.intent(requireContext())));

        // 力量
        strengthAdapter = new StrengthAdapter(item -> StrengthSheet.show(requireContext(), item, strengthCallback()));
        b.strengthList.setLayoutManager(new LinearLayoutManager(requireContext()));
        b.strengthList.setAdapter(strengthAdapter);
        b.strengthList.addItemDecoration(divider());
        b.addStrengthButton.setOnClickListener(v -> StrengthSheet.show(requireContext(), null, strengthCallback()));

        // 器材
        equipmentAdapter = new EquipmentAdapter(selected -> {
            renderGearSummary(selected.size());
            // 连续点选时合并成一次保存
            equipmentDirty = true;
            equipmentRead.cancel();
            updateVenueButton();
            handler.removeCallbacks(saveEquipment);
            handler.postDelayed(saveEquipment, 600);
        });
        GridLayoutManager grid = new GridLayoutManager(requireContext(), EquipmentAdapter.COLUMNS);
        grid.setSpanSizeLookup(equipmentAdapter.spanSizeLookup());
        b.gearList.setLayoutManager(grid);
        b.gearList.setAdapter(equipmentAdapter);
        updateVenueButton();
        b.venueReview.setOnClickListener(v -> {
            if (equipmentDirty) {
                saveEquipment();
                return;
            }
            String note = b.gearNoteInput.getText() == null ? "" : b.gearNoteInput.getText().toString().trim();
            if (!note.equals(profile.getOrDefault("equipment", ""))) {
                reviewAfterSave = true;
                b.gearNoteSave.performClick();
                return;
            }
            reviewing = true;
            updateVenueButton();
            api().requestCoachReview().enqueue(new ApiCallback<Models.CoachReviewState>(this) {
                @Override public void onFinally() {
                    reviewing = false;
                    updateVenueButton();
                }
                @Override public void onSuccess(Models.CoachReviewState state) {
                    if (state.latest != null && inDetails() && !isHidden() && !equipmentDirty && !savingEquipment)
                        startActivity(PlanReviewActivity.intent(requireContext(), state.latest.id));
                }
            });
        });
        b.gearNoteSave.setOnClickListener(v -> {
            Map<String, String> patch = new HashMap<>();
            patch.put("equipment", b.gearNoteInput.getText() == null ? "" : b.gearNoteInput.getText().toString().trim());
            saveProfile(patch);
        });
    }

    @Override
    public void onSaveInstanceState(@NonNull Bundle outState) {
        super.onSaveInstanceState(outState);
        if (b != null && inDetails()) outState.putInt(KEY_SECTION, b.sectionGroup.getCheckedChipId());
    }

    @Override
    public void onResume() {
        super.onResume();
        if (!isHidden()) refresh();
    }

    @Override
    public void onPause() {
        home.pause();
        super.onPause();
    }

    @Override
    public void onHiddenChanged(boolean hidden) {
        if (b == null) return;
        back.setEnabled(!hidden && inDetails());
        if (hidden) home.pause();
        else if (isResumed()) refresh();
        if (hidden && equipmentDirty) saveEquipment();
    }

    @Override
    public void onDestroyView() {
        home.pause();
        home = null;
        profileRead.cancel();
        strengthRead.cancel();
        equipmentRead.cancel();
        // 离开页面前把还没保存的器材选择存掉
        handler.removeCallbacks(saveEquipment);
        if (equipmentDirty && account.equals(ApiClient.accountKey(requireContext()))) saveEquipment();
        savingEquipment = savingNote = reviewing = reviewAfterSave = profileLoaded = false;
        b = null;
        super.onDestroyView();
    }

    private Api api() {
        return ApiClient.get(requireContext());
    }

    private boolean inDetails() {
        return b.details.getVisibility() == View.VISIBLE;
    }

    private void openPage(int section) {
        if (inDetails()) {
            if (equipmentDirty) saveEquipment();
            reviewAfterSave = false;
            stopProfileRead();
        } else {
            home.pause();
        }
        showPage(section);
        b.scroll.scrollTo(0, 0);
        refresh();
    }

    private void showPage(int section) {
        boolean details = section != View.NO_ID;
        b.home.getRoot().setVisibility(details ? View.GONE : View.VISIBLE);
        b.details.setVisibility(details ? View.VISIBLE : View.GONE);
        back.setEnabled(details && !isHidden());
        if (details) b.sectionGroup.check(section);
    }

    private void showSection(int chipId) {
        b.bodySection.setVisibility(chipId == R.id.chip_body ? View.VISIBLE : View.GONE);
        b.strengthSection.setVisibility(chipId == R.id.chip_strength ? View.VISIBLE : View.GONE);
        b.gearSection.setVisibility(chipId == R.id.chip_gear ? View.VISIBLE : View.GONE);
    }

    private void refresh() {
        if (!ApiClient.isConfigured(requireContext()) || !account.equals(ApiClient.accountKey(requireContext()))) return;
        if (!inDetails()) {
            home.refresh();
            return;
        }
        b.swipe.setRefreshing(true);
        profileRead.enqueue(api().profile(), new ApiCallback<Map<String, String>>(this) {
            @Override
            public void onFinally() {
                b.swipe.setRefreshing(false);
            }

            @Override
            public void onSuccess(Map<String, String> body) {
                if (savingNote) return;
                profileLoaded = true;
                updateVenueButton();
                profile = body == null ? new HashMap<>() : body;
                renderProfile();
            }
        });
        strengthRead.enqueue(api().strength(), strengthListCallback());
        if (savingEquipment || equipmentDirty) return;
        equipmentRead.enqueue(api().equipment(), new ApiCallback<Models.Equipment>(this) {
            @Override
            public void onSuccess(Models.Equipment equipment) {
                renderEquipment(equipment);
            }
        });
    }

    // ---------- 身体 ----------

    private static final Pattern NUMBER_OR_RANGE =
            Pattern.compile("\\d+(?:\\.\\d+)?(?:\\s*[-~–—至到]\\s*\\d+(?:\\.\\d+)?)?");

    /** AI 记下的资料可能带单位或是范围（"72kg"、"4-5天"），显示和编辑时取出数字或范围 */
    static String numberPart(String value) {
        if (value == null) return "";
        Matcher m = NUMBER_OR_RANGE.matcher(value);
        return m.find() ? m.group().replaceAll("\\s*[~–—至到]\\s*|\\s*-\\s*", "-") : value;
    }

    private static void label(ViewStatBinding stat, String text) {
        stat.label.setText(text);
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
        stat(b.statBodyFat, "body_fat_pct", "%");
        stat(b.statRestingHr, "resting_hr", "bpm");
        b.statBmi.value.setText(bmi());
        b.goalButton.setText(profile.containsKey("plan_mode") ? "查看计划目标与周期" : "设置计划目标与周期");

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
            row.value.setGravity(Gravity.START);
            row.value.setTextColor(ContextCompat.getColor(requireContext(), R.color.ink2));
            row.value.setText("在下方编辑基本信息或设置计划目标。");
        }

        String note = profile.get("equipment");
        if (b.gearNoteInput.getText() == null || !b.gearNoteInput.hasFocus()) {
            b.gearNoteInput.setText(note == null ? "" : note);
        }
    }

    private String bmi() {
        try {
            double h = Double.parseDouble(numberPart(profile.get("height_cm"))) / 100;
            double w = Double.parseDouble(numberPart(profile.get("weight_kg")));
            return h > 0 ? Format.num(Math.round(w / (h * h) * 10) / 10.0) : "—";
        } catch (Exception e) {
            return "—";
        }
    }

    private void stopProfileRead() {
        profileRead.cancel();
        if (inDetails()) b.swipe.setRefreshing(false);
    }

    private void saveProfile(Map<String, String> patch) {
        stopProfileRead();
        boolean venue = patch.containsKey("equipment");
        if (venue) {
            savingNote = true;
            updateVenueButton();
        }
        api().updateProfile(patch).enqueue(new ApiCallback<Map<String, String>>(this) {
            @Override public void onFinally() {
                if (venue) {
                    savingNote = false;
                    updateVenueButton();
                }
            }
            @Override
            public void onSuccess(Map<String, String> body) {
                stopProfileRead();
                profileLoaded = true;
                updateVenueButton();
                profile = body == null ? new HashMap<>() : body;
                renderProfile();
                if (!venue && !isHidden() && isResumed() && !profile.containsKey("plan_mode")
                        && profile.containsKey("age") && profile.containsKey("height_cm") && profile.containsKey("weight_kg")) {
                    new MaterialAlertDialogBuilder(requireContext()).setTitle("接下来，设定训练目标")
                            .setMessage("资料已保存。选好减脂或力量目标及周期后，教练会结合你的资料制定或复核周计划。")
                            .setPositiveButton("设置目标", (dialog, which) -> startActivity(GoalsActivity.intent(requireContext())))
                            .setNegativeButton("稍后再说", null).show();
                    return;
                }
                if (venue && reviewAfterSave) {
                    reviewAfterSave = false;
                    if (!isHidden() && isResumed()) b.venueReview.performClick();
                    return;
                }
                Toast.makeText(requireContext(), venue ? "场地已保存，可以查看周计划建议了" : "已保存", Toast.LENGTH_SHORT).show();
            }
            @Override public void onError(String error) {
                if (venue) reviewAfterSave = false;
                super.onError(error);
            }
        });
    }

    // ---------- 力量 ----------

    private ApiCallback<List<Models.Strength>> strengthListCallback() {
        return new ApiCallback<List<Models.Strength>>(this) {
            @Override
            public void onSuccess(List<Models.Strength> list) {
                // 同一回调用在保存和删除之后，稍晚到达的旧列表不能覆盖已确认的结果。
                strengthRead.cancel();
                strengthAdapter.submit(list);
                b.strengthEmpty.setVisibility(list.isEmpty() ? View.VISIBLE : View.GONE);
            }
        };
    }

    private StrengthSheet.Callback strengthCallback() {
        return new StrengthSheet.Callback() {
            @Override
            public void onSave(String exercise, double weight, int reps) {
                api().setStrength(new Models.StrengthRequest(exercise, weight, reps)).enqueue(strengthListCallback());
            }

            @Override
            public void onDelete(String exercise) {
                api().deleteStrength(exercise).enqueue(strengthListCallback());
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

    // ---------- 器材 ----------

    private void renderEquipment(Models.Equipment equipment) {
        equipmentAdapter.submit(equipment);
        renderGearSummary(equipment.selected.size());

        b.presetGroup.removeAllViews();
        for (Models.EquipmentPreset preset : equipment.presets) {
            b.presetGroup.addView(presetChip(preset.name, preset.ids));
        }
        b.presetGroup.addView(presetChip("清空", Collections.emptyList()));
    }

    private Chip presetChip(String name, List<String> ids) {
        Chip chip = new Chip(requireContext());
        chip.setText(name);
        chip.setOnClickListener(v -> equipmentAdapter.setSelected(new ArrayList<>(ids)));
        return chip;
    }

    private void renderGearSummary(int count) {
        b.gearSummary.setText(count == 0
                ? "选择你能用到的器材，教练只会安排这些器材能做的动作。也可以用下面的快速选择。"
                : "已选 " + count + " 种器材。点卡片选择或取消，会自动保存。");
    }

    private void updateVenueButton() {
        if (b == null) return;
        b.venueReview.setEnabled(profileLoaded && !savingEquipment && !savingNote && !reviewing);
        b.gearNoteSave.setEnabled(profileLoaded && !savingNote);
        b.gearNoteInput.setEnabled(profileLoaded && !savingNote);
        b.venueReview.setText(savingEquipment || savingNote ? "正在保存…" : equipmentDirty ? "保存当前器材"
                : reviewing ? "正在检查…" : "按现在的器材重看周计划");
    }

    private void saveEquipment() {
        handler.removeCallbacks(saveEquipment);
        if (!isAdded() || savingEquipment || !equipmentDirty) return;
        equipmentDirty = false;
        if (!account.equals(ApiClient.accountKey(requireContext()))) return;
        savingEquipment = true;
        updateVenueButton();
        api().setEquipment(new Models.EquipmentRequest(new ArrayList<>(equipmentAdapter.selected())))
                .enqueue(new ApiCallback<Models.Equipment>(this) {
                    @Override public void onFinally() {
                        savingEquipment = false;
                        updateVenueButton();
                    }
                    @Override
                    public void onSuccess(Models.Equipment body) {
                        if (equipmentDirty) saveEquipment();
                    }
                    @Override public void onError(String error) {
                        equipmentDirty = true;
                        updateVenueButton();
                        super.onError(error);
                    }
                });
    }
}
