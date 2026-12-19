package com.example.evolve.ui;

import android.content.Context;
import android.content.Intent;
import android.os.Bundle;
import android.text.InputFilter;
import android.text.InputType;
import android.view.View;
import android.widget.ArrayAdapter;
import android.widget.PopupMenu;
import android.widget.Spinner;
import android.widget.TextView;
import android.widget.Toast;

import androidx.activity.OnBackPressedCallback;
import androidx.appcompat.app.AlertDialog;
import androidx.appcompat.app.AppCompatActivity;

import com.example.evolve.R;
import com.example.evolve.data.Api;
import com.example.evolve.data.ApiCallback;
import com.example.evolve.data.AccountScope;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Format;
import com.example.evolve.data.Kinds;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.ActivityDayPlanBinding;
import com.example.evolve.databinding.DialogDayDetailsBinding;
import com.example.evolve.databinding.DialogPlanExerciseBinding;
import com.example.evolve.databinding.ItemPlanExerciseBinding;
import com.google.android.material.dialog.MaterialAlertDialogBuilder;
import com.google.android.material.textfield.TextInputEditText;
import com.google.gson.Gson;

import retrofit2.Call;

/** 目标由入口固定，不能在编辑过程中把单日切换成每周安排。 */
public final class DayPlanActivity extends AppCompatActivity {
    private ActivityDayPlanBinding b;
    private String date;
    private int weekday;
    private Models.PlanDetail saved;
    private Models.ProgramDay draft;
    private Call<?> pending;
    private boolean editing;
    private boolean suggestion;

    static Intent forDate(Context context, String date) {
        return new Intent(context, DayPlanActivity.class).putExtra("date", date)
                .putExtra("account_scope", AccountScope.forIntent(context));
    }

    static Intent forWeekday(Context context, int weekday) {
        return new Intent(context, DayPlanActivity.class).putExtra("weekday", weekday)
                .putExtra("account_scope", AccountScope.forIntent(context));
    }

    private boolean valid() {
        return !isFinishing() && !isDestroyed()
                && AccountScope.forIntent(this).equals(getIntent().getStringExtra("account_scope"));
    }

