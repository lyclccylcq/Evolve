package com.example.evolve.ui;

import org.junit.Test;
import java.util.HashSet;
import java.util.Set;

import static org.junit.Assert.*;

public class HonorTest {
    @Test public void spriteGridIsCompleteAndEveryFamilyHasADistinctMark() {
        Set<String> designs = new HashSet<>();
        for (Honor.Mark mark : Honor.Mark.values()) {
            assertEquals(12, mark.pixels.length);
            for (String row : mark.pixels) assertTrue(row.matches("[.+#]{12}"));
            assertTrue(designs.add(String.join("", mark.pixels)));
        }
    }

    @Test public void consistentGradeWithoutRankingBodySize() {
        assertEquals(Honor.Grade.BASIC, Honor.of("rookie").grade);
        assertEquals(Honor.Grade.GOLD, Honor.of("weight_100t").grade);
        assertEquals(Honor.Grade.ROSE, Honor.of("weight_1000t").grade);
        assertEquals(Honor.Grade.GOLD, Honor.of("century").grade);
        for (String bmi : new String[]{"large", "small", "fit", "steady"}) {
            assertEquals(Honor.Grade.JADE, Honor.of("bmi_" + bmi).grade);
        }
        Set<Honor.Mark> marks = new HashSet<>();
        for (String region : new String[]{"back", "core", "upper", "lower"}) {
            Honor max = Honor.of(region + "_500");
            assertEquals(Honor.Grade.GOLD, max.grade);
            assertTrue(marks.add(max.mark));
            assertEquals(Honor.Grade.VIOLET, Honor.of(region + "_200").grade);
        }
        assertEquals(Honor.Grade.BASIC, Honor.of(null).grade);
        assertEquals(Honor.Grade.BASIC, Honor.of("future").grade);
    }
}
