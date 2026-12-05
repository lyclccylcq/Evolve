package com.example.evolve.ui;

import android.app.DatePickerDialog;
import android.content.ActivityNotFoundException;
import android.content.Context;
import android.content.Intent;
import android.content.res.Configuration;
import android.os.Bundle;
import android.text.Editable;
import android.text.TextWatcher;
import android.view.View;
import android.widget.EditText;
import android.widget.Toast;

import androidx.activity.OnBackPressedCallback;
import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import androidx.appcompat.app.AlertDialog;
import androidx.appcompat.app.AppCompatActivity;
import androidx.core.content.FileProvider;
import androidx.core.view.WindowCompat;
import androidx.lifecycle.ViewModelProvider;

import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Format;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.ActivityMealPhotoBinding;
import com.example.evolve.databinding.DialogEstimatedFoodBinding;
import com.example.evolve.databinding.ItemEstimatedFoodBinding;
import com.google.android.material.chip.Chip;
import com.google.android.material.dialog.MaterialAlertDialogBuilder;

import java.io.File;
import java.io.IOException;
import java.util.Calendar;
import java.util.Collections;
import java.util.Locale;

/** A review screen: taking or estimating a photo never records a meal. */
public class MealPhotoActivity extends AppCompatActivity {
    static final String EXTRA_DATE = "date";
    private ActivityMealPhotoBinding b;
    private MealPhotoViewModel model;
    private boolean rendering;
    private int shownEstimate;
    private DialogEstimatedFoodBinding editor;
    private AlertDialog editorDialog;
    private int editingIndex;
    private final ActivityResultLauncher<android.net.Uri> camera = registerForActivityResult(
            new ActivityResultContracts.TakePicture(), success -> model.captured(success));
    private final ActivityResultLauncher<String> gallery = registerForActivityResult(
            new ActivityResultContracts.GetContent(), uri -> model.selected(uri));

