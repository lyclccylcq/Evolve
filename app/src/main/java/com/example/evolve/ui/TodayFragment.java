package com.example.evolve.ui;

import android.content.Context;
import android.graphics.Typeface;
import android.os.Bundle;
import android.os.SystemClock;
import android.text.SpannableStringBuilder;
import android.text.Spanned;
import android.text.style.StyleSpan;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.LinearLayout;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.fragment.app.Fragment;
import androidx.recyclerview.widget.LinearLayoutManager;

import com.example.evolve.R;
import com.example.evolve.data.Api;
import com.example.evolve.data.ApiCallback;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Format;
import com.example.evolve.data.Kinds;
import com.example.evolve.data.Models;
import com.example.evolve.data.Stats;
import com.example.evolve.databinding.FragmentTodayBinding;
import com.example.evolve.data.Prefs;
import com.example.evolve.timer.FloatingTimer;
import com.example.evolve.timer.TimerService;
import com.example.evolve.timer.WorkoutTimer;
import com.google.android.material.dialog.MaterialAlertDialogBuilder;
import com.google.android.material.textfield.TextInputEditText;
import com.google.android.material.textfield.TextInputLayout;

import java.util.Calendar;

import retrofit2.Call;

/**
 * 训练页。显示进行中的这次训练（不管哪天开始的，夜里练过零点也还是同一次），
 * 完成后继续显示一段时间方便补记和看报告；没有训练时显示周计划里今天的安排。
 */
public class TodayFragment extends Fragment implements WorkoutTimer.Listener {
    private FragmentTodayBinding b;
    private ExerciseAdapter adapter;
    private Models.Today today;
    private Call<Models.Today> todayRequest;
    private long promptedFinishFor = -1;
    private long focusSessionId = -1;
    private long focusedExerciseId = -1;
    private boolean restVisible;
    private boolean offerFloatingOnReturn;

    @Override
    public View onCreateView(@NonNull LayoutInflater inflater, ViewGroup container, Bundle savedInstanceState) {
        b = FragmentTodayBinding.inflate(inflater, container, false);
        return b.getRoot();
    }

    @Override
    public void onViewCreated(@NonNull View view, @Nullable Bundle savedInstanceState) {
        if (savedInstanceState != null) {
            focusSessionId = savedInstanceState.getLong("focus_session", -1);
            focusedExerciseId = savedInstanceState.getLong("focus_exercise", -1);
        }
        adapter = new ExerciseAdapter(new ExerciseAdapter.Listener() {
            @Override
            public void onLogSet(Models.SessionExercise exercise) {
                LogSetSheet.show(requireContext(), exercise, (weight, reps, rpe) -> logSet(exercise, weight, reps, rpe));
            }

            @Override
            public void onDeleteSet(Models.SessionExercise exercise, Models.SetLog set) {
                confirmDeleteSet(exercise, set);
            }

            @Override
            public void onDeleteExercise(Models.SessionExercise exercise) {
                confirmDeleteExercise(exercise);
            }
        });
        b.exerciseList.setLayoutManager(new LinearLayoutManager(requireContext()));
        b.exerciseList.setAdapter(adapter);

        b.allExercisesButton.setOnClickListener(v -> showExercisePicker());
        b.restCard.setOnClickListener(v -> openRest());
        b.restCard.addOnLayoutChangeListener((v, left, top, right, bottom, oldLeft, oldTop, oldRight, oldBottom) -> {
            if (b != null && restVisible) {
                int gap = Math.round(32 * getResources().getDisplayMetrics().density);
                b.scrollContent.setPadding(0, 0, 0, v.getHeight() + gap);
            }
        });
        b.swipe.setOnRefreshListener(this::refresh);
        b.startButton.setOnClickListener(v -> {
            if (today != null && today.planDay == null) {
                ((MainActivity) requireActivity()).selectTab(MainActivity.TAB_COACH);
            } else {
                start();
            }
        });
        b.nextButton.setOnClickListener(v -> start());
        b.chatButton.setOnClickListener(v -> {
            Models.Session s = session();
            if (s == null) return;
            if (s.isActive()) {
                startActivity(ChatActivity.intent(requireContext(), ChatFragment.sessionThread(s.id), s.title));
            } else {
                startActivity(ReportActivity.intent(requireContext(), s.id));
            }
        });
        b.finishButton.setOnClickListener(v -> confirmFinish());
        b.programButton.setOnClickListener(v -> showProgram());
        b.monthButton.setOnClickListener(v -> showMonth());
        b.activeMonthButton.setOnClickListener(v -> showMonth());
        b.restSkip.setOnClickListener(v -> WorkoutTimer.get().skipRest(requireContext()));
        b.restAdd.setOnClickListener(v -> WorkoutTimer.get().addRest(requireContext(), 30));
        // 通知栏服务没跑起来时（例如被系统限制），在这里兜底结束休息
        b.restTime.setOnChronometerTickListener(c -> WorkoutTimer.get().checkRestEnded(requireContext()));

        WorkoutTimer.get().addListener(this);
        renderRest();
    }

