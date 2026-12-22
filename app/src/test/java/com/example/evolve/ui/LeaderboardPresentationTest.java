package com.example.evolve.ui;

import com.example.evolve.data.Models.Leaderboard;
import com.example.evolve.data.Models.LeaderboardEntry;

import org.junit.Test;
import static org.junit.Assert.*;

public class LeaderboardPresentationTest {
    private final Leaderboard data = new Leaderboard();

    private LeaderboardEntry row(int rank, int sets, double volume, boolean self) {
        LeaderboardEntry e = new LeaderboardEntry();
        e.rank = rank;
        e.sets = sets;
        e.volume = volume;
        e.isMe = self;
        data.entries.add(e);
        return e;
    }

    @Test public void oneActiveMemberIsNotRepeatedOrComparedWithMissingData() {
        LeaderboardEntry me = row(1, 4, 2525, true);
        for (int i = 0; i < 5; ++i) row(2, 0, 0, false);
        LeaderboardPresentation board = new LeaderboardPresentation(data, true);
        assertEquals(1, board.podium.size());
        assertSame(me, board.podium.get(0));
        assertEquals(5, board.idle.size());
        assertEquals("", board.progress);
        assertEquals("", board.gap);
    }

    @Test public void bodyweightStaysVisibleAndInactiveMembersGetNoMedals() {
        row(1, 0, 0, false);
        LeaderboardEntry me = row(1, 5, 0, true);
        LeaderboardPresentation board = new LeaderboardPresentation(data, true);
        assertTrue(board.podium.isEmpty());
        assertEquals(1, board.idle.size());
        assertSame(me, board.active.get(0));
        assertEquals("", board.gap);
    }

    @Test public void podiumDoesNotMutateRankOrderAndCanFallBackToRows() {
        data.previousRank = 4;
        data.period = "week";
        LeaderboardEntry first = row(1, 2, 2711.2, false);
        LeaderboardEntry me = row(2, 2, 1600.15, true);
        row(3, 2, 400, false);
        LeaderboardPresentation board = new LeaderboardPresentation(data, true);
        assertSame(first, data.entries.get(0));
        assertSame(first, board.podium.get(1));
        assertSame(me, board.podium.get(0));
        assertEquals("我 · 较上周 ↑ 2 名", board.progress);
        assertEquals("距第 1 名差 1,111.05 kg", board.gap);
        assertTrue(new LeaderboardPresentation(data, false).podium.isEmpty());
        row(3, 2, 400, false);
        assertTrue(new LeaderboardPresentation(data, true).podium.isEmpty());
    }

    @Test public void tiesAndMissingPeriodsNeverInventMovement() {
        assertTrue(new LeaderboardPresentation(data, true).active.isEmpty());
        row(1, 1, 500, true);
        row(1, 1, 500, false);
        LeaderboardPresentation board = new LeaderboardPresentation(data, true);
        assertTrue(board.podium.isEmpty());
        assertEquals("并列第 1 名", board.gap);
        assertEquals("我 · 第 1 名", board.progress);
    }
}
