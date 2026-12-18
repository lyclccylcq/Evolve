package com.example.evolve.ui;

import com.example.evolve.data.Format;
import com.example.evolve.data.Kinds;
import com.example.evolve.data.Models;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;

/** 编辑器只处理处方草稿，保存到哪一天由打开页面时的目标决定。 */
final class DayPlanEditor {
    static final String[] TYPES = {"strength", "cardio", "rest"};
    static final String[] LABELS = {"力量日", "有氧日", "休息日"};
    static final int LIMIT = 17;

    private DayPlanEditor() {}

    static boolean stretch(Models.ProgramExercise ex) {
        return "stretch".equals(ex.kind);
    }

    static void put(Models.ProgramDay day, int index, Models.ProgramExercise exercise) {
        if (index < 0) day.exercises.add(exercise);
        else day.exercises.set(index, exercise);
        // 排序稳定，拉伸放在最后，同一阶段内保留用户顺序。
        day.exercises.sort(java.util.Comparator.comparing(DayPlanEditor::stretch));
    }

    static boolean matches(Models.PlanDetail data, String date, int weekday) {
        if (data == null || data.day == null || data.day.exercises == null || Format.isBlank(data.revision)) return false;
        if (date != null) return weekday == -1 && data.index == null && date.equals(data.date);
        return weekday >= 0 && weekday < 7 && data.date == null && Integer.valueOf(weekday).equals(data.index);
    }

    static int typeIndex(String type) {
        return Math.max(0, Arrays.asList(TYPES).indexOf(type));
    }

    static Models.ProgramDay copy(Models.ProgramDay original) {
        Models.ProgramDay draft = new Models.ProgramDay();
        draft.name = original.name;
        draft.type = original.type;
        draft.focus = original.focus;
        // 编辑动作始终以新对象替换原行。
        draft.exercises = new ArrayList<>(original.exercises);
        return draft;
    }

    static Models.ProgramExercise exercise(String name, int kind, String sets, String reps,
                                            String weight, String rest, String notes) {
        if (Format.isBlank(name)) throw new IllegalArgumentException("请填写动作名称");
        if (Format.isBlank(reps)) throw new IllegalArgumentException("请填写次数或时长，例如 8–10 或 20分钟");
        Models.ProgramExercise move = new Models.ProgramExercise();
        move.name = name.trim();
        move.kind = Kinds.ORDER[kind];
        move.reps = reps.trim();
        move.notes = notes.trim();
        if (stretch(move)) {
            String value = move.reps.replaceFirst("\\s*分钟$", "");
            if (!value.matches("[1-9][0-9]{0,2}") || Integer.parseInt(value) > 120)
                throw new IllegalArgumentException("拉伸时长填 1 到 120 分钟");
            move.reps = value + "分钟";
            move.sets = 1;
            move.weight = 0;
            move.restSec = 0;
            return move;
        }
        try {
            move.sets = Integer.parseInt(sets.trim());
            move.restSec = Integer.parseInt(rest.trim());
            move.weight = Double.parseDouble(weight.trim().replace(',', '.'));
        } catch (NumberFormatException e) {
            throw new IllegalArgumentException("请填写组数、重量和休息秒数，自重填 0");
        }
        if (move.sets < 1 || move.sets > 20) throw new IllegalArgumentException("组数应为 1 到 20");
        if (!Double.isFinite(move.weight) || move.weight < 0 || move.weight > 1000)
            throw new IllegalArgumentException("重量应为 0 到 1000 kg");
        if (move.restSec < 0 || move.restSec > 600) throw new IllegalArgumentException("休息应为 0 到 600 秒");
        return move;
    }

    static void move(Models.ProgramDay day, int from, int to) {
        Collections.swap(day.exercises, from, to);
    }

    static String problem(Models.ProgramDay day) {
        if (Format.isBlank(day.name)) return "请填写计划名称";
        if ("rest".equals(day.type)) return day.exercises.isEmpty() ? null : "休息日不能安排动作";
        if (day.exercises.isEmpty()) return "请至少添加一个动作";
        if (day.exercises.size() > LIMIT) return "含拉伸最多安排 17 个动作";
        int main = 0;
        for (Models.ProgramExercise ex : day.exercises) {
            if (!stretch(ex) && ++main > 14) return "最多安排 14 个常规动作";
            if ("cardio".equals(day.type) && "strength".equals(ex.kind)) return "有氧日不能包含力量动作";
        }
        return null;
    }

    static String target(Models.ProgramExercise ex) {
        if (stretch(ex)) return ex.reps;
        String text = ex.sets + " 组 × " + ex.reps;
        if (ex.weight > 0) text += "  ·  " + Format.weight(ex.weight);
        if (ex.restSec > 0) text += "  ·  休息 " + Format.rest(ex.restSec);
        return text;
    }
}