    @Override
    public void onResume() {
        super.onResume();
        if (!isHidden()) refresh();
        TimerService.setTrainingPageVisible(!isHidden());
        if (offerFloatingOnReturn) {
            offerFloatingOnReturn = false;
            if (WorkoutTimer.get().mode() == WorkoutTimer.Mode.REST) offerFloatingTimer();
        }
    }

    @Override
    public void onPause() {
        TimerService.setTrainingPageVisible(false);
        super.onPause();
    }

    @Override
    public void onHiddenChanged(boolean hidden) {
        if (!hidden && b != null) refresh();
        if (isResumed()) TimerService.setTrainingPageVisible(!hidden);
    }

    @Override
    public void onSaveInstanceState(@NonNull Bundle state) {
        state.putLong("focus_session", focusSessionId);
        state.putLong("focus_exercise", focusedExerciseId);
        super.onSaveInstanceState(state);
    }

    @Override
    public void onDestroyView() {
        if (todayRequest != null) todayRequest.cancel();
        todayRequest = null;
        WorkoutTimer.get().removeListener(this);
        b.restTime.stop();
        b = null;
        super.onDestroyView();
    }

    // ---------- 计时（和通知栏同步） ----------

    @Override
    public void onTimerChanged() {
        if (b == null) return;
        boolean enteringRest = WorkoutTimer.get().mode() == WorkoutTimer.Mode.REST && !restVisible;
        renderRest();
        adapter.notifyDataSetChanged();
        if (enteringRest && isResumed() && !isHidden()) openRest();
    }

    @Override
    public void onSessionUpdated(Models.Session session) {
        if (b == null || today == null) return;
        advanceFocus(session, focusedExerciseId);
        showSession(session);
        if (allDone(session)) promptFinish(session);
    }

    private void renderRest() {
        WorkoutTimer timer = WorkoutTimer.get();
        boolean resting = timer.mode() == WorkoutTimer.Mode.REST;
        restVisible = resting;
        b.restCard.setVisibility(resting ? View.VISIBLE : View.GONE);
        // 休息条浮在底部，给列表留出位置，最后一个动作不被挡住
        float density = getResources().getDisplayMetrics().density;
        int restInset = Math.max((int) (120 * density), b.restCard.getHeight() + (int) (32 * density));
        b.scrollContent.setPadding(0, 0, 0, resting ? restInset : (int) (24 * density));
        if (!resting) {
            b.restTime.stop();
            return;
        }
        String next = timer.restNext();
        b.restLabel.setText(next.isEmpty() ? "组间休息" : "组间休息 · 下一组：" + next);
        b.restTime.setBase(SystemClock.elapsedRealtime() + timer.restRemainingMs());
        b.restTime.start();
    }

    // ---------- 数据 ----------

    private Api api() {
        return ApiClient.get(requireContext());
    }

    @Nullable
    private Models.Session session() {
        return today == null ? null : today.session;
    }

