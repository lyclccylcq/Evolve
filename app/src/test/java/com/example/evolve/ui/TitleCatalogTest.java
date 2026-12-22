package com.example.evolve.ui;

import com.example.evolve.data.Models.Personal;
import com.example.evolve.data.Models.TitleSeries;
import com.example.evolve.data.Models.PersonalTitle;

import org.junit.Test;

import static org.junit.Assert.*;

public class TitleCatalogTest {
    @Test public void bmiUsesAvailableCountAndRegionUsesServerProgress() {
        TitleSeries group = new TitleSeries();
        group.id = "bmi";
        PersonalTitle item = title("薄肌小子", 0, 0);
        item.condition = "18.5 ≤ BMI < 24";
        group.titles.add(item);
        assertEquals("当前可选 0", new TitleCatalog(group).count);
        assertEquals(item.condition, TitleCatalog.condition(item));
        group.id = "back";
        item.available = true;
        group.progress = 60;
        TitleCatalog page = new TitleCatalog(group);
        assertEquals(60, page.progress);
        assertEquals("已解锁 1 / 1", page.count);
    }

    private static PersonalTitle title(String id, int days, int kg) {
        PersonalTitle title = new PersonalTitle();
        title.id = title.name = id;
        title.days = days;
        title.kg = kg;
        return title;
    }

    private static Personal profile() {
        Personal data = new Personal();
        data.titles.add(title("初来乍到", 0, 0));
        data.titles.add(title("三日火花", 3, 0));
        data.weightTitles.add(title("一吨新秀", 0, 1000));
        data.weightTitles.add(title("举铁新星", 0, 5000));
        data.equippedTitleId = "初来乍到";
        data.autoWeight = true;
        return data;
    }

    @Test public void theLastHundredthOfAKiloIsVisibleBeforeUnlock() {
        Personal data = profile();
        data.totalWeightKg = 999.99;
        TitleCatalog before = new TitleCatalog(data, true);
        assertEquals("累计 999.99 kg", before.metric);
        assertEquals("已解锁 0 / 2", before.count);
        assertEquals("还差 0.01 kg，解锁「一吨新秀」", before.goal);
        assertEquals(99, before.progress);
        assertEquals("累计 1 吨", TitleCatalog.condition(before.titles.get(0)));
        assertTrue(TitleCatalog.modeHint(data).contains("首个"));
        data.totalWeightKg = 1000;
        data.equippedTitleId = "一吨新秀";
        TitleCatalog after = new TitleCatalog(data, true);
        assertEquals("已解锁 1 / 2", after.count);
        assertEquals("还差 4,000 kg，解锁「举铁新星」", after.goal);
        assertEquals(20, after.progress);
        assertTrue(TitleCatalog.modeHint(data).contains("最高"));
    }

    @Test public void independentProgressAndManualChoice() {
        Personal data = profile();
        data.totalDays = 2;
        data.totalWeightKg = 6000;
        data.autoWeight = false;
        data.equippedTitleId = data.pinnedTitleId = "一吨新秀";
        TitleCatalog days = new TitleCatalog(data, false);
        TitleCatalog weights = new TitleCatalog(data, true);
        assertEquals("已解锁 1 / 2", days.count);
        assertEquals("再签 1 天，解锁「三日火花」", days.goal);
        assertEquals("初始称号", TitleCatalog.condition(days.titles.get(0)));
        assertEquals("累计签到 3 天", TitleCatalog.condition(days.titles.get(1)));
        assertEquals("已集齐全部重量称号", weights.goal);
        assertEquals(100, weights.progress);
        assertEquals("一吨新秀", data.currentTitle().name);
        assertTrue(TitleCatalog.modeHint(data).contains("已固定"));
        data.totalDays++;
        assertEquals("已集齐全部签到称号", new TitleCatalog(data, false).goal);
        data.totalWeightKg = 10;
        data.equippedTitleId = "初来乍到";
        assertTrue(TitleCatalog.modeHint(data).contains("「一吨新秀」暂未达标"));
    }
}
