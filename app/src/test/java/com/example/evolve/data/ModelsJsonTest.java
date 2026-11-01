package com.example.evolve.data;

import com.google.gson.FieldNamingPolicy;
import com.google.gson.Gson;
import com.google.gson.GsonBuilder;

import org.junit.Test;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

/** 新增的力量事实 / 下次目标字段能解析；旧服务器不带这些字段时照常可用 */
public class ModelsJsonTest {
    // 和 ApiClient 一样的命名规则
    private static final Gson GSON = new GsonBuilder()
            .setFieldNamingPolicy(FieldNamingPolicy.LOWER_CASE_WITH_UNDERSCORES)
            .create();

    @Test
    public void strengthWithFactsAndTarget() {
        String json = "{\"exercise\":\"杠铃卧推\",\"weight\":60,\"reps\":8,\"source\":\"session\",\"date\":\"2026-10-30\","
                + "\"estimated_1rm\":76,\"best_1rm\":76,\"last_session_date\":\"2026-10-30\","
                + "\"last_sets\":[{\"weight\":60,\"reps\":8,\"rpe\":7},{\"weight\":60,\"reps\":8,\"rpe\":null}],"
                + "\"next_target\":{\"weight\":61.5,\"previous_weight\":60,\"rule_text\":\"规则\","
                + "\"created_at\":\"2026-10-30T11:00:00+11:00\"}}";
        Models.Strength s = GSON.fromJson(json, Models.Strength.class);
        assertEquals("2026-10-30", s.lastSessionDate);
        assertEquals(2, s.lastSets.size());
        assertEquals(7.0, s.lastSets.get(0).rpe, 0);
        assertNull(s.lastSets.get(1).rpe);
        assertEquals(61.5, s.nextTarget.weight, 0);
        assertEquals(60, s.nextTarget.previousWeight, 0);
        assertEquals("规则", s.nextTarget.ruleText);
        assertEquals(76, s.best1rm, 0);
    }

    @Test
    public void oldServerStrengthStillParses() {
        Models.Strength s = GSON.fromJson(
                "{\"exercise\":\"深蹲\",\"weight\":80,\"reps\":5,\"source\":\"manual\",\"date\":\"2026-10-01\"}",
                Models.Strength.class);
        assertTrue(s.lastSets.isEmpty());
        assertNull(s.nextTarget);
        assertNull(s.lastSessionDate);
    }

    @Test
    public void adoptedTargetSource() {
        Models.SessionExercise adopted = GSON.fromJson(
                "{\"id\":1,\"name\":\"杠铃卧推\",\"target_sets\":3,\"target_reps\":\"8\",\"target_weight\":61.5,"
                        + "\"target_source\":\"adopted\",\"sets\":[]}",
                Models.SessionExercise.class);
        assertTrue(adopted.isAdoptedTarget());
        assertEquals(61.5, adopted.targetWeight, 0);
        Models.SessionExercise legacy = GSON.fromJson(
                "{\"id\":2,\"name\":\"深蹲\",\"target_sets\":3,\"target_reps\":\"5\",\"target_weight\":80}",
                Models.SessionExercise.class);
        assertFalse(legacy.isAdoptedTarget());
        assertTrue(legacy.sets.isEmpty());
    }
}
