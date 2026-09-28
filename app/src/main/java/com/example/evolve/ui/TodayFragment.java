package com.example.evolve.ui;

import android.os.Bundle;
import android.os.CountDownTimer;
import android.text.InputType;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.EditText;
import android.widget.FrameLayout;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.fragment.app.Fragment;
import androidx.recyclerview.widget.LinearLayoutManager;

import com.example.evolve.data.Api;
import com.example.evolve.data.ApiCallback;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Format;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.DialogLogSetBinding;
import com.example.evolve.databinding.FragmentTodayBinding;
import com.google.android.material.dialog.MaterialAlertDialogBuilder;

import java.util.Calendar;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

public class TodayFragment extends Fragment {
    private FragmentTodayBinding b;
    private ExerciseAdapter adapter;
    private Models.Session session;
    private CountDownTimer restTimer;

    @Override
    public View onCreateView(@NonNull LayoutInflater inflater, ViewGroup container, Bundle savedInstanceState) {
        b = FragmentTodayBinding.inflate(inflater, container, false);
        return b.getRoot();
    }

    @Override
    public void onViewCreated(@NonNull View view, @Nullable Bundle savedInstanceState) {
        adapter = new ExerciseAdapter(new ExerciseAdapter.Listener() {
            @Override
            public void onLogSet(Models.SessionExercise exercise) {
                showLogSetDialog(exercise);
            }

            @Override
            public void onDeleteSet(Models.SessionExercise exercise, Models.SetLog set) {
                confirmDeleteSet(exercise, set);
            }
        });
        b.exerciseList.setLayoutManager(new LinearLayoutManager(requireContext()));
        b.exerciseList.setAdapter(adapter);

        b.swipe.setOnRefreshListener(this::refresh);
        b.startButton.setOnClickListener(v -> start());
        b.chatButton.setOnClickListener(v -> {
            if (session != null) {
                startActivity(ChatActivity.intent(requireContext(), ChatFragment.sessionThread(session.id),
                        "训练中 · " + session.title));
            }
        });
        b.finishButton.setOnClickListener(v -> confirmFinish());
        b.programButton.setOnClickListener(v -> showProgram());
        b.restTimer.setOnClickListener(v -> stopRestTimer());
    }

    @Override
    public void onResume() {
        super.onResume();
        if (!isHidden()) refresh();
    }

    @Override
    public void onHiddenChanged(boolean hidden) {
        if (!hidden && b != null) refresh();
    }

    @Override
    public void onDestroyView() {
        stopRestTimer();
        b = null;
        super.onDestroyView();
    }

    private Api api() {
        return ApiClient.get(requireContext());
    }

    private void refresh() {
        b.swipe.setRefreshing(true);
        api().today().enqueue(new ApiCallback<Models.Today>(this) {
            @Override
            public void onFinally() {
                b.swipe.setRefreshing(false);
            }

            @Override
            public void onSuccess(Models.Today today) {
                render(today);
            }
        });
    }

    private void render(Models.Today today) {
        session = today.session;
        b.dateText.setText("今天 · " + Format.friendlyDate(Format.isoDate(Calendar.getInstance())));
        if (session == null) {
            b.activeActions.setVisibility(View.GONE);
            b.notesText.setVisibility(View.VISIBLE);
            adapter.submit(null);
            if (!today.hasProgram) {
                b.titleText.setText("还没有训练规划");
                b.notesText.setText("去「教练」页告诉 AI 你的目标、训练经验、身高体重、每周能练几天和器械条件，它会为你制定一个循环训练规划。");
                b.startButton.setVisibility(View.GONE);
            } else {
                b.titleText.setText("下一个训练日：" + today.nextDay.name);
                b.notesText.setText("点下面的按钮，AI 会参考你之前的表现，安排今天每个动作的具体重量。");
                b.startButton.setVisibility(View.VISIBLE);
            }
            return;
        }
        b.startButton.setVisibility(View.GONE);
        b.activeActions.setVisibility(View.VISIBLE);
        b.finishButton.setVisibility(session.isActive() ? View.VISIBLE : View.GONE);
        b.titleText.setText(session.isActive() ? session.title : session.title + " · 已完成 ✓");
        b.notesText.setText(session.notes);
        b.notesText.setVisibility(Format.isBlank(session.notes) ? View.GONE : View.VISIBLE);
        adapter.submit(session.exercises);
    }

    private void start() {
        b.startButton.setEnabled(false);
        b.loading.setVisibility(View.VISIBLE);
        b.notesText.setText("AI 教练正在根据你的历史安排今天的训练…");
        api().startToday().enqueue(new ApiCallback<Models.Session>(this) {
            @Override
            public void onFinally() {
                b.startButton.setEnabled(true);
                b.loading.setVisibility(View.GONE);
            }

            @Override
            public void onSuccess(Models.Session body) {
                refresh();
            }
        });
    }

    private void showSession(Models.Session updated) {
        session = updated;
        adapter.submit(updated.exercises);
    }

