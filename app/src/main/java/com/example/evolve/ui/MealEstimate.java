package com.example.evolve.ui;

import com.example.evolve.data.Models;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.text.ParseException;
import java.text.SimpleDateFormat;
import java.util.List;
import java.util.Locale;

/** Portion arithmetic is local and deterministic; editing grams never calls AI. */
final class MealEstimate {
    private MealEstimate() {}

    static boolean valid(Models.FoodEstimate food) {
        return food != null && food.name != null && !food.name.trim().isEmpty() && food.name.length() <= 100
                && range(food.grams, 0.1, 5000) && range(food.caloriesPer100g, 0, 1000)
                && range(food.proteinPer100g, 0, 100) && range(food.carbsPer100g, 0, 100)
                && range(food.fatPer100g, 0, 100);
    }

    private static boolean range(double value, double min, double max) {
        return !Double.isNaN(value) && !Double.isInfinite(value) && value >= min && value <= max;
    }

    static Models.Totals totals(List<Models.FoodEstimate> foods) {
        Models.Totals totals = new Models.Totals();
        BigDecimal[] sums = {BigDecimal.ZERO, BigDecimal.ZERO, BigDecimal.ZERO, BigDecimal.ZERO};
        for (Models.FoodEstimate food : foods) {
            if (!valid(food)) throw new IllegalArgumentException("请核对食物名称、份量和营养数值");
            BigDecimal factor = BigDecimal.valueOf(food.grams).movePointLeft(2);
            double[] values = {food.caloriesPer100g, food.proteinPer100g, food.carbsPer100g, food.fatPer100g};
            for (int i = 0; i < sums.length; i++) sums[i] = sums[i].add(BigDecimal.valueOf(values[i]).multiply(factor));
        }
        totals.calories = sums[0].setScale(1, RoundingMode.HALF_UP).doubleValue();
        totals.proteinG = sums[1].setScale(1, RoundingMode.HALF_UP).doubleValue();
        totals.carbsG = sums[2].setScale(1, RoundingMode.HALF_UP).doubleValue();
        totals.fatG = sums[3].setScale(1, RoundingMode.HALF_UP).doubleValue();
        return totals;
    }

    static boolean validDate(String date) {
        if (date == null || !date.matches("[0-9]{4}-[0-9]{2}-[0-9]{2}")) return false;
        SimpleDateFormat format = new SimpleDateFormat("yyyy-MM-dd", Locale.US);
        format.setLenient(false);
        try { return format.format(format.parse(date)).equals(date); }
        catch (ParseException error) { return false; }
    }

    static Models.MealRequest request(String date, String meal, List<Models.FoodEstimate> foods, String id) {
        if (!validDate(date) || meal == null || meal.isEmpty() || foods.isEmpty() || foods.size() > 12) {
            throw new IllegalArgumentException("请核对日期、餐次并至少添加一种食物");
        }
        Models.Totals totals = totals(foods);
        if (totals.calories > 100000 || totals.proteinG > 100000 || totals.carbsG > 100000 || totals.fatG > 100000) {
            throw new IllegalArgumentException("总份量太大，请核对后再保存");
        }
        Models.MealRequest result = new Models.MealRequest();
        result.requestId = id;
        result.date = date;
        result.meal = meal;
        StringBuilder description = new StringBuilder();
        for (Models.FoodEstimate food : foods) {
            if (description.length() > 0) description.append("、");
            description.append(food.name.trim()).append(" ").append(number(food.grams)).append("g");
        }
        result.description = description.append("（照片估算）").toString();
        result.calories = totals.calories;
        result.proteinG = totals.proteinG;
        result.carbsG = totals.carbsG;
        result.fatG = totals.fatG;
        return result;
    }

    static String number(double value) {
        String text = String.format(Locale.US, "%.1f", value);
        return text.endsWith(".0") ? text.substring(0, text.length() - 2) : text;
    }
}
