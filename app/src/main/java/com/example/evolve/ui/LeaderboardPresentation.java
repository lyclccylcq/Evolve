package com.example.evolve.ui;

import com.example.evolve.data.Models.Leaderboard;
import com.example.evolve.data.Models.LeaderboardEntry;

import java.text.DecimalFormat;
import java.text.DecimalFormatSymbols;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Locale;

/** 服务端决定排名。这里仅安排展示顺序、并列情况及个人差距。 */
final class LeaderboardPresentation {
    final List<LeaderboardEntry> active = new ArrayList<>();
    final List<LeaderboardEntry> idle = new ArrayList<>();
    final List<LeaderboardEntry> podium = new ArrayList<>();
    final String progress;
    final String gap;
    final LeaderboardEntry mine;

    LeaderboardPresentation(Leaderboard board, boolean allowPodium) {
        LeaderboardEntry me = null;
        for (LeaderboardEntry entry : board.entries) {
            if (entry.isMe) me = entry;
            (entry.sets > 0 ? active : idle).add(entry);
            // 并列用户都用等高奖牌行，避免按昵称抢走最后一个席位。
            if (entry.sets > 0 && entry.rank <= 3 && entry.volume > 0) {
                if (entry.rank != podium.size() + 1) allowPodium = false;
                podium.add(entry);
            }
        }
        if (!allowPodium) podium.clear();
        if (podium.size() == 3) Collections.swap(podium, 0, 1);
        mine = me;
        progress = progress(board);
        gap = gap();
    }

    static String kg(double value) {
        return new DecimalFormat("#,##0.##", DecimalFormatSymbols.getInstance(Locale.US)).format(value) + " kg";
    }

    private String progress(Leaderboard board) {
        if (mine == null || mine.sets == 0) return "本期还没记录训练组";
        String rank = "我 · 第 " + mine.rank + " 名";
        if (board.previousRank == null) return podium.contains(mine) ? "" : rank;
        String previous = "day".equals(board.period) ? "前一天" : "month".equals(board.period) ? "上月" : "上周";
        int delta = board.previousRank - mine.rank;
        String change = "较" + previous + (delta == 0 ? "持平" : (delta > 0 ? " ↑ " : " ↓ ") + Math.abs(delta) + " 名");
        return podium.contains(mine) ? "我 · " + change : rank + " · " + change;
    }

    private String gap() {
        if (mine == null || mine.sets == 0) return "";
        LeaderboardEntry above = null;
        int tied = 0;
        for (LeaderboardEntry other : active) {
            if (other.rank < mine.rank) above = other;
            if (other.rank == mine.rank) tied++;
        }
        if (above != null) return "距第 " + above.rank + " 名差 " + kg(above.volume - mine.volume);
        if (tied > 1) return "并列第 1 名";
        if (active.size() > 1) return "领先第 2 名 " + kg(mine.volume - active.get(1).volume);
        return "";
    }
}
