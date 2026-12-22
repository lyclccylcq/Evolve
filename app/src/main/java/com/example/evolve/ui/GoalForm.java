package com.example.evolve.ui;

import com.example.evolve.data.Models.GoalPlan;

import java.math.BigDecimal;
import java.util.HashMap;
import java.util.Map;

/** 只发送用户修改过的基本信息。周期起止日、资格和最终结果由服务器计算。 */
final class GoalForm {
    boolean strength;
    String age, height, current, target, exercise, reps, weeks;

    static String display(double value) {
        return value > 0 ? BigDecimal.valueOf(value).stripTrailingZeros().toPlainString() : "";
    }

    private static double number(String text, int min, int max, boolean whole, String label) {
        if (text == null || !text.matches(whole ? "[0-9]{1,3}" : "[0-9]{1,4}(\\.[0-9]{1,4})?"))
            throw new IllegalArgumentException("请填写有效的" + label);
        double value = Double.parseDouble(text);
        if (value < min || value > max)
            throw new IllegalArgumentException(label + "应在 " + min + " 至 " + max + " 之间");
        return value;
    }

    Map<String, String> patch(GoalPlan before, boolean weighIn) {
        Map<String, String> patch = new HashMap<>();
        double kg = number(current, 10, 600, false, "当前体重（kg）");
        if (weighIn || kg != before.currentKg || before.updateDue) patch.put("weight_kg", current);
        if (weighIn) return patch;
        double years = number(age, 1, 120, true, "年龄");
        double cm = number(height, 50, 275, false, "身高（cm）");
        if (years != before.age) patch.put("age", age);
        if (cm != before.heightCm) patch.put("height_cm", height);
        double duration = number(weeks, 1, 104, true, "周期（周）");
        double goal = number(target, strength ? 0 : 10, strength ? 1000 : 600, false,
                strength ? "目标负重（kg）" : "目标体重（kg）");
        if (strength) {
            if (exercise.isEmpty() || exercise.length() > 40) throw new IllegalArgumentException("请输入目标动作");
            number(reps, 1, 100, true, "目标次数");
            patch.put("plan_exercise", exercise);
            patch.put("plan_reps", reps);
        } else {
            if (years < 18 || years >= 65)
                throw new IllegalArgumentException("自动减重目标仅面向 18–64 岁一般成人");
            if (goal >= kg) throw new IllegalArgumentException("请填写低于当前体重的减脂目标");
            if (goal * 10000 / (cm * cm) < 18.5)
                throw new IllegalArgumentException("目标 BMI 低于 18.5，请提高目标体重");
            if (kg - goal > duration)
                throw new IllegalArgumentException("平均每周减重超过 1 kg，请延长周期或减小目标差额");
        }
        patch.put("plan_mode", strength ? "strength" : "fat_loss");
        patch.put("plan_target_kg", target);
        patch.put("plan_weeks", weeks);
        return patch;
    }
}
