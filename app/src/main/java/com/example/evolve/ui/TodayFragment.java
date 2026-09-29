package com.example.evolve.ui;

import android.graphics.Typeface;
import android.os.Bundle;
import android.os.CountDownTimer;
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
import androidx.fragment.app.Fragment;
import androidx.recyclerview.widget.LinearLayoutManager;

import com.example.evolve.data.Api;
import com.example.evolve.data.ApiCallback;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Format;
import com.example.evolve.data.Kinds;
import com.example.evolve.data.Models;
import com.example.evolve.data.Stats;
import com.example.evolve.databinding.FragmentTodayBinding;
import com.google.android.material.dialog.MaterialAlertDialogBuilder;
import com.google.android.material.textfield.TextInputEditText;
import com.google.android.material.textfield.TextInputLayout;

import java.util.Calendar;
import java.util.Locale;

public class TodayFragment extends Fragment {
    private FragmentTodayBinding b;
    private ExerciseAdapter adapter;
    private Models.Today today;
    private CountDownTimer restTimer;
    private long promptedFinishFor = -1;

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

        b.swipe.setOnRefreshListener(this::refresh);
        b.startButton.setOnClickListener(v -> {
            if (today != null && !today.hasProgram) {
                ((MainActivity) requireActivity()).selectTab(MainActivity.TAB_COACH);
            } else {
                start();
            }
        });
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
        b.restSkip.setOnClickListener(v -> stopRestTimer());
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
        String date = Format.friendlyDate(Format.isoDate(Calendar.getInstance()));

        if (s == null) {
            b.progressBlock.setVisibility(View.GONE);
            b.activeActions.setVisibility(View.GONE);
            b.sectionLabel.setVisibility(View.GONE);
            b.startButton.setVisibility(View.VISIBLE);
            b.notesText.setVisibility(View.VISIBLE);
            adapter.submit(null, false);
            if (!today.hasProgram) {
                b.dateText.setText(date);
                b.titleText.setText("开始之前");
                b.notesText.setText("还没有训练规划。先在「我的」里填好身体数据和训练背景，再去「教练」让 AI 为你制定一个循环训练规划。");
                b.startButton.setText("去和教练聊聊");
                b.programButton.setVisibility(View.GONE);
            } else {
                b.dateText.setText("今天 · " + date + " · 下一次训练");
                b.titleText.setText(today.nextDay.name);
                b.notesText.setText("AI 会参考你之前的表现，安排今天每个动作的具体重量。");
                b.startButton.setText("开始今天的训练");
                b.programButton.setVisibility(View.VISIBLE);
            }
            return;
        }

        boolean active = s.isActive();
        b.dateText.setText("今天 · " + date + (active ? "" : " · 已完成"));
        b.titleText.setText(s.title);
        b.notesText.setText(s.notes);
        b.notesText.setVisibility(Format.isBlank(s.notes) ? View.GONE : View.VISIBLE);
        b.startButton.setVisibility(View.GONE);
        b.programButton.setVisibility(View.VISIBLE);

