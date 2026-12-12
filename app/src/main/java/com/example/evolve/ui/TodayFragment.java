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
import android.widget.FrameLayout;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.core.content.ContextCompat;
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
import com.example.evolve.databinding.ItemWeekDayBinding;
import com.example.evolve.data.Prefs;
import com.example.evolve.timer.FloatingTimer;
import com.example.evolve.timer.TimerService;
import com.example.evolve.timer.WorkoutTimer;
import com.google.android.material.dialog.MaterialAlertDialogBuilder;
import com.google.android.material.textfield.TextInputEditText;
import com.google.android.material.textfield.TextInputLayout;

import java.util.Calendar;

/**
 * 训练页。显示进行中的这次训练（不管哪天开始的，夜里练过零点也还是同一次），
 * 完成后继续显示一段时间方便补记和看报告；没有训练时显示周计划里今天的安排。
 */
public class TodayFragment extends Fragment implements WorkoutTimer.Listener {
    private static final String[] WEEK_SHORT = {"一", "二", "三", "四", "五", "六", "日"};

    private FragmentTodayBinding b;
    private ExerciseAdapter adapter;
    private Models.Today today;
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
            if (today != null && !today.hasProgram) {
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
        b.weekStrip.setOnClickListener(v -> showProgram());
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
        b.swipe.setRefreshing(true);
        api().today().enqueue(new ApiCallback<Models.Today>(this) {
            @Override
            public void onFinally() {
                b.swipe.setRefreshing(false);
            }

            @Override
            public void onSuccess(Models.Today body) {
                today = body;
                render();
            }
        });
    }

    private void render() {
        Models.Session s = session();
        boolean activeSession = s != null && s.isActive();
        b.trainingState.setVisibility(activeSession ? View.VISIBLE : View.GONE);
        b.allExercisesButton.setVisibility(activeSession && !s.exercises.isEmpty() ? View.VISIBLE : View.GONE);
        b.nextExercise.setVisibility(View.GONE);
        b.planConflictButton.setVisibility(today.planConflicts != null && !today.planConflicts.isEmpty() ? View.VISIBLE : View.GONE);
        b.planConflictButton.setOnClickListener(v -> startActivity(PlanReviewActivity.intent(requireContext(), 0)));
        Models.PlanDay plan = today.planDay;
        String todayDate = Format.isoDate(Calendar.getInstance());
        renderWeek();
        if (activeSession) b.weekStrip.setVisibility(View.GONE);
        b.nextButton.setVisibility(View.GONE);

        if (s == null) {
            b.progressBlock.setVisibility(View.GONE);
            b.activeActions.setVisibility(View.GONE);
            b.sectionLabel.setVisibility(View.GONE);
            b.notesText.setVisibility(View.VISIBLE);
            adapter.submit(null, false, false);
            b.dateText.setText("今天 · " + Format.friendlyDate(todayDate));
            if (!today.hasProgram || plan == null) {
                b.titleText.setText("开始之前");
                b.notesText.setText("还没有训练计划。先在「我的」里填好身体数据和训练背景，再去「教练」让 AI 为你制定一周的训练计划。");
                b.startButton.setVisibility(View.VISIBLE);
                b.startButton.setText("去和教练聊聊");
                b.programButton.setVisibility(View.GONE);
                return;
            }
            b.programButton.setVisibility(View.VISIBLE);
            if (plan.trained()) {
                // 今天的已经练完（完成超过一段时间后不再显示那次训练）
                b.titleText.setText("今天已完成");
                b.notesText.setText(plan.name + " 已经练完了，好好恢复。" + tomorrowText(plan));
                b.startButton.setVisibility(View.GONE);
                b.nextButton.setVisibility(View.VISIBLE);
                b.nextButton.setText("还想加练（轻松有氧 + 核心）");
            } else if (plan.isRest()) {
                b.titleText.setText("今天休息");
                b.notesText.setText(Format.isBlank(plan.focus) ? "好好恢复：拉伸、散步、睡够觉。" : plan.focus);
                b.startButton.setVisibility(View.GONE);
                b.nextButton.setVisibility(View.VISIBLE);
                b.nextButton.setText("今天还是想练一会（轻松有氧）");
            } else {
                b.titleText.setText(plan.name);
                b.notesText.setText((Format.isBlank(plan.focus) ? "" : plan.focus + "\n")
                        + "按当前周计划安排。训练结束后会结合实际记录复核下次安排。");
                b.startButton.setVisibility(View.VISIBLE);
                b.startButton.setText(plan.isCardio() ? "开始今天的有氧" : "开始今天的训练");
            }
            return;
        }

        boolean active = s.isActive();
        String started = todayDate.equals(s.date) ? "今天 · " + Format.friendlyDate(s.date)
                : Format.friendlyDate(s.date) + "开始";
        b.dateText.setText(active ? started : started + " · 已完成");
        b.titleText.setText(s.title);
        b.notesText.setText(s.notes);
        b.notesText.setVisibility(Format.isBlank(s.notes) ? View.GONE : View.VISIBLE);
        b.startButton.setVisibility(View.GONE);
        b.programButton.setVisibility(View.VISIBLE);

        b.activeActions.setVisibility(View.VISIBLE);
        b.finishButton.setVisibility(active ? View.VISIBLE : View.GONE);
        b.chatButton.setText(active ? "问教练" : "查看训练报告");
        if (!active && plan != null) {
            // 这次已经结束了。今天的计划练过了就只提供加练（不会重复同样的部位）；
            // 夜里练过零点的，今天的计划还没练，可以开始今天的
            b.nextButton.setVisibility(View.VISIBLE);
            b.nextButton.setText(plan.trained() ? "还想加练（轻松有氧 + 核心）"
                    : plan.isRest() ? "今天是休息日，还是想练一会" : "开始今天的训练：" + plan.name);
            if (plan.trained() && Format.isBlank(s.notes)) {
                b.notesText.setVisibility(View.VISIBLE);
                b.notesText.setText(tomorrowText(plan).trim());
            }
        }
        b.sectionLabel.setVisibility(active ? View.GONE : View.VISIBLE);
        renderProgress(s);
        // 点了「完成」之后也能补记（例如力量练完才做的有氧），报告会按新记录重新生成
        renderExercises(s);
    }