    public static Intent intent(Context context, String day) {
        return new Intent(context, MealPhotoActivity.class).putExtra(EXTRA_DATE, day);
    }

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        if (!ApiClient.isConfigured(this)) { AccountSession.openWelcome(this); return; }
        b = ActivityMealPhotoBinding.inflate(getLayoutInflater());
        setContentView(b.getRoot()); InsetsUtil.apply(b.root, null);
        boolean light = (getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK) != Configuration.UI_MODE_NIGHT_YES;
        WindowCompat.getInsetsController(getWindow(), getWindow().getDecorView()).setAppearanceLightStatusBars(light);
        WindowCompat.getInsetsController(getWindow(), getWindow().getDecorView()).setAppearanceLightNavigationBars(light);
        model = new ViewModelProvider(this).get(MealPhotoViewModel.class);
        String day = getIntent().getStringExtra(EXTRA_DATE);
        model.initialize(MealEstimate.validDate(day) ? day : Format.isoDate(Calendar.getInstance()));
        shownEstimate = state == null ? model.estimateRevision() : state.getInt("shown_estimate_revision", model.estimateRevision());
        b.backButton.setOnClickListener(v -> leave());
        getOnBackPressedDispatcher().addCallback(this, new OnBackPressedCallback(true) {
            @Override public void handleOnBackPressed() { leave(); }
        });
        b.takePhoto.setOnClickListener(v -> takePhoto());
        b.choosePhoto.setOnClickListener(v -> {
            if (!model.beginGallery()) return;
            try { gallery.launch("image/*"); }
            catch (ActivityNotFoundException | SecurityException error) { model.selected(null); model.notifyUser("无法打开相册，请尝试拍照"); }
        });
        b.removePhoto.setOnClickListener(v -> model.removePhoto());
        b.mealPhotoNote.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence s, int start, int count, int after) {}
            @Override public void onTextChanged(CharSequence s, int start, int before, int count) {}
            @Override public void afterTextChanged(Editable text) { if (!rendering) model.setNote(text.toString()); }
        });
        b.estimateButton.setOnClickListener(v -> {
            if (model.foods().isEmpty()) model.estimate();
            else new MaterialAlertDialogBuilder(this).setTitle("重新估算？")
                    .setMessage("新的估算会替换当前候选和编辑内容。")
                    .setNegativeButton("取消", null).setPositiveButton("重新估算", (d, w) -> model.estimate()).show();
        });
        b.addFood.setOnClickListener(v -> editFood(-1, null));
        b.mealDate.setOnClickListener(v -> chooseDate());
        b.mealPhotoType.setOnCheckedStateChangeListener((group, ids) -> {
            if (rendering || ids.isEmpty()) return;
            Chip chip = group.findViewById(ids.get(0));
            if (chip != null) model.setMeal(chip.getText().toString());
        });
        b.confirmMeal.setOnClickListener(v -> model.confirm());
        model.updates().observe(this, ignored -> render());
        if (state != null && state.getBundle("food_editor") != null && model.editable()) {
            Bundle restored = state.getBundle("food_editor");
            int index = restored.getInt("index", -1);
            if (index < model.foods().size()) editFood(index, restored);
        }
    }

    @Override protected void onResume() {
        super.onResume();
        if (model != null && !model.validAccount()) { model.discard(); AccountSession.openWelcome(this); }
    }

    private void takePhoto() {
        try {
            File file = model.beginCapture();
            if (file != null) camera.launch(FileProvider.getUriForFile(this, getPackageName() + ".updates", file));
        } catch (ActivityNotFoundException error) { model.captured(false); model.notifyUser("没有可用的相机，可从相册选择照片"); }
        catch (IOException | SecurityException | IllegalArgumentException error) { model.captured(false); model.notifyUser("无法打开相机，请重试或从相册选择"); }
    }

    private void render() {
        if (isFinishing() || !model.validAccount()) return;
        if (model.complete()) { Toast.makeText(this, "这一餐已保存", Toast.LENGTH_SHORT).show(); setResult(RESULT_OK, new Intent().putExtra(EXTRA_DATE, model.date())); finish(); return; }
        rendering = true;
        try {
            boolean editable = model.editable();
            b.takePhoto.setEnabled(editable); b.choosePhoto.setEnabled(editable); b.removePhoto.setEnabled(editable);
            b.takePhoto.setText(model.hasPhoto() ? "重拍" : "拍照");
            b.photoPanel.setVisibility(model.hasPhoto() ? View.VISIBLE : View.GONE);
            b.photoPreview.setImageBitmap(model.preview());
            b.mealPhotoNote.setEnabled(editable);
            if (!b.mealPhotoNote.getText().toString().equals(model.note())) b.mealPhotoNote.setText(model.note());
            b.estimateButton.setEnabled(editable && model.hasPhoto());
            b.estimateButton.setText(model.foods().isEmpty() ? "估算营养" : "重新估算营养");
            b.photoProgress.setVisibility(model.busy() ? View.VISIBLE : View.GONE);
            b.estimateNotes.setText(model.notes());
            b.mealDate.setText("记录日期：" + model.date()); b.mealDate.setEnabled(editable);
            for (int i = 0; i < b.mealPhotoType.getChildCount(); i++) {
                Chip chip = (Chip) b.mealPhotoType.getChildAt(i);
                chip.setChecked(chip.getText().toString().equals(model.meal())); chip.setEnabled(editable);
            }
            b.foodsContainer.removeAllViews();
            for (int i = 0; i < model.foods().size(); i++) {
                int index = i; Models.FoodEstimate food = model.foods().get(i);
                ItemEstimatedFoodBinding row = ItemEstimatedFoodBinding.inflate(getLayoutInflater(), b.foodsContainer, true);
                row.foodName.setText(food.name);
                Models.Totals portion = MealEstimate.totals(Collections.singletonList(food));
                row.foodPortion.setText(MealEstimate.number(food.grams) + " g · 约 " + MealEstimate.number(portion.calories) + " kcal");
                row.foodNutrients.setText(macros(portion));
                row.editFood.setEnabled(editable); row.removeFood.setEnabled(editable);
                row.editFood.setContentDescription("编辑" + food.name); row.removeFood.setContentDescription("移除" + food.name);
                row.editFood.setOnClickListener(v -> editFood(index, null));
                row.removeFood.setOnClickListener(v -> model.removeFood(index));
            }
            b.foodsEmpty.setVisibility(model.foods().isEmpty() ? View.VISIBLE : View.GONE);
            b.addFood.setEnabled(editable && model.foods().size() < 12);
            Models.Totals totals = MealEstimate.totals(model.foods());
            b.estimatedCalories.setText("约 " + MealEstimate.number(totals.calories) + " kcal");
            b.estimatedMacros.setText(macros(totals));
            b.mealPhotoStatus.setText(model.status());
            b.mealPhotoStatus.setVisibility(model.status().isEmpty() ? View.GONE : View.VISIBLE);
            b.confirmMeal.setEnabled(!model.busy() && (model.uncertain() || !model.foods().isEmpty()));
            b.confirmMeal.setText(model.busy() && model.uncertain() ? "正在保存…" : model.uncertain() ? "重试并核对保存" : "确认保存这一餐");
            if (model.estimateRevision() != shownEstimate) {
                shownEstimate = model.estimateRevision();
                b.scroll.post(() -> b.scroll.smoothScrollTo(0, b.foodCandidatesLabel.getTop()));
            }
        } finally { rendering = false; }
    }

    private static String macros(Models.Totals totals) {
        return "蛋白质 " + MealEstimate.number(totals.proteinG) + " g  ·  碳水 "
                + MealEstimate.number(totals.carbsG) + " g  ·  脂肪 " + MealEstimate.number(totals.fatG) + " g";
    }

    private void chooseDate() {
        if (!model.editable()) return;
        String[] parts = model.date().split("-");
        new DatePickerDialog(this, (picker, year, month, day) -> model.setDate(String.format(Locale.US, "%04d-%02d-%02d", year, month + 1, day)),
                Integer.parseInt(parts[0]), Integer.parseInt(parts[1]) - 1, Integer.parseInt(parts[2])).show();
    }

    private EditText[] editorFields() {
        return new EditText[] {editor.editFoodName, editor.editFoodGrams, editor.editFoodCalories,
                editor.editFoodProtein, editor.editFoodCarbs, editor.editFoodFat};
    }
    private void editFood(int index, Bundle restored) {
        if (!model.editable()) return;
        editingIndex = index; editor = DialogEstimatedFoodBinding.inflate(getLayoutInflater());
        Models.FoodEstimate food = index >= 0 ? model.foods().get(index) : new Models.FoodEstimate();
        String[] values = {food.name == null ? "" : food.name, MealEstimate.number(index < 0 ? 100 : food.grams),
                MealEstimate.number(food.caloriesPer100g), MealEstimate.number(food.proteinPer100g),
                MealEstimate.number(food.carbsPer100g), MealEstimate.number(food.fatPer100g)};
        EditText[] fields = editorFields();
        for (int i = 0; i < fields.length; i++) fields[i].setText(restored == null ? values[i] : restored.getString("field" + i, values[i]));
        editorDialog = new MaterialAlertDialogBuilder(this).setTitle(index < 0 ? "添加食物" : "编辑食物和份量")
                .setView(editor.getRoot()).setNegativeButton("取消", null).setPositiveButton("应用", null).create();
        editorDialog.setOnDismissListener(dialog -> { editor = null; editorDialog = null; });
        editorDialog.setOnShowListener(dialog -> editorDialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> {
            Models.FoodEstimate result = new Models.FoodEstimate();
            result.name = editor.editFoodName.getText().toString().trim();
            if (result.name.isEmpty()) { editor.editFoodName.setError("请输入食物名称"); return; }
            try {
                result.grams = value(editor.editFoodGrams, 0.1, 5000);
                result.caloriesPer100g = value(editor.editFoodCalories, 0, 1000);
                result.proteinPer100g = value(editor.editFoodProtein, 0, 100);
                result.carbsPer100g = value(editor.editFoodCarbs, 0, 100);
                result.fatPer100g = value(editor.editFoodFat, 0, 100);
            } catch (IllegalArgumentException error) { return; }
            model.updateFood(index, result); editorDialog.dismiss();
        }));
        editorDialog.show();
    }
    private static double value(EditText field, double min, double max) {
        try {
            double value = Double.parseDouble(field.getText().toString().trim().replace(',', '.'));
            if (Double.isNaN(value) || Double.isInfinite(value) || value < min || value > max) throw new NumberFormatException();
            return value;
        } catch (NumberFormatException error) {
            field.setError("请输入 " + MealEstimate.number(min) + "—" + MealEstimate.number(max) + " 之间的数值");
            throw new IllegalArgumentException();
        }
    }
    @Override protected void onSaveInstanceState(Bundle out) {
        out.putInt("shown_estimate_revision", shownEstimate);
        if (editor != null && editorDialog != null && editorDialog.isShowing()) {
            Bundle state = new Bundle(); state.putInt("index", editingIndex);
            EditText[] fields = editorFields();
            for (int i = 0; i < fields.length; i++) state.putString("field" + i, fields[i].getText().toString());
            out.putBundle("food_editor", state);
        }
        super.onSaveInstanceState(out);
    }
    @Override protected void onDestroy() {
        if (editorDialog != null) editorDialog.dismiss();
        super.onDestroy();
    }

    private void leave() {
        if (model == null) { finish(); return; }
        if (!model.hasDraft()) { model.discard(); finish(); return; }
        new MaterialAlertDialogBuilder(this).setTitle("离开这次记餐？")
                .setMessage(model.uncertain() ? "保存可能已完成。离开后请在饮食页核对，避免重复记餐；未提交草稿和临时照片会清理。"
                        : "未保存的候选和补充说明会丢弃，临时照片会清理。")
                .setNegativeButton("继续编辑", null).setPositiveButton("离开", (dialog, which) -> { model.discard(); finish(); }).show();
    }
}