    private void showLogSetDialog(Models.SessionExercise ex) {
        DialogLogSetBinding d = DialogLogSetBinding.inflate(getLayoutInflater());
        // 默认填上一组的数据，没有就用目标值
        if (!ex.sets.isEmpty()) {
            Models.SetLog last = ex.sets.get(ex.sets.size() - 1);
            d.weightInput.setText(Format.num(last.weight));
            d.repsInput.setText(String.valueOf(last.reps));
        } else {
            d.weightInput.setText(Format.num(ex.targetWeight));
            Matcher m = Pattern.compile("\\d+").matcher(ex.targetReps == null ? "" : ex.targetReps);
            if (m.find()) d.repsInput.setText(m.group());
        }
        new MaterialAlertDialogBuilder(requireContext())
                .setTitle(ex.name + " · 第 " + (ex.sets.size() + 1) + " 组")
                .setView(d.getRoot())
                .setNegativeButton("取消", null)
                .setPositiveButton("记录", (dialog, which) -> {
                    Double weight = parse(d.weightInput.getText());
                    Double reps = parse(d.repsInput.getText());
                    if (weight == null || reps == null) return;
                    Models.SetRequest req = new Models.SetRequest(weight, reps.intValue(), parse(d.rpeInput.getText()));
                    api().logSet(ex.id, req).enqueue(new ApiCallback<Models.Session>(this) {
                        @Override
                        public void onSuccess(Models.Session updated) {
                            showSession(updated);
                            startRestTimer(ex.restSec);
                        }
                    });
                })
                .show();
    }

    private void confirmDeleteSet(Models.SessionExercise ex, Models.SetLog set) {
        new MaterialAlertDialogBuilder(requireContext())
                .setMessage("删除 " + ex.name + " 的这一组（" + Format.num(set.weight) + "kg × " + set.reps + "）？")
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

    private void confirmFinish() {
        if (session == null) return;
        EditText notes = new EditText(requireContext());
        notes.setHint("今天感觉如何？（可选，AI 下次会参考）");
        notes.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE);
        int pad = (int) (24 * getResources().getDisplayMetrics().density);
        FrameLayout wrap = new FrameLayout(requireContext());
        wrap.setPadding(pad, pad / 3, pad, 0);
        wrap.addView(notes);
        if (!Format.isBlank(session.notes)) notes.setText(session.notes);

        new MaterialAlertDialogBuilder(requireContext())
                .setTitle("完成今天的训练？")
                .setView(wrap)
                .setNegativeButton("继续练", null)
                .setPositiveButton("完成", (dialog, which) -> {
                    stopRestTimer();
                    api().finishSession(session.id, new Models.FinishRequest(notes.getText().toString().trim()))
                            .enqueue(new ApiCallback<Models.Session>(this) {
                                @Override
                                public void onSuccess(Models.Session body) {
                                    refresh();
                                }
                            });
                })
                .show();
    }

    private void showProgram() {
        api().program().enqueue(new ApiCallback<Models.ProgramResponse>(this) {
            @Override
            public void onSuccess(Models.ProgramResponse res) {
                if (res.program == null) {
                    new MaterialAlertDialogBuilder(requireContext())
                            .setMessage("还没有训练规划。去「教练」页让 AI 为你制定。")
                            .setPositiveButton("好", null)
                            .show();
                    return;
                }
                StringBuilder sb = new StringBuilder();
                if (!Format.isBlank(res.program.description)) sb.append(res.program.description).append("\n\n");
                for (int i = 0; i < res.program.days.size(); i++) {
                    Models.ProgramDay day = res.program.days.get(i);
                    boolean next = res.nextDayIndex != null && res.nextDayIndex == i;
                    sb.append("第 ").append(i + 1).append(" 天 · ").append(day.name);
                    if (next) sb.append("  ← 下一次");
                    sb.append('\n');
                    for (Models.ProgramExercise e : day.exercises) {
                        sb.append("  • ").append(e.name).append("  ").append(e.sets).append("×").append(e.reps)
                                .append("  ").append(Format.weight(e.weight)).append('\n');
                    }
                    sb.append('\n');
                }
                new MaterialAlertDialogBuilder(requireContext())
                        .setTitle(res.program.name)
                        .setMessage(sb.toString().trim())
                        .setPositiveButton("关闭", null)
                        .show();
            }
        });
    }

    private void startRestTimer(int seconds) {
        stopRestTimer();
        if (seconds <= 0) return;
        b.restTimer.setVisibility(View.VISIBLE);
        restTimer = new CountDownTimer(seconds * 1000L, 1000) {
            @Override
            public void onTick(long millisUntilFinished) {
                long s = (millisUntilFinished + 999) / 1000;
                b.restTimer.setText(String.format(Locale.US, "休息 %d:%02d （点击跳过）", s / 60, s % 60));
            }

            @Override
            public void onFinish() {
                b.restTimer.setText("休息结束，开始下一组！");
            }
        }.start();
    }

    private void stopRestTimer() {
        if (restTimer != null) {
            restTimer.cancel();
            restTimer = null;
        }
        if (b != null) b.restTimer.setVisibility(View.GONE);
    }

    @Nullable
    private static Double parse(CharSequence text) {
        try {
            return Double.parseDouble(text.toString().trim());
        } catch (Exception e) {
            return null;
        }
    }
}