    private void refresh() {
        if (!ApiClient.isConfigured(requireContext())) return;
        if (todayRequest != null) todayRequest.cancel();
        b.swipe.setRefreshing(true);
        todayRequest = api().today();
        todayRequest.enqueue(new ApiCallback<Models.Today>(this) {
            @Override
            public void onFinally() {
                todayRequest = null;
                b.swipe.setRefreshing(false);
            }

            @Override
            public void onSuccess(Models.Today body) {
                today = body;
                render();
            }
        });
    }

    private String todayDate() {
        return Format.isBlank(today.date) ? Format.isoDate(Calendar.getInstance()) : today.date;
    }

    private void render() {
        Models.Session s = session();
        Models.PlanDay plan = today.planDay;
        String date = todayDate();
        boolean active = s != null && s.isActive();
        boolean previous = s != null && !active && !date.equals(s.date);
        boolean completed = (s != null && !active && !previous) || (plan != null && plan.trained());

        b.trainingState.setVisibility(active ? View.VISIBLE : View.GONE);
        b.allExercisesButton.setVisibility(active && !s.exercises.isEmpty() ? View.VISIBLE : View.GONE);
        b.nextExercise.setVisibility(View.GONE);
        boolean dayConflict = !active && !completed && hasEquipmentConflict();
        boolean weekConflict = today.planConflicts != null && !today.planConflicts.isEmpty();
        b.planConflictButton.setVisibility(dayConflict || weekConflict ? View.VISIBLE : View.GONE);
        b.planConflictButton.setText(dayConflict ? "今天缺器材 · 换动作" : "周计划缺器材 · 查看建议");
        b.planConflictButton.setOnClickListener(v -> startActivity(dayConflict
                ? DayPlanActivity.forDate(requireContext(), date) : PlanReviewActivity.intent(requireContext(), 0)));
        b.programButton.setVisibility(today.hasProgram ? View.VISIBLE : View.GONE);

        String caption = "今天 · " + Format.friendlyDate(date);
        if (active) {
            caption = date.equals(s.date) ? Format.friendlyDate(date)
                    : Format.monthDay(Format.parseDate(s.date)) + " 开始";
        } else if (completed) {
            caption += " · 已完成";
        }
        b.dateText.setText(caption);
        b.titleText.setText(TrainingCalendar.headline(today, date));
        renderWeek(active, date);
        renderStartAction(plan, active, completed);

        // 跨夜后首页仍以今天的安排为主，上一场进度、补记和报告单独标注。
        b.previousSession.setVisibility(previous ? View.VISIBLE : View.GONE);
        if (previous) {
            b.previousSession.setText("上次训练 · " + Format.friendlyDate(s.date)
                    + " · " + TrainingCalendar.title(s.title, "已完成"));
        }
        b.activeActions.setVisibility(s == null ? View.GONE : View.VISIBLE);
        b.exerciseList.setVisibility(s == null ? View.GONE : View.VISIBLE);
        b.sectionLabel.setVisibility(s == null || active ? View.GONE : View.VISIBLE);
        if (s == null) {
            b.progressBlock.setVisibility(View.GONE);
            adapter.submit(null, false, false);
            return;
        }
        b.sectionLabel.setText(previous ? "上次动作" : "今日动作");
        b.finishButton.setVisibility(active ? View.VISIBLE : View.GONE);
        b.chatButton.setText(active ? "问教练" : "查看小结");
        renderProgress(s);
        renderExercises(s);
    }

    private void renderStartAction(Models.PlanDay plan, boolean active, boolean completed) {
        b.startButton.setVisibility(View.GONE);
        b.nextButton.setVisibility(View.GONE);
        if (active) return;
        if (plan == null) {
            b.startButton.setText("找教练制定计划");
            b.startButton.setVisibility(View.VISIBLE);
        } else if (completed || plan.isRest() || plan.cancelled) {
            b.nextButton.setText(completed ? "加练有氧和核心"
                    : plan.cancelled ? "恢复并开始训练" : "加练轻松有氧");
            b.nextButton.setVisibility(View.VISIBLE);
        } else {
            b.startButton.setText(plan.isCardio() ? "开始今天的有氧" : "开始今天的训练");
            b.startButton.setVisibility(View.VISIBLE);
        }
    }

