package com.example.evolve.timer;

import org.junit.Test;
import static org.junit.Assert.*;

public class RestProgressTest {
    @Test public void remainingRingIsClampedAndHasNoDivisionByZero() {
        assertEquals(.7f, RestProgress.fraction(84000, 120000), .0001f);
        assertEquals(1f, RestProgress.fraction(130000, 120000), 0f);
        assertEquals(0f, RestProgress.fraction(-1, 120000), 0f);
        assertEquals(0f, RestProgress.fraction(1, 0), 0f);
    }

    @Test public void displayDoesNotShowZeroBeforeTheDeadline() {
        assertEquals("01:24", RestProgress.time(84000));
        assertEquals("01:25", RestProgress.time(84001));
        assertEquals("00:01", RestProgress.time(1));
        assertEquals("00:00", RestProgress.time(0));
        assertEquals("00:00", RestProgress.time(-1000));
    }

    @Test public void longRestKeepsHoursAndMinutes() {
        assertEquals("1:01:01", RestProgress.time(3661000));
    }

    @Test public void legacySavedRestDerivesDurationWithoutMovingDeadline() {
        assertEquals(120000, RestProgress.duration(0, 130000, 10000, 46000));
        assertEquals(84000, RestProgress.duration(0, 130000, Long.MAX_VALUE, 46000));
    }

    @Test public void restoredDurationSurvivesReopeningAndIsNeverBelowRemaining() {
        assertEquals(120000, RestProgress.duration(120000, 130000, 46000, 60000));
        assertEquals(84000, RestProgress.duration(1, 130000, 10000, 46000));
        assertEquals(1, RestProgress.duration(-1, 0, 10, 20));
    }

    @Test public void extendingRestKeepsElapsedProgressAndUpdatesTotal() {
        assertEquals(150000, RestProgress.extendedDuration(120000, 84000, 30000));
        assertEquals(39000, RestProgress.extendedDuration(1, 9000, 30000));
        assertEquals(120000, RestProgress.extendedDuration(120000, 84000, -1));
    }
}