    private boolean weekly() { return date == null; }

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        date = getIntent().getStringExtra("date");
        weekday = getIntent().getIntExtra("weekday", -1);
        if (!valid() || (weekly() ? weekday < 0 || weekday > 6
                : weekday != -1 || !date.equals(Format.isoDate(Format.parseDate(date))))) {
            finish();
            return;
        }
        b = ActivityDayPlanBinding.inflate(getLayoutInflater());
        setContentView(b.getRoot());
        InsetsUtil.apply(b.getRoot(), null);
        b.heading.setText(weekly() ? "每周" + TrainingCalendar.WEEK[weekday] + " · 固定安排"
                : date.substring(0, 4) + "年" + Format.friendlyDate(date));
        b.back.setOnClickListener(v -> leave());
        getOnBackPressedDispatcher().addCallback(this, new OnBackPressedCallback(true) {
            @Override public void handleOnBackPressed() { leave(); }
        });
        b.retry.setOnClickListener(v -> load());
        b.details.setOnClickListener(v -> { if (pending == null) editDetails(); });
        b.add.setOnClickListener(v -> { if (pending == null) editExercise(-1); });
        b.primary.setOnClickListener(v -> {
            if (editing) save();
            else if (weekly()) beginEdit(saved.day, false);
            else coach();
        });
        b.secondary.setOnClickListener(v -> {
            if (editing) discard(false);
            else {
                beginEdit(saved.day, false);
                if (Format.isBlank(draft.name)) editDetails();
            }
        });
        if (state != null && state.containsKey("draft")) {
            Gson gson = new Gson();
            saved = gson.fromJson(state.getString("saved"), Models.PlanDetail.class);
            draft = gson.fromJson(state.getString("draft"), Models.ProgramDay.class);
            if (DayPlanEditor.matches(saved, date, weekday) && draft != null) {
                beginEdit(draft, state.getBoolean("suggestion"));
                return;
            }
        }
        load();
    }

    @Override protected void onResume() {
        super.onResume();
        if (!valid()) finish();
    }

    @Override protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        if (editing && valid()) {
            Gson gson = new Gson();
            out.putString("saved", gson.toJson(saved));
            out.putString("draft", gson.toJson(draft));
            out.putBoolean("suggestion", suggestion);
        }
    }

    @Override protected void onDestroy() {
        if (pending != null) pending.cancel();
        super.onDestroy();
    }

    private void leave() {
        if (editing && pending != null) {
            toast("正在保存，请稍候");
        } else if (editing) {
            discard(true);
        } else {
            finish();
        }
    }

    private void discard(boolean exit) {
        new MaterialAlertDialogBuilder(this).setTitle("放弃未保存的修改？")
                .setNegativeButton("继续编辑", null)
                .setPositiveButton("放弃", (d, which) -> {
                    if (exit) finish();
                    else show(saved);
                }).show();
    }

    private void busy(Call<?> request) {
        pending = request;
        boolean ready = request == null;
        b.loading.setVisibility(ready ? View.INVISIBLE : View.VISIBLE);
        b.primary.setEnabled(ready);
        b.secondary.setEnabled(ready);
        b.add.setEnabled(ready);
        b.venue.setEnabled(ready);
        b.details.setEnabled(ready);
        if (!ready) {
            b.retry.setVisibility(View.GONE);
            b.message.setVisibility(View.GONE);
        }
    }

    private void message(String text, boolean retry) {
        b.message.setText(text);
        b.message.setVisibility(View.VISIBLE);
        b.retry.setVisibility(retry ? View.VISIBLE : View.GONE);
        b.scroll.scrollTo(0, 0);
    }

    private void load() {
        if (!valid() || pending != null) return;
        Api api = ApiClient.get(this);
        Call<Models.PlanDetail> call = weekly() ? api.weeklySlot(weekday) : api.dayPlan(date);
        busy(call);
        call.enqueue(new ApiCallback<Models.PlanDetail>(this) {
            @Override public void onFinally() { busy(null); }
            @Override public void onSuccess(Models.PlanDetail data) {
                if (DayPlanEditor.matches(data, date, weekday)) show(data);
                else message("计划与所选日期不符，请重新加载", true);
            }
            @Override public void onError(String error) {
                message("Not Found".equals(error) ? "当前服务器还不支持编辑单独的训练安排" : error, true);
            }
        });
    }

    private void show(Models.PlanDetail data) {
        saved = data;
        editing = suggestion = false;
        draft = saved.day;
        render();
    }

    private void beginEdit(Models.ProgramDay value, boolean fromCoach) {
        draft = DayPlanEditor.copy(value);
        if ("unplanned".equals(draft.type)) draft.type = "strength";
        editing = true;
        suggestion = fromCoach;
        render();
    }

    private void render() {
        boolean locked = saved.sessionStatus != null;
        boolean rest = "rest".equals(draft.type);
        b.content.setVisibility(View.VISIBLE);
        b.message.setVisibility(View.GONE);
        b.retry.setVisibility(View.GONE);
        if (saved.cancelled) message("这天的训练已取消，修改安排不会自动恢复训练。", false);
        String source = weekly() ? "周计划" : locked ? ("active".equals(saved.sessionStatus) ? "训练中" : "已完成")
                : editing ? (suggestion ? "教练草稿" : "单日编辑") : saved.custom ? "单日安排" : "来自周计划";
        boolean empty = "unplanned".equals(draft.type);
        b.scope.setText(empty ? "单日计划" : source + "  ·  " + DayPlanEditor.LABELS[DayPlanEditor.typeIndex(draft.type)]);
        b.name.setText(Format.isBlank(draft.name) ? "暂无安排" : draft.name);
        optional(b.focus, draft.focus);
        boolean mismatch = !weekly() && !editing && !locked && saved.equipmentConflicts != null
                && !saved.equipmentConflicts.isEmpty();
        b.venue.setVisibility(mismatch ? View.VISIBLE : View.GONE);
        if (mismatch) {
            String names = android.text.TextUtils.join("、", saved.equipmentConflicts);
            b.venue.setText("缺少器材 · " + names + "\n" +
                    (saved.equipmentSuggestion == null ? "让教练换动作" : "查看替换方案"));
            b.venue.setOnClickListener(v -> {
                if (saved.equipmentSuggestion == null) coach();
                else beginEdit(saved.equipmentSuggestion, true);
            });
        }
        boolean completed = "done".equals(saved.sessionStatus);
        b.details.setVisibility(editing ? View.VISIBLE : View.GONE);
        b.count.setText(empty ? "手动添加动作，或请教练为这一天安排训练。" :
                rest ? "休息日，暂无动作" : draft.exercises.size() + " 个动作" +
                (!editing && !completed && saved.estimatedMinutes > 0 ? "  ·  共约 " + saved.estimatedMinutes + " 分钟" : ""));
        b.moves.removeAllViews();
        for (int i = 0; i < draft.exercises.size(); i++) renderMove(i);
        b.add.setVisibility(editing && !rest && draft.exercises.size() < DayPlanEditor.LIMIT ? View.VISIBLE : View.GONE);
        b.actions.setVisibility(locked ? View.GONE : View.VISIBLE);
        b.status.setText(weekly() ? "适用于每周" + TrainingCalendar.WEEK[weekday] + "，保留已有的单日安排"
                : (editing ? "点动作可编辑，更多菜单可排序  ·  " : "") + "仅限 " + Format.monthDay(Format.parseDate(date)));
        b.secondary.setVisibility(weekly() && !editing ? View.GONE : View.VISIBLE);
        b.secondary.setText(editing ? "取消编辑" : "手动编辑");
        b.primary.setIconResource(!editing && !weekly() ? R.drawable.ic_sparkle : 0);
        b.primary.setText(weekly() ? (editing ? "保存每周" + TrainingCalendar.WEEK[weekday] : "编辑周计划")
                : editing ? "保存这一天" : "让教练改");
    }

    private void renderMove(int index) {
        Models.ProgramExercise ex = draft.exercises.get(index);
        ItemPlanExerciseBinding row = ItemPlanExerciseBinding.inflate(getLayoutInflater(), b.moves, false);
        b.moves.addView(row.getRoot());
        row.divider.setVisibility(index == 0 ? View.GONE : View.VISIBLE);
        row.kind.setText((index < 9 ? "0" : "") + (index + 1) + "  ·  " + Kinds.LABELS[Kinds.index(ex.kind)]);
        row.name.setText(ex.name);
        row.target.setText(DayPlanEditor.target(ex));
        optional(row.notes, ex.notes);
        row.more.setVisibility(editing ? View.VISIBLE : View.GONE);
        if (!editing) return;
        row.move.setOnClickListener(v -> { if (pending == null) editExercise(index); });
        row.more.setContentDescription(ex.name + "，排序或移除");
        row.more.setOnClickListener(v -> {
            if (pending != null) return;
            PopupMenu options = new PopupMenu(this, v);
            boolean stretch = DayPlanEditor.stretch(ex);
            options.getMenu().add(0, 1, 0, "上移").setEnabled(index > 0
                    && stretch == DayPlanEditor.stretch(draft.exercises.get(index - 1)));
            options.getMenu().add(0, 2, 1, "下移").setEnabled(index + 1 < draft.exercises.size()
                    && stretch == DayPlanEditor.stretch(draft.exercises.get(index + 1)));
            options.getMenu().add(0, 3, 2, "移除动作");
            options.setOnMenuItemClickListener(item -> {
                if (pending != null) return false;
                if (item.getItemId() == 3) {
                    draft.exercises.remove(index);
                    if (stretch && draft.exercises.stream().noneMatch(DayPlanEditor::stretch))
                        toast("保存时会按训练部位重新安排拉伸");
                }
                else DayPlanEditor.move(draft, index, index + (item.getItemId() == 1 ? -1 : 1));
                render();
                return true;
            });
            options.show();
        });
    }

    private static void optional(TextView text, String value) {
        text.setText(value);
        text.setVisibility(Format.isBlank(value) ? View.GONE : View.VISIBLE);
    }

    private static void picker(Spinner type, String[] options, int index) {
        ArrayAdapter<String> adapter = new ArrayAdapter<>(type.getContext(), android.R.layout.simple_spinner_item, options);
        adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        type.setAdapter(adapter);
        type.setSelection(index);
    }

    private void editDetails() {
        DialogDayDetailsBinding form = DialogDayDetailsBinding.inflate(getLayoutInflater());
        picker(form.type, DayPlanEditor.LABELS, DayPlanEditor.typeIndex(draft.type));
        form.name.setText(draft.name);
        form.focus.setText(draft.focus);
        AlertDialog dialog = new MaterialAlertDialogBuilder(this).setTitle("名称和类型").setView(form.getRoot())
                .setNegativeButton("取消", null).setPositiveButton("完成", null).show();
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> {
            String name = text(form.name);
            if (name.isEmpty()) { form.name.setError("请填写计划名称"); return; }
            String type = DayPlanEditor.TYPES[form.type.getSelectedItemPosition()];
            Runnable apply = () -> {
                draft.type = type;
                draft.name = name;
                draft.focus = text(form.focus);
                if ("rest".equals(type)) draft.exercises.clear();
                dialog.dismiss();
                render();
            };
            if ("rest".equals(type) && !draft.exercises.isEmpty()) {
                new MaterialAlertDialogBuilder(this).setTitle("改为休息日？")
                        .setMessage("将清空这份草稿里的动作。保存后生效。")
                        .setNegativeButton("取消", null).setPositiveButton("改为休息日", (d, i) -> apply.run()).show();
            } else apply.run();
        });
    }

    private void editExercise(int index) {
        DialogPlanExerciseBinding form = DialogPlanExerciseBinding.inflate(getLayoutInflater());
        Models.ProgramExercise ex = index < 0 ? null : draft.exercises.get(index);
        boolean cardio = "cardio".equals(draft.type);
        picker(form.type, Kinds.LABELS, ex == null ? (cardio ? 3 : 1) : Kinds.index(ex.kind));
        form.name.setText(ex == null ? "" : ex.name);
        form.sets.setText(ex == null ? (cardio ? "1" : "3") : String.valueOf(ex.sets));
        form.reps.setText(ex == null ? "" : ex.reps);
        form.weight.setText(ex == null ? "0" : java.math.BigDecimal.valueOf(ex.weight).stripTrailingZeros().toPlainString());
        form.rest.setText(ex == null ? (cardio ? "0" : "90") : String.valueOf(ex.restSec));
        form.notes.setText(ex == null ? "" : ex.notes);
        form.type.setOnItemSelectedListener(new android.widget.AdapterView.OnItemSelectedListener() {
            @Override public void onItemSelected(android.widget.AdapterView<?> parent, View v, int pos, long id) {
                boolean stretch = "stretch".equals(Kinds.ORDER[pos]);
                form.setsField.setVisibility(stretch ? View.GONE : View.VISIBLE);
                form.loadFields.setVisibility(stretch ? View.GONE : View.VISIBLE);
                form.repsField.setHint(stretch ? "拉伸时长（分钟）" : "次数或时长");
            }
            @Override public void onNothingSelected(android.widget.AdapterView<?> parent) {}
        });
        AlertDialog dialog = new MaterialAlertDialogBuilder(this)
                .setTitle(index < 0 ? "添加动作" : "编辑动作").setView(form.getRoot())
                .setNegativeButton("取消", null).setPositiveButton("完成", null).show();
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> {
            try {
                Models.ProgramExercise edited = DayPlanEditor.exercise(text(form.name), form.type.getSelectedItemPosition(),
                        text(form.sets), text(form.reps), text(form.weight), text(form.rest), text(form.notes));
                if (cardio && "strength".equals(edited.kind)) { toast("有氧日不能添加力量动作"); return; }
                DayPlanEditor.put(draft, index, edited);
                dialog.dismiss();
                render();
            } catch (IllegalArgumentException bad) {
                toast(bad.getMessage());
            }
        });
    }

    private void coach() {
        if (weekly() || pending != null || !valid()) return;
        TextInputEditText input = new TextInputEditText(this);
        input.setHint("例如，只有 30 分钟，保留前两个动作");
        if (saved.equipmentConflicts != null && !saved.equipmentConflicts.isEmpty())
            input.setText("按现在的场地换掉缺器材的动作，尽量保留训练目标");
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE);
        input.setFilters(new InputFilter[]{new InputFilter.LengthFilter(1000)});
        input.setMinLines(2);
        input.setMaxLines(5);
        int gap = Math.round(22 * getResources().getDisplayMetrics().density);
        AlertDialog dialog = new MaterialAlertDialogBuilder(this).setTitle("调整 " + Format.friendlyDate(date) + " 的计划")
                .setMessage("教练先给出草稿，确认后只保存这一天。")
                .setNegativeButton("取消", null).setPositiveButton("生成草稿", null).create();
        dialog.setView(input, gap, 0, gap, 0);
        dialog.show();
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> {
            String request = text(input);
            if (request.isEmpty()) { input.setError("告诉教练想改什么"); return; }
            dialog.dismiss();
            if (!valid()) return;
            Call<Models.ProgramDay> call = ApiClient.get(this).suggestDayPlan(date,
                    new Models.DaySuggestion(saved.revision, request));
            busy(call);
            b.status.setText("教练正在调整这一天的安排…");
            call.enqueue(new ApiCallback<Models.ProgramDay>(this) {
                @Override public void onFinally() { busy(null); }
                @Override public void onSuccess(Models.ProgramDay day) {
                    if (day == null || day.exercises == null) { onError("没有收到有效草稿"); return; }
                    beginEdit(day, true);
                    b.scroll.scrollTo(0, 0);
                }
                @Override public void onError(String error) {
                    render();
                    message(error, true);
                }
            });
        });
    }

    private void save() {
        if (pending != null || !valid() || saved.sessionStatus != null) return;
        String problem = DayPlanEditor.problem(draft);
        if (problem != null) { toast(problem); return; }
        Models.PlanChange change = new Models.PlanChange(saved.revision, draft);
        Api api = ApiClient.get(this);
        Call<Models.PlanDetail> call = weekly() ? api.saveWeeklySlot(weekday, change) : api.saveDayPlan(date, change);
        busy(call);
        call.enqueue(new ApiCallback<Models.PlanDetail>(this) {
            @Override public void onFinally() { busy(null); }
            @Override public void onSuccess(Models.PlanDetail data) {
                if (!DayPlanEditor.matches(data, date, weekday)) { onError("无法核对保存结果，请重新打开"); return; }
                setResult(RESULT_OK);
                toast(weekly() ? "已更新每周" + TrainingCalendar.WEEK[weekday] : "已更新 " + Format.friendlyDate(date));
                finish();
            }
            @Override public void onError(String error) { message(error, false); }
        });
    }

    private static String text(TextView input) { return input.getText().toString().trim(); }
    private void toast(String value) { Toast.makeText(this, value, Toast.LENGTH_SHORT).show(); }
}
