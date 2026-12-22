package com.example.evolve.ui;

import com.example.evolve.data.Models.Personal;
import com.example.evolve.data.Models.PersonalTitle;
import com.example.evolve.data.Models.TitleSeries;

import java.text.DecimalFormat;
import java.text.DecimalFormatSymbols;
import java.util.List;
import java.util.Locale;

/** 只根据服务端快照显示称号和进度，客户端不维护另一份解锁门槛。 */
final class TitleCatalog {
    final List<PersonalTitle> titles;
    final String metric;
    final String count;
    final String goal;
    final int progress;

    TitleCatalog(TitleSeries series) {
        titles = series.titles;
        metric = series.metric;
        goal = series.goal;
        progress = series.progress;
        int available = 0;
        for (PersonalTitle title : titles) if (title.available) available++;
        count = "bmi".equals(series.id) ? "当前可选 " + available : "已解锁 " + available + " / " + titles.size();
    }

    TitleCatalog(Personal state, boolean weight) {
        titles = weight ? state.weightTitles : state.titles;
        metric = weight ? "累计 " + kg(state.totalWeightKg) : "累计签到 " + state.totalDays + " 天";
        int unlocked = 0;
        for (PersonalTitle title : titles) {
            if (state.unlocked(title)) unlocked++;
        }
        count = "已解锁 " + unlocked + " / " + titles.size();
        if (unlocked == titles.size()) {
            goal = weight ? "已集齐全部重量称号" : "已集齐全部签到称号";
            progress = 100;
        } else {
            PersonalTitle next = titles.get(unlocked);
            String remaining = weight ? "还差 " + kg(next.kg - state.totalWeightKg)
                    : "再签 " + (next.days - state.totalDays) + " 天";
            goal = remaining + "，解锁「" + next.name + "」";
            double ratio = weight ? state.totalWeightKg / next.kg : (double) state.totalDays / next.days;
            progress = Math.min(99, (int) (ratio * 100));
        }
    }

    static String condition(PersonalTitle title) {
        if (title.condition != null) return title.condition;
        if (title.isWeight()) {
            return "累计 " + (title.kg % 1000 == 0 ? title.kg / 1000 + " 吨" : kg(title.kg));
        }
        return title.days == 0 ? "初始称号" : "累计签到 " + title.days + " 天";
    }

    static String modeHint(Personal state) {
        PersonalTitle pinned = state.findTitle(state.pinnedTitleId);
        if (pinned != null && !state.unlocked(pinned)) {
            return "「" + pinned.name + "」暂未达标，重新达标后会恢复佩戴。";
        }
        if (state.autoWeight) {
            return state.currentTitle().isWeight() ? "自动佩戴最高重量称号。手动佩戴后会固定。"
                    : "解锁首个重量称号后自动佩戴。手动佩戴后会固定。";
        }
        if (!state.weightTitles.isEmpty() && !state.unlocked(state.weightTitles.get(0))) {
            return "已固定当前称号。开启后先佩戴「" + state.titles.get(0).name + "」，达标后自动升级。";
        }
        return "已固定当前称号。开启后自动佩戴最高重量称号。";
    }

    private static String kg(double value) {
        return new DecimalFormat("#,##0.##", DecimalFormatSymbols.getInstance(Locale.US)).format(value) + " kg";
    }
}
