package com.example.evolve.ui;

import com.example.evolve.data.Models;
import org.junit.Test;
import static org.junit.Assert.*;

public class GuideCacheTest {
    private Models.ExerciseGuide guide(String name) {
        Models.ExerciseGuide guide = new Models.ExerciseGuide(); guide.name = name; return guide;
    }

    @Test public void absentGuideDoesNotInventMediaOrContent() {
        assertNull(new GuideCache(2).get("account-a", "动作甲"));
    }
    @Test public void explicitlyViewedGuideIsAvailableByExactRequestedName() {
        GuideCache cache = new GuideCache(2); Models.ExerciseGuide result = guide("匹配素材名");
        cache.put("account-a", "动作 第 2 组", result);
        assertSame(result, cache.get("account-a", "动作 第 2 组"));
        assertNull(cache.get("account-a", "动作"));
    }
    @Test public void changingAccountClearsPreviousGuidesIncludingWhenSwitchingBack() {
        GuideCache cache = new GuideCache(2); cache.put("account-a", "动作甲", guide("甲"));
        assertNull(cache.get("account-b", "动作甲"));
        assertNull(cache.get("account-a", "动作甲"));
    }
    @Test public void leastRecentlyUsedEntryIsEvictedAtCapacity() {
        GuideCache cache = new GuideCache(2); Models.ExerciseGuide a = guide("甲"), b = guide("乙");
        cache.put("account-a", "甲", a); cache.put("account-a", "乙", b);
        assertSame(a, cache.get("account-a", "甲"));
        cache.put("account-a", "丙", guide("丙"));
        assertNull(cache.get("account-a", "乙")); assertSame(a, cache.get("account-a", "甲"));
    }
    @Test public void missingAccountOrNameCannotSeedPreview() {
        GuideCache cache = new GuideCache(2); Models.ExerciseGuide guide = guide("甲");
        cache.put("", "甲", guide); assertNull(cache.get("", "甲"));
        cache.put("account-a", " ", guide); assertNull(cache.get("account-a", " "));
        cache.put("account-a", "甲", null); assertNull(cache.get("account-a", "甲"));
    }
}