    private void renderWeek(boolean active, String date) {
        b.weekStrip.removeAllViews();
        boolean hasWeek = TrainingCalendar.hasWeek(today.week);
        b.weekCard.setVisibility(hasWeek && !active ? View.VISIBLE : View.GONE);
        b.activeMonthButton.setVisibility(hasWeek && active ? View.VISIBLE : View.GONE);
        if (!hasWeek || active) return;
        for (Models.PlanDay plan : today.week) {
            TrainingCalendar.Day day = new TrainingCalendar.Day(plan);
            TrainingDayView cell = new TrainingDayView(b.weekStrip, day, date.equals(day.date), true);
            cell.root().setFocusable(true);
            cell.root().setOnClickListener(v -> startActivity(DayPlanActivity.forDate(requireContext(), day.date)));
        }
    }

    private void showMonth() {
        if (today != null) TrainingMonthSheet.open(getChildFragmentManager(), todayDate());
    }

    private void renderProgress(Models.Session s) {
        int done = Stats.doneSets(s);
        int target = Stats.targetSets(s);
        b.progressBlock.setVisibility(View.VISIBLE);
        b.progressText.setText("已完成 " + done + " / " + target + " 组");
        b.volumeText.setText("容量 " + Format.volume(Stats.volume(s)));
        b.progressBar.setProgressCompat(target == 0 ? 0 : done * 100 / target, true);
    }

    private void showSession(Models.Session updated) {
        today.session = updated;
        render();
    }

    private void renderExercises(Models.Session s) {
        if (!s.isActive()) {
            adapter.submit(s.exercises, true, false);
            return;
        }
        if (focusSessionId != s.id) {
            focusSessionId = s.id;
            focusedExerciseId = -1;
        }
        Models.SessionExercise current = TrainingPresentation.focus(s.exercises, focusedExerciseId);
        if (current == null) {
            adapter.submit(s.exercises, true, true);
            return;
        }
        focusedExerciseId = current.id;
        adapter.submitFocused(current);
        Models.SessionExercise next = TrainingPresentation.next(s.exercises, current.id);
        b.nextExercise.setVisibility(next == null ? View.GONE : View.VISIBLE);
        if (next != null) {
            b.nextExerciseName.setText(next.name);
            b.nextExercise.setContentDescription(getString(R.string.training_next_description, next.name));
            b.nextExercise.setOnClickListener(v -> {
                focusedExerciseId = next.id;
                renderExercises(s);
            });
        }
    }

    private void advanceFocus(Models.Session s, long currentId) {
        Models.SessionExercise next = TrainingPresentation.afterRecording(s.exercises, currentId);
        if (next != null) focusedExerciseId = next.id;
    }

    private void showExercisePicker() {
        Models.Session s = session();
        if (s == null) return;
        java.util.List<Models.SessionExercise> exercises = TrainingPresentation.ordered(s.exercises);
        String[] labels = new String[exercises.size()];
        int checked = -1;
        for (int i = 0; i < exercises.size(); i++) {
            Models.SessionExercise ex = exercises.get(i);
            labels[i] = ex.name + " · " + ex.sets.size() + " / " + TrainingPresentation.targetSets(ex)
                    + (TrainingPresentation.complete(ex) ? " ✓" : "");
            if (ex.id == focusedExerciseId) checked = i;
        }
        new MaterialAlertDialogBuilder(requireContext())
                .setTitle(R.string.training_picker)
                .setSingleChoiceItems(labels, checked, (dialog, which) -> {
                    Models.Session latest = session();
                    if (latest != null && latest.isActive()) {
                        focusedExerciseId = exercises.get(which).id;
                        renderExercises(latest);
                    }
                    dialog.dismiss();
                })
                .setNegativeButton("返回训练", null)
                .show();
    }

