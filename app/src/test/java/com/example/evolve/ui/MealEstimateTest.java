package com.example.evolve.ui;

import static org.junit.Assert.*;
import com.example.evolve.data.Models;
import org.junit.Test;
import java.util.Arrays;
import java.util.Collections;

public class MealEstimateTest {
    private Models.FoodEstimate rice(double grams) {
        Models.FoodEstimate food = new Models.FoodEstimate();
        food.name = "米饭"; food.grams = grams; food.caloriesPer100g = 116;
        food.proteinPer100g = 2.6; food.carbsPer100g = 25.9; food.fatPer100g = 0.3;
        return food;
    }
    @Test public void editedPortionsRecalculateAllNutrients() {
        Models.FoodEstimate food = rice(150);
        Models.Totals first = MealEstimate.totals(Collections.singletonList(food));
        assertEquals(174, first.calories, 0.001);
        assertEquals(38.9, first.carbsG, 0.001);
        food.grams = 200;
        Models.Totals edited = MealEstimate.totals(Collections.singletonList(food));
        assertEquals(232, edited.calories, 0.001);
        assertEquals(5.2, edited.proteinG, 0.001);
        assertEquals(51.8, edited.carbsG, 0.001);
        assertEquals(0.6, edited.fatG, 0.001);
    }
    @Test public void confirmedRequestUsesReviewedDateMealAndStableIntent() {
        Models.MealRequest request = MealEstimate.request("2026-12-04", "晚餐", Arrays.asList(rice(100), rice(50)), "same-intent");
        assertEquals("2026-12-04", request.date);
        assertEquals("晚餐", request.meal);
        assertEquals("same-intent", request.requestId);
        assertEquals(174, request.calories, 0.001);
        assertEquals("米饭 100g、米饭 50g（照片估算）", request.description);
    }
    @Test public void invalidAndNonFiniteFoodCannotBeSaved() {
        for (double amount : new double[] {0, -1, 5001, Double.NaN, Double.POSITIVE_INFINITY}) assertFalse(MealEstimate.valid(rice(amount)));
        Models.FoodEstimate food = rice(100); food.fatPer100g = 101;
        assertFalse(MealEstimate.valid(food));
        try { MealEstimate.request("2026-12-05", "午餐", Collections.singletonList(food), "id"); fail(); }
        catch (IllegalArgumentException expected) { /* invalid food stays editable */ }
    }
    @Test public void datesAreStrictAndEmptyCandidatesCannotBeConfirmed() {
        assertTrue(MealEstimate.validDate("2028-02-29"));
        assertFalse(MealEstimate.validDate("2026-02-29"));
        assertFalse(MealEstimate.validDate("2026-12-5"));
        try { MealEstimate.request("2026-12-05", "午餐", Collections.emptyList(), "id"); fail(); }
        catch (IllegalArgumentException expected) { /* no implicit empty meal */ }
    }
}