        b.activeActions.setVisibility(View.VISIBLE);
        b.finishButton.setVisibility(active ? View.VISIBLE : View.GONE);
        b.chatButton.setText(active ? "问教练" : "查看训练报告");
        b.sectionLabel.setVisibility(View.VISIBLE);
        renderProgress(s);
        // 点了「完成训练」之后也能补记（例如力量练完才做的有氧），报告会按新记录重新生成
        adapter.submit(s.exercises, true);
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
        renderProgress(updated);
        adapter.submit(updated.exercises, true);
    }

    private void start() {
        b.startButton.setEnabled(false);
        b.startButton.setText("AI 正在安排…");
        b.loading.setVisibility(View.VISIBLE);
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

            @Override
            public void onError(String message) {
                super.onError(message);
                b.startButton.setText("开始今天的训练");
            }
        });
    }

    private void logSet(Models.SessionExercise ex, double weight, int reps, @Nullable Double rpe) {
        api().logSet(ex.id, new Models.SetRequest(weight, reps, rpe)).enqueue(new ApiCallback<Models.Session>(this) {
            @Override
            public void onSuccess(Models.Session updated) {
                showSession(updated);
                if (!updated.isActive()) {
                    Toast.makeText(requireContext(), "已补记，训练报告会按新记录重新生成", Toast.LENGTH_SHORT).show();
                } else if (allDone(updated)) {
                    stopRestTimer();
                    promptFinish(updated);
                } else {
                    startRestTimer(ex.restSec);
                }
            }
        });
    }

    /** 每个动作都做够了目标组数（热身、有氧记录过一次就算） */
    private static boolean allDone(Models.Session s) {
        if (!s.isActive() || s.exercises.isEmpty()) return false;
        for (Models.SessionExercise ex : s.exercises) {
            if (ex.sets.size() < (Kinds.isTimed(ex) ? 1 : ex.targetSets)) return false;
        }
        return true;
    }

    /** 全部做完时主动提示，同一次训练只提示一次 */
    private void promptFinish(Models.Session s) {
        if (promptedFinishFor == s.id) return;
        promptedFinishFor = s.id;
        new MaterialAlertDialogBuilder(requireContext())
                .setTitle("今天的训练全部完成了")
                .setMessage("完成训练后，教练会马上分析今天的数据并生成报告，拉伸完就能看。")
                .setNegativeButton("再练一会", null)
                .setPositiveButton("完成训练", (d, which) -> confirmFinish())
                .show();
    }

    private void confirmDeleteSet(Models.SessionExercise ex, Models.SetLog set) {
        new MaterialAlertDialogBuilder(requireContext())
                .setTitle("删除这一组？")
                .setMessage(ex.name + "：" + Format.num(set.weight) + " kg × " + set.reps + " 次")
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
                .setTitle("从今天的训练里删除这个动作？")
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
        layout.setHint("今天感觉如何？（可选）");
        TextInputEditText notes = new TextInputEditText(layout.getContext());
        layout.addView(notes);
        int pad = (int) (24 * getResources().getDisplayMetrics().density);
        FrameLayout wrap = new FrameLayout(requireContext());
        wrap.setPadding(pad, pad / 3, pad, 0);
        wrap.addView(layout);

        int done = Stats.doneSets(s);
        int target = Stats.targetSets(s);
        new MaterialAlertDialogBuilder(requireContext())
                .setTitle("完成今天的训练？")
                .setMessage((done < target ? "还有 " + (target - done) + " 组没做。" : "")
                        + "写几句感受，教练会结合今天的数据生成训练报告。")
                .setView(wrap)
                .setNegativeButton("继续练", null)
                .setPositiveButton("完成", (dialog, which) -> {
                    stopRestTimer();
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

    private void showProgram() {
        api().program().enqueue(new ApiCallback<Models.ProgramResponse>(this) {
            @Override
            public void onSuccess(Models.ProgramResponse res) {
                if (res.program == null) return;
                SpannableStringBuilder sb = new SpannableStringBuilder();
                if (!Format.isBlank(res.program.description)) sb.append(res.program.description).append("\n\n");
                for (int i = 0; i < res.program.days.size(); i++) {
                    Models.ProgramDay day = res.program.days.get(i);
                    int start = sb.length();
                    sb.append("第 ").append(String.valueOf(i + 1)).append(" 天 · ").append(day.name);
                    sb.setSpan(new StyleSpan(Typeface.BOLD), start, sb.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
                    if (res.nextDayIndex != null && res.nextDayIndex == i) sb.append("   ← 下一次");
                    sb.append('\n');
                    for (Models.ProgramExercise e : day.exercises) {
                        sb.append(e.name).append("  ").append(String.valueOf(e.sets)).append(" × ").append(e.reps)
                                .append(" · ").append(Format.weight(e.weight)).append('\n');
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

    private void startRestTimer(int seconds) {
        stopRestTimer();
        if (seconds <= 0) return;
        b.restCard.setVisibility(View.VISIBLE);
        b.restLabel.setText("组间休息");
        restTimer = new CountDownTimer(seconds * 1000L, 1000) {
            @Override
            public void onTick(long millisUntilFinished) {
                long s = (millisUntilFinished + 999) / 1000;
                b.restTime.setText(String.format(Locale.US, "%d:%02d", s / 60, s % 60));
            }

            @Override
            public void onFinish() {
                b.restLabel.setText("休息结束");
                b.restTime.setText("开始下一组");
            }
        }.start();
    }

    private void stopRestTimer() {
        if (restTimer != null) {
            restTimer.cancel();
            restTimer = null;
        }
        if (b != null) b.restCard.setVisibility(View.GONE);
    }
}