    private void openRest() {
        if (!isAdded() || WorkoutTimer.get().mode() != WorkoutTimer.Mode.REST) return;
        offerFloatingOnReturn = true;
        startActivity(RestActivity.intent(requireContext()));
    }

    private boolean hasEquipmentConflict() {
        return today != null && today.equipmentConflicts != null && !today.equipmentConflicts.isEmpty();
    }

    private void start() {
        if (hasEquipmentConflict()) {
            new MaterialAlertDialogBuilder(requireContext())
                    .setTitle("这些动作缺器材")
                    .setMessage(android.text.TextUtils.join("、", today.equipmentConflicts))
                    .setNegativeButton("照原计划练", (d, w) -> startConfirmed())
                    .setPositiveButton("换动作", (d, w) ->
                            startActivity(DayPlanActivity.forDate(requireContext(), todayDate())))
                    .show();
            return;
        }
        startConfirmed();
    }

    private void startConfirmed() {
        b.startButton.setEnabled(false);
        b.nextButton.setEnabled(false);
        b.startButton.setText("准备训练中…");
        b.nextButton.setText("准备训练中…");
        b.loading.setVisibility(View.VISIBLE);
        api().startToday(today == null ? null : today.planRevision).enqueue(new ApiCallback<Models.Session>(this) {
            @Override
            public void onFinally() {
                b.startButton.setEnabled(true);
                b.nextButton.setEnabled(true);
                b.loading.setVisibility(View.GONE);
            }

            @Override
            public void onSuccess(Models.Session body) {
                refresh();
            }

            @Override
            public void onError(String message) {
                super.onError(message);
                render();
                refresh();
            }
        });
    }

    private void logSet(Models.SessionExercise ex, double weight, int reps, @Nullable Double rpe) {
        api().logSet(ex.id, new Models.SetRequest(weight, reps, rpe)).enqueue(new ApiCallback<Models.Session>(this) {
            @Override
            public void onSuccess(Models.Session updated) {
                if (focusedExerciseId == ex.id) advanceFocus(updated, ex.id);
                showSession(updated);
                if (!updated.isActive()) {
                    Toast.makeText(requireContext(), "已补记，训练报告会按新记录重新生成", Toast.LENGTH_SHORT).show();
                } else if (allDone(updated)) {
                    WorkoutTimer.get().skipRest(requireContext());
                    promptFinish(updated);
                } else if (!Kinds.isTimed(ex) && ex.restSec > 0) {
                    Models.SessionExercise current = find(updated, ex.id);
                    boolean replacingRest = WorkoutTimer.get().mode() == WorkoutTimer.Mode.REST;
                    WorkoutTimer.get().startRest(requireContext(), ex.restSec, updated, current);
                    // New rests enter through the listener; replacing an active rest enters here.
                    if (replacingRest && isResumed() && !isHidden()) openRest();
                }
            }
        });
    }

    /** 第一次组间休息时问一次要不要开悬浮窗；之后在设置里开关 */
    private void offerFloatingTimer() {
        Context ctx = requireContext();
        if (Prefs.floatingTimerAsked(ctx) || !Prefs.floatingTimer(ctx) || FloatingTimer.hasPermission(ctx)) return;
        Prefs.setFloatingTimerAsked(ctx);
        new MaterialAlertDialogBuilder(ctx)
                .setTitle("开启悬浮窗倒计时？")
                .setMessage("切到音乐、微信等其他 App 时，屏幕顶部会挂一个小倒计时，不用切回来看还剩多久。\n\n"
                        + "需要在系统设置里允许 Evolve「显示在其他应用上层」。以后可以在「设置 → 训练计时」里开关。")
                .setNegativeButton("不用了", (d, w) -> Prefs.setFloatingTimer(ctx, false))
                .setPositiveButton("去开启", (d, w) -> FloatingTimer.openPermissionSettings(ctx))
                .show();
    }