    private String tomorrowText(Models.PlanDay plan) {
        if (today.week == null || today.week.size() != 7) return "";
        Models.PlanDay next = today.week.get((plan.index + 1) % 7);
        return "\n明天：" + (next.isRest() ? "休息" : next.name);
    }

    /** 本周一到周日：今天高亮，练过的打勾 */
    private void renderWeek() {
        b.weekStrip.removeAllViews();
        boolean show = today.week != null && today.week.size() == 7;
        b.weekStrip.setVisibility(show ? View.VISIBLE : View.GONE);
        if (!show) return;
        for (int i = 0; i < 7; i++) {
            Models.PlanDay d = today.week.get(i);
            ItemWeekDayBinding item = ItemWeekDayBinding.inflate(getLayoutInflater(), b.weekStrip, true);
            item.weekday.setText(WEEK_SHORT[i]);
            item.type.setText(d.isRest() ? "休" : d.isCardio() ? "有氧" : "力量");
            item.type.setTextColor(ContextCompat.getColor(requireContext(),
                    d.isRest() ? R.color.ink3 : d.isCardio() ? R.color.accent : R.color.ink));
            item.mark.setText(d.trained() ? "✓" : d.isToday ? "今天" : "");
            item.mark.setTextColor(ContextCompat.getColor(requireContext(), d.trained() ? R.color.accent : R.color.ink2));
            if (d.isToday) {
                item.getRoot().setBackgroundResource(R.drawable.bg_week_today);
                item.weekday.setTypeface(null, Typeface.BOLD);
                item.weekday.setTextColor(ContextCompat.getColor(requireContext(), R.color.ink));
            }
        }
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
        String next = WorkoutTimer.get().restNext();
        String detail = "";
        Models.Session s = session();
        if (s != null) {
            for (Models.SessionExercise ex : s.exercises) {
                if (next.equals(ex.name) || next.startsWith(ex.name + " 第 ")) {
                    detail = TrainingPresentation.targetSummary(ex);
                    break;
                }
            }
        }
        offerFloatingOnReturn = true;
        startActivity(RestActivity.intent(requireContext(), next, detail));
    }

    private void start() {
        b.startButton.setEnabled(false);
        b.nextButton.setEnabled(false);
        b.startButton.setText("AI 正在安排…");
        b.nextButton.setText("AI 正在安排…");
        b.loading.setVisibility(View.VISIBLE);
        api().startToday().enqueue(new ApiCallback<Models.Session>(this) {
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
                    WorkoutTimer.get().startRest(requireContext(), ex.restSec,
                            current == null ? "" : WorkoutTimer.nextLabel(updated, current));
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
                .setTitle("这次训练全部完成了")
                .setMessage("点「完成本次训练」后，教练会马上分析这次的数据并生成报告，拉伸完就能看；和教练的对话也会清空，下次训练重新开始。")
                .setNegativeButton("再练一会", null)
                .setPositiveButton("完成本次训练", (d, which) -> confirmFinish())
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
        FrameLayout wrap = new FrameLayout(requireContext());
        wrap.setPadding(pad, pad / 3, pad, 0);
        wrap.addView(layout);

        int done = Stats.doneSets(s);
        int target = Stats.targetSets(s);
        new MaterialAlertDialogBuilder(requireContext())
                .setTitle("完成本次训练？")
                .setMessage((done < target ? "还有 " + (target - done) + " 组没做。" : "")
                        + "完成后教练会生成训练报告，和教练的对话会清空。写几句感受，报告会参考。")
                .setView(wrap)
                .setNegativeButton("继续练", null)
                .setPositiveButton("完成", (dialog, which) -> {
                    WorkoutTimer.get().skipRest(requireContext());
                    WorkoutTimer.get().cancelStopwatch(requireContext());
                    String text = notes.getText() == null ? "" : notes.getText().toString().trim();
                    api().finishSession(s.id, new Models.FinishRequest(text.isEmpty() ? null : text))
                            .enqueue(new ApiCallback<Models.Session>(this) {
                                @Override
                                public void onSuccess(Models.Session body) {
                                    refresh();
                                    // 报告在后台生成，报告页会等它完成
                                    startActivity(ReportActivity.intent(requireContext(), body.id));
                                }
                            });
                })
                .show();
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
                    if (info != null && info.trained()) sb.append("   ✓");
                    sb.append('\n');
                    if (!Format.isBlank(day.focus)) sb.append(day.focus).append('\n');
                    for (Models.ProgramExercise e : day.exercises) {
                        sb.append("  ").append(e.name).append("  ").append(String.valueOf(e.sets)).append(" × ").append(e.reps);
                        if (e.weight > 0) sb.append(" · ").append(Format.weight(e.weight));
                        sb.append('\n');
                    }
                    sb.append('\n');
                }
                new MaterialAlertDialogBuilder(requireContext())
                        .setTitle(res.program.name)
                        .setMessage(sb)
                        .setPositiveButton("好", null)
                        .show();
            }
        });
    }
}