    @Nullable
    private static Models.SessionExercise find(Models.Session s, long id) {
        for (Models.SessionExercise ex : s.exercises) if (ex.id == id) return ex;
        return null;
    }

    /** 每个动作都做够了目标组数（热身、有氧记录过一次就算） */
    private static boolean allDone(Models.Session s) {
        if (!s.isActive() || s.exercises.isEmpty()) return false;
        for (Models.SessionExercise ex : s.exercises) {
            if (ex.sets.size() < (Kinds.isTimed(ex) ? 1 : ex.targetSets)) return false;
        }
        return true;
    }

    /** 全部做完时主动提示完成这次训练，同一次训练只提示一次 */
    private void promptFinish(Models.Session s) {
        if (promptedFinishFor == s.id) return;
        promptedFinishFor = s.id;
        new MaterialAlertDialogBuilder(requireContext())
                .setTitle("动作都练完了")
                .setMessage(s.plannedStretchMinutes > 0 ? "还留了 " + s.plannedStretchMinutes + " 分钟做拉伸。" : "今天就练到这儿？")
                .setNegativeButton(s.plannedStretchMinutes > 0 ? "先去拉伸" : "再练一会", null)
                .setPositiveButton("结束训练", (d, which) -> confirmFinish())
                .show();
    }

    private void confirmDeleteSet(Models.SessionExercise ex, Models.SetLog set) {
        String what = Kinds.isTimed(ex) ? set.reps + " 分钟"
                : set.weight > 0 ? Format.num(set.weight) + " kg × " + set.reps : set.reps + (Kinds.isSeconds(ex) ? " 秒" : " 次");
        new MaterialAlertDialogBuilder(requireContext())
                .setTitle("删除这条记录？")
                .setMessage(ex.name + "：" + what)
                .setNegativeButton("取消", null)
                .setPositiveButton("删除", (dialog, which) ->
                        api().deleteSet(set.id).enqueue(new ApiCallback<Models.Session>(this) {
                            @Override
                            public void onSuccess(Models.Session updated) {
                                showSession(updated);
                            }
                        }))
                .show();
    }

    private void confirmDeleteExercise(Models.SessionExercise ex) {
        new MaterialAlertDialogBuilder(requireContext())
                .setTitle("从这次训练里删除这个动作？")
                .setMessage(ex.name + (ex.sets.isEmpty() ? "" : "，已记录的 " + ex.sets.size() + " 组也会一起删除。"))
                .setNegativeButton("取消", null)
                .setPositiveButton("删除", (dialog, which) ->
                        api().removeExercise(ex.id).enqueue(new ApiCallback<Models.Session>(this) {
                            @Override
                            public void onSuccess(Models.Session updated) {
                                showSession(updated);
                            }
                        }))
                .show();
    }

    private void confirmFinish() {
        Models.Session s = session();
        if (s == null) return;
        TextInputLayout layout = new TextInputLayout(requireContext());
        layout.setHint("这次感觉如何？（可选）");
        TextInputEditText notes = new TextInputEditText(layout.getContext());
        layout.addView(notes);
        int pad = (int) (24 * getResources().getDisplayMetrics().density);
        LinearLayout wrap = new LinearLayout(requireContext());
        wrap.setOrientation(LinearLayout.VERTICAL);
        wrap.setPadding(pad, pad / 3, pad, 0);
        TextInputLayout stretch = new TextInputLayout(requireContext());
        TextInputEditText minutes = new TextInputEditText(stretch.getContext());
        minutes.setInputType(android.text.InputType.TYPE_CLASS_NUMBER);
        stretch.setHint("实际拉伸几分钟？（可选）");
        stretch.addView(minutes);
        if (s.plannedStretchMinutes > 0) wrap.addView(stretch);
        wrap.addView(layout);

        int done = Stats.doneSets(s);
        int target = Stats.targetSets(s);
        androidx.appcompat.app.AlertDialog confirm = new MaterialAlertDialogBuilder(requireContext())
                .setTitle("完成本次训练？")
                .setMessage((done < target ? "还有 " + (target - done) + " 组没做。" : "")
                        + (s.plannedStretchMinutes > 0 ? "预留拉伸 " + s.plannedStretchMinutes + " 分钟，没填不计时。\n" : "")
                        + "完成后生成小结，清空本次对话。")
                .setView(wrap)
                .setNegativeButton("继续练", null)
                .setPositiveButton("完成", null).show();
        confirm.getButton(androidx.appcompat.app.AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> {
            Integer actual;
            try {
                actual = DayPlanEditor.loggedStretch(minutes.getText() == null ? "" : minutes.getText().toString());
            } catch (IllegalArgumentException e) {
                stretch.setError(e.getMessage());
                return;
            }
            confirm.dismiss();
            WorkoutTimer.get().skipRest(requireContext());
            WorkoutTimer.get().cancelStopwatch(requireContext());
            String text = notes.getText() == null ? "" : notes.getText().toString().trim();
            api().finishSession(s.id, new Models.FinishRequest(text.isEmpty() ? null : text, actual))
                    .enqueue(new ApiCallback<Models.Session>(this) {
                        @Override
                        public void onSuccess(Models.Session body) {
                            refresh();
                            startActivity(ReportActivity.intent(requireContext(), body.id));
                        }
                    });
        });
    }

    /** 一周计划：周一到周日，今天标出来 */
    private void showProgram() {
        api().program().enqueue(new ApiCallback<Models.ProgramResponse>(this) {
            @Override
            public void onSuccess(Models.ProgramResponse res) {
                if (res.program == null) return;
                SpannableStringBuilder sb = new SpannableStringBuilder();
                if (!Format.isBlank(res.program.description)) sb.append(res.program.description).append("\n\n");
                for (int i = 0; i < res.program.days.size(); i++) {
                    Models.ProgramDay day = res.program.days.get(i);
                    Models.PlanDay info = i < res.week.size() ? res.week.get(i) : null;
                    int start = sb.length();
                    String type = "rest".equals(day.type) ? "休息日" : "cardio".equals(day.type) ? "有氧日" : "力量日";
                    sb.append(info != null ? info.weekday : "第 " + (i + 1) + " 天").append(" · ").append(type)
                            .append(" · ").append(day.name);
                    sb.setSpan(new StyleSpan(Typeface.BOLD), start, sb.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
                    if (info != null && info.isToday) sb.append("   ← 今天");
                    sb.append('\n');
                    if (!Format.isBlank(day.focus)) sb.append(day.focus).append('\n');
                    for (Models.ProgramExercise e : day.exercises) {
                        sb.append("  ").append(e.name).append("  ").append(String.valueOf(e.sets)).append(" × ").append(e.reps);
                        if (e.weight > 0) sb.append(" · ").append(Format.weight(e.weight));
                        sb.append('\n');
                    }
                    int stretch = DayPlanEditor.stretchMinutes(day);
                    if (stretch > 0) sb.append("  练后拉伸  ").append(String.valueOf(stretch)).append(" 分钟\n");
                    sb.append('\n');
                }
                MaterialAlertDialogBuilder weekly = new MaterialAlertDialogBuilder(requireContext())
                        .setTitle(res.program.name)
                        .setMessage(sb)
                        .setNegativeButton("关闭", null);
                if (res.program.days.size() == 7) {
                    weekly.setPositiveButton("修改周计划", (dialog, which) -> {
                        String[] names = new String[7];
                        for (int i = 0; i < 7; i++) {
                            names[i] = "每周" + TrainingCalendar.WEEK[i] + "  ·  " + res.program.days.get(i).name;
                        }
                        new MaterialAlertDialogBuilder(requireContext()).setTitle("选择每周固定安排")
                                .setItems(names, (picker, i) -> startActivity(DayPlanActivity.forWeekday(requireContext(), i)))
                                .show();
                    });
                }
                weekly.show();
            }
        });
    }
}
